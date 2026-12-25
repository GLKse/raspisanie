"""Build or verify the static pages using the checked-in PDF extract."""

import argparse
import hashlib
import json
import re
from datetime import date, datetime
from html import escape
from pathlib import Path
from string import Template
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"


def normalized(text):
    # Superscript 2 in square metres can split punctuation onto the next line.
    text = re.sub(r"\bм2\n(?=[,;)])", "м2", text)
    # The PDF wraps compounds such as «военно-медицинских» after the hyphen.
    return " ".join(re.sub(r"(\w)-\n(?=[а-яё])", r"\1-", text).split())


def read_source():
    raw = (ROOT / "sources/565.txt").read_text(encoding="utf-8")
    edition = raw.splitlines()[0].removeprefix("Редакция ")
    lines = []
    pages = {}
    for line in raw.splitlines():
        marker = re.fullmatch(r"\[PDF (\d+)\]", line)
        if marker:
            page = marker[1]
        elif not line.startswith(("Редакция ", "SHA-256 ")):
            pages[len(lines)] = page
            lines.append(line)

    # Article 38 continues the preceding table without another column heading.
    starts = [i for i, line in enumerate(lines)
              if re.match(r"^\d+\. [А-Я]|^38 Болезни среднего уха|^Статья( расписания)?$", line)]
    articles = {}
    for start, end in zip(starts, starts[1:] + [len(lines)]):
        block = "\n".join(lines[start:end])
        if re.match(r"^\d+\.", block):
            section = normalized(block)
            continue
        if block.startswith("Статья"):
            header, sep, block = block.partition("I графа II графа III графа\n")
            if not sep:
                raise ValueError(f"Проверьте заголовок таблицы на с. {pages[start]}")
            start += header.count("\n") + 1
        number = int(block.split()[0])
        if number != len(articles) + 1:
            raise ValueError(f"Нарушена последовательность статей на с. {pages[start]}")
        span = "–".join(dict.fromkeys([pages[start], pages[end - 1]]))
        articles[number] = (section, span, block)
    if len(articles) != 88:
        raise ValueError("Проверьте границы статей и полноту раздела II")
    return edition, articles


