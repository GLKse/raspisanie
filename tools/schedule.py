"""Shared boundaries and PDF line-wrap handling for build and review."""

import re


def normalized(text):
    # Superscript 2 in square metres can split punctuation onto the next line.
    text = re.sub(r"\bм2\n(?=[,;)])", "м2", text)
    # The PDF wraps compounds such as «военно-медицинских» after the hyphen.
    return " ".join(re.sub(r"(\w)-\n(?=[а-яё])", r"\1-", text).split())


def split_source(raw, headers=None):
    edition = raw.splitlines()[0].removeprefix("Редакция ")
    lines, pages = [], []
    page = None
    for line in raw.splitlines()[2:]:
        marker = re.fullmatch(r"\[PDF (\d+)\]", line)
        if marker:
            page = marker[1]
        elif line.strip():
            if page is None:
                raise ValueError("Нет номера страницы")
            pages.append(page)
            lines.append(line)
    if not lines or lines[0] != "II. Расписание болезней":
        raise ValueError("Нет заголовка раздела II")

    # A table can continue with a new article without repeating its header (e.g. 38).
    section_start = re.compile(r"^\d+\. (?![Уу]тратил)[А-Я]")
    article_start = re.compile(r"^(?:Статья )?\d+\.? (?:[А-Я]|утратил)")
    header_start = re.compile(r"^Статья( расписания)?$")
    starts = []
    for i, line in enumerate(lines):
        if re.match(r"^(?:Статья )?\d+\.\d+\.? [А-Я]", line):
            raise ValueError(f"Дробный номер на с. {pages[i]} требует проверки структуры")
        if section_start.match(line) or header_start.match(line) or article_start.match(line):
            starts.append(i)
    articles = {}
    section = header = None
    for start, end in zip(starts, starts[1:] + [len(lines)]):
        block = "\n".join(lines[start:end])
        if header_start.fullmatch(lines[start]):
            if header or not normalized(block).endswith("I графа II графа III графа"):
                raise ValueError(f"Проверьте заголовок таблицы на с. {pages[start]}")
            header = normalized(block)
            continue
        if section_start.match(lines[start]):
            if header:
                raise ValueError(f"Пустая таблица перед разделом на с. {pages[start]}")
            section = normalized(block)
            continue
        if not section:
            raise ValueError("Нет названия раздела")
        block = block.removeprefix("Статья ")
        number = int(block.split()[0].removesuffix("."))
        if number <= max(articles, default=0):
            raise ValueError(f"Нарушена последовательность статей на с. {pages[start]}")
        if headers is not None:
            headers[number] = header or ""
        header = None
        span = "–".join(dict.fromkeys([pages[start], pages[end - 1]]))
        articles[number] = (section, span, block)
    if not articles or header:
        raise ValueError("Проверьте границы статей и полноту раздела II")
    return edition, articles


def table_text(number, text):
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
    return normalized(text)