def verify(number, data, edition, reference):
    section, pages, text = reference
    # At these page breaks the cells precede part or all of the row label.
    split_rows = {
        29: ("Д Д Д", "нарушением зрительных или двигательных функций на обоих\nглазах"),
        38: ("В В Б (В - ИНД)", "полости, кариесом кости и (или) сочетающийся с хроническими\n"
                                "заболеваниями околоносовых пазух"),
        56: ("В В Б (В - ИНД)", "б) с умеренным нарушением дыхательной, обонятельной,\n"
                                "жевательной, глотательной и речевой функций"),
        80: ("В В Б\n(В - ИНД)", "пластическим материалом, с дефектом менее 40 кв.\n"
                               "см, замещенным пластическим материалом"),
    }
    if number in split_rows:
        cells, tail = split_rows[number]
        text = text.replace(f"\n{cells}\n{tail}\n", f"\n{tail}\n{cells}\n", 1)
    text = normalized(text)
    # PDF p. 114 shows ± before 1 cm in point б, missing in the text layer.
    if number == 76 and edition == "16.11.2026":
        text = text.replace("на уровне 1 см от плоскости гименального кольца",
                            "на уровне ± 1 см от плоскости гименального кольца", 1)
    full_section = " ".join([data["section"], *data.get("section_notes", [])])
    if data["edition"] != edition or not data["section"] or section != full_section:
        raise ValueError(f"Статья {number}. Проверьте редакцию и раздел")
    checked = date.fromisoformat(data["checked"])
    if not datetime.strptime(edition, "%d.%m.%Y").date() <= checked <= date.today():
        raise ValueError(f"Статья {number}. Проверьте дату сверки")
    if not data["rows"]:
        raise ValueError(f"Статья {number}. Нет строк таблицы")
    parts = [str(number), data["title"]]
    for i, row in enumerate(data["rows"]):
        prefix = chr(ord("а") + i) + ") "
        if len(row) == 1 and row[0] and row[0].startswith(prefix + "утратил силу. - "):
            parts.append(row[0])
            continue
        if len(row) != 4 or not all(cell.strip() for cell in row[1:]):
            raise ValueError(f"Статья {number}. Нужны пункт и три заполненные графы")
        # A single unlettered row gives the categories for the whole article.
        if row[0] is None and len(data["rows"]) == 1:
            parts.extend(row[1:])
        elif row[0] and row[0].startswith(prefix):
            parts.extend(row)
        else:
            raise ValueError(f"Статья {number}. Проверьте порядок пунктов")
        for cell in row[1:]:
            if not re.fullmatch(r"-|Б - 4|[АБВГД](?:-[1-4])?(?:\s*\([АБВГД]\s*-\s*ИНД\))?", cell):
                raise ValueError(f"Статья {number}. Проверьте обозначение {cell!r}")
    parts.append(data.get("table_note", ""))
    for paragraph in data["paragraphs"]:
        parts.extend([paragraph, data["paragraph_note"]])
    actual = normalized(" ".join(parts))
    if actual != text:
        pos = next((i for i, (a, b) in enumerate(zip(text, actual)) if a != b),
                   min(len(text), len(actual)))
        raise ValueError(f"Статья {number}, с. {pages}. Расхождение в позиции {pos}.\n"
                         f"PDF: {text[pos:pos+70]}\nJSON: {actual[pos:pos+70]}")
    # The BMI fraction is a graphic on PDF p. 63, absent from pdftotext.
    formula = data.get("pdf_formula")
    if number == 13 and not formula:
        raise ValueError("Статья 13. Отсутствует формула ИМТ")
    if formula and (data["paragraphs"].count(formula["after"]) != 1
                    or not int(pages.split("–")[0]) <= formula["page"] <= int(pages.split("–")[-1])):
        raise ValueError(f"Статья {number}. Проверьте положение формулы и страницу PDF")
    return pages


def template(name):
    return Template((ROOT / "templates" / name).read_text(encoding="utf-8"))


def tree_icons():
    # The tab icon is separate from the footer and back-to-top mark.
    def svg_uri(name):
        path = ROOT / "templates" / name
        if not path.is_file():
            return ""
        return "data:image/svg+xml," + quote(path.read_text(encoding="utf-8").strip())

    favicon_uri = svg_uri("favicon.svg")
    mark_uri = svg_uri("tree.svg")
    favicon = f'<link rel="icon" type="image/svg+xml" href="{favicon_uri}">' if favicon_uri else ""
    mark = f'<img src="{mark_uri}" width="20" height="20" alt="">' if mark_uri else ""
    return favicon, mark


def reading_copy(data):
    """Prepare display text after verifying the complete source data."""
    def visible(text):
        if text.startswith(("(в ред. Постановлен", "(абзац введен Постановлением")):
            return False
        if re.match(r"\(статья \d+ в ред\. Постановлен", text):
            return False
        return not re.match(r"Абзацы? .*утратили? силу\. - Постановление", text, re.I)

    result = data.copy()
    result["title"] = data["title"].removesuffix(":")
    for key in ("section_notes", "paragraphs"):
        result[key] = [p for p in data.get(key, []) if visible(p)]
    for key in ("table_note", "paragraph_note"):
        if not visible(data.get(key, "")):
            result[key] = ""
    return result


def render_paragraphs(data):
    output = []
    items = []
    list_intro = False
    formula = data.get("pdf_formula")

    def flush_list():
        if items:
            output.append("          <ul>")
            output.extend(f"            <li>{item}</li>" for item in items)
            output.append("          </ul>")
            items.clear()

    for paragraph in data["paragraphs"]:
        text = escape(paragraph, quote=False)
        text = re.sub(r"\bм2\b", "м<sup>2</sup>", text)
        if list_intro and paragraph[:1].islower():
            items.append(f"<p>{text}</p>")
            continue

        flush_list()
        list_intro = paragraph.endswith(":")
        if list_intro and paragraph.startswith(("К пункту ", "Статья предусматривает")):
            output.append(f"          <h3>{text}</h3>")
        else:
            # When the reference is part of a sentence, keep it in the paragraph.
            lead = re.match(
                r'^(?:(?:К|По) пункту|Пункт) "[а-я]"(?: (?:также )?(?:относятся|относится|предусматривает|применяется))?(?= |$)',
                text)
            if lead:
                text = f"<strong>{lead[0]}</strong>{text[lead.end():]}"
                output.append(f'          <p class="point-start">{text}</p>')
            else:
                output.append(f"          <p>{text}</p>")
        if formula and paragraph == formula["after"]:
            fields = {key: escape(str(value)) for key, value in formula.items()}
            output.append(template("formula.html").substitute(fields).rstrip())
    flush_list()
    return "\n".join(output)


def section_id(section):
    """Stable anchor derived from the official section number."""
    return f"section-{section.split('.', 1)[0]}"


# Editorial labels for navigation only; official titles remain in the JSON,
# heading and browser title of each article.
NAV_TITLES = {1: "Кишечные инфекции"}


def article_range(entries):
    """Describe the published set without implying missing articles exist."""
    runs = []
    for number, _ in entries:
        if runs and number == runs[-1][-1] + 1:
            runs[-1].append(number)
        else:
            runs.append([number])
    if len(entries) == 1:
        return f"Статья {entries[0][0]}"
    return "Статьи " + ", ".join(
        str(run[0]) if len(run) == 1 else f"{run[0]}–{run[-1]}"
        for run in runs)


def render_navigation(groups, number, current_section):
    """Use the same verified article index for both responsive menus."""
    output = []
    for section, entries in groups.items():
        opened = ' open class="current-section"' if section == current_section else ''
        output.append(f'          <details{opened}>')
        output.append(f'            <summary>{escape(section)}</summary>')
        output.append('            <ul>')
        for other, title in entries:
            current = ' aria-current="page"' if other == number else ''
            output.append(f'              <li><a href="{other}.html"{current}>'
                          f'<span class="nav-number">{other}.</span> '
                          f'<span>{escape(title, quote=False)}</span></a></li>')
        output.extend(['            </ul>', '          </details>'])
    return "\n".join(output)


def render():
    edition, references = read_source()
    css_version = hashlib.sha256((SITE / "styles.css").read_bytes()).hexdigest()[:12]
    page = template("page.html")
    favicon, mark = tree_icons()
    article = template("article.html")
    notes_template = template("notes.html")
    files = sorted((ROOT / "content").glob("*.json"), key=lambda f: int(f.stem))
    if not files:
        raise ValueError("Нет статей для сборки")
    output = {}
    groups = {}
    articles = []
    checked = []
    # Verify and index the entire published set before rendering any menus.
    for path in files:
        number = int(path.stem)
        data = json.loads(path.read_text(encoding="utf-8"))
        verify(number, data, edition, references[number])
        checked.append(date.fromisoformat(data["checked"]))
        data = reading_copy(data)
        articles.append((number, data))
        groups.setdefault(data["section"], []).append((number, NAV_TITLES.get(number, data["title"])))

    for number, data in articles:
        title = escape(data["title"], quote=False)
        section = escape(data["section"])
        navigation = render_navigation(groups, number, data["section"])
        rows = []
        for index, (label, *cells) in enumerate(data["rows"], 1):
            rows.append('            <tr role="row">')
            if label is None:
                rows.append(f'              <th scope="row" role="rowheader" class="whole-article">{number}</th>')
            else:
                letter, description = label.split(" ", 1)
                suffix = " " + escape(description, quote=False) if cells else ""
                rows.append(f'              <th scope="row" role="rowheader" id="point-{index}">'
                            f'<span class="point-letter">{escape(letter)}</span>{suffix}</th>')
            if cells:
                for graph, cell in zip(("I", "II", "III"), cells):
                    rows.append(f'              <td role="cell" class="category">'
                                f'<span class="mobile-graph" aria-hidden="true">Графа {graph}</span>'
                                f'<span class="category-value">{escape(cell)}</span></td>')
            else:
                rows.append('              <td role="cell" colspan="3" class="revoked-cell">Утратил силу</td>')
            rows.append("            </tr>")
        section_notes = ""
        if data.get("section_notes"):
            intro = [f"          <p>{escape(p, quote=False)}</p>" for p in data["section_notes"]]
            section_notes = "\n" + template("section-notes.html").substitute(
                paragraphs="\n".join(intro)).rstrip()
        notes = ""
        if data["paragraphs"]:
            note = escape(data["paragraph_note"])
            notes = "\n" + notes_template.substitute(
                paragraphs=render_paragraphs(data),
                note=f"\n          <small>Все абзацы пояснений {note}</small>" if note else "")
        table_note = escape(data.get("table_note", ""))
        content = article.substitute(
            number=number, title=title, section=section,
            section_id=section_id(data["section"]), navigation=navigation,
            rows="\n".join(rows),
            row_heading="Наименование болезней" if data["rows"][0][0] else "Статья",
            table_note=f'\n        <small>{table_note}</small>' if table_note else "",
            notes_link='\n            <nav class="article-jumps" aria-label="В этой статье"><a href="#notes">К пояснениям</a></nav>' if notes else "",
            notes=notes, section_notes=section_notes)
        output[SITE / f"articles/{number}.html"] = page.substitute(
            css_version=css_version,
            title=f"Статья {number}. {title} — Расписание болезней", prefix="../",
            favicon=favicon, mark=mark, content=content.rstrip())

    contents = []
    for section, entries in groups.items():
        contents.extend([
            f'        <details class="contents-section" id="{section_id(section)}">',
            f'          <summary><span class="contents-label">',
            f'            <span class="contents-title">{escape(section)}</span>',
            f'            <span class="contents-range">{article_range(entries)}</span>',
            '          </span></summary>', "          <ul>"])
        for number, title in entries:
            contents.append(f'            <li><a href="articles/{number}.html">'
                            f'<strong>Статья {number}</strong> <span>{escape(title, quote=False)}</span></a></li>')
        contents.extend(["          </ul>", "        </details>"])
    index = template("index.html").substitute(
        edition=edition, checked=max(checked).strftime("%d.%m.%Y"), contents="\n".join(contents))
    output[SITE / "index.html"] = page.substitute(
        css_version=css_version,
        title="Расписание болезней", prefix="", favicon=favicon, mark=mark, content=index.rstrip())
    output[SITE / "guide.html"] = page.substitute(
        css_version=css_version,
        title="Как пользоваться Расписанием болезней", prefix="",
        favicon=favicon, mark=mark, content=template("guide.html").template.rstrip())
    return output


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--write", action="store_true", help="Записать проверенные страницы")
    parser.add_argument("--show", type=int, help="Показать текст статьи из выгрузки PDF")
    args = parser.parse_args()
    if args.show is not None:
        edition, references = read_source()
        if args.show not in references:
            parser.error("В этой редакции доступны статьи 1–88")
        section, pages, text = references[args.show]
        print(f"Редакция {edition}, с. {pages}\n{section}\n{text}")
        return
    output = render()
    extra = set((SITE / "articles").glob("*.html")) - output.keys()
    if extra:
        raise ValueError(f"Страницы без данных: {extra}")
    if not (SITE / "styles.css").is_file():
        raise ValueError("Отсутствует site/styles.css")
    for path, html in output.items():
        if args.write:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(html, encoding="utf-8")
        elif not path.exists() or path.read_text(encoding="utf-8") != html:
            raise ValueError(f"Обновите {path.name} командой python3 tools/site.py --write")
    print(f"Проверены оглавление, инструкция и статьи ({len(output) - 2})")


if __name__ == "__main__":
    main()
