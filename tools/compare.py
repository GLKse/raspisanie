"""Structured, conservative comparison of two schedules. No writes."""

import difflib
import re

from schedule import normalized, table_text

CELL = r"(?:-|Б - 4|[АБВГД](?:-[1-4])?(?:\s*\([АБВГД]\s*-\s*ИНД\))?)"
TRIPLE = re.compile(rf"(?<!\S)({CELL}) ({CELL}) ({CELL})(?!\S)")
POINT = re.compile(r'(?<!\S)([а-я])\) ')
REPEAL = re.compile(
    r'[а-я]\) утратил силу\.(?: - Постановление Правительства РФ от \d{2}\.\d{2}\.\d{4} [N№] \d+\.?)?',
    re.I)
NOTICE = re.compile(r'^\((?:в ред\.|статья |абзац )[^()]*\)(?: |$)')


def parse(number, reference):
    section, pages, raw = reference
    _, _, text = table_text(number, raw).partition(" ")
    item = dict(section=section, pages=pages, rows={}, title="", notes="", table_note="")
    if re.match(r"утратила? силу\b", text, re.I):
        return dict(item, title=text, revoked=True)
    first = TRIPLE.search(text)
    marker = POINT.search(text)
    if not first and not marker:
        raise ValueError("нет трёх граф")
    if marker and (not first or marker.start() < first.start()):
        item["title"] = text[:marker.start()].strip()
        text = text[marker.start():]
        while match := POINT.match(text):
            key = match[1]
            if key <= max(item["rows"], default=""):
                raise ValueError("повтор или нарушение порядка букв")
            repeal = REPEAL.match(text)
            if repeal:
                item["rows"][key] = [repeal[0]]
                text = text[repeal.end():].lstrip()
                continue
            cells = TRIPLE.search(text)
            if not cells or POINT.search(text, match.end(), cells.start()):
                raise ValueError(f"неоднозначные графы пункта {key}")
            item["rows"][key] = [text[:cells.start()].strip(), *cells.groups()]
            text = text[cells.end():].lstrip()
    else:
        item["title"] = text[:first.start()].strip()
        item["rows"]["—"] = [None, *first.groups()]
        text = text[first.end():].lstrip()
    if not item["title"] or TRIPLE.search(text) or re.search(r" [а-я]\) утратил силу", text):
        raise ValueError("проверьте границы таблицы")
    if notice := NOTICE.match(text):
        item["table_note"] = notice[0].strip()
        text = text[notice.end():]
    item["notes"] = text
    return item


def word_changes(before, after):
    """Treat punctuation, numbers and short words (including «не») as tokens."""
    def tokens(text):
        return re.findall(r"\w+|[^\w\s]", text)

    left, right = tokens(before), tokens(after)
    matcher = difflib.SequenceMatcher(None, left, right, autojunk=False)
    for op, a, b, c, d in matcher.get_opcodes():
        if op != "equal":
            context = " ".join(left[max(0, a - 6):a])
            tail = " ".join(left[b:b + 6])
            removed = " ".join(left[a:b]) or "∅"
            added = " ".join(right[c:d]) or "∅"
            yield f"{context} ⟦{removed} → {added}⟧ {tail}".strip()


def delta(before, after):
    return " / ".join(word_changes(before, after)) or f"интервалы: {before} → {after}"


def changes(old, new):
    if old is None:
        return ["добавлена статья" + (" (утратила силу)" if new.get("revoked") else "")]
    if new is None:
        return ["статья отсутствует (проверить удаление)"]
    if old.get("revoked") != new.get("revoked"):
        return ["статья утратила силу" if new.get("revoked") else "статья восстановлена"]
    result = []
    for key, name in (("section", "раздел / общие положения"), ("title", "название"),
                      ("table_note", "пометка таблицы"), ("notes", "пояснения")):
        if old[key] != new[key]:
            result.append(f"{name}: {delta(old[key], new[key])}")
    for letter in sorted(old["rows"].keys() | new["rows"].keys()):
        a, b = (item["rows"].get(letter) for item in (old, new))
        label = f"пункт {letter}" if letter != "—" else "вся статья"
        if a is None:
            result.append(f"{label}: добавлен" + (" (утратил силу)" if len(b) == 1 else ""))
        elif b is None:
            result.append(f"{label}: удалён")
        elif len(a) != len(b):
            result.append(f"{label}: " + ("утратил силу" if len(b) == 1 else "восстановлен"))
        else:
            for field, left, right in zip(("текст", "графа I", "графа II", "графа III"), a, b):
                if left != right:
                    if field != "текст":
                        kind = "оформление, " if left.replace(" ", "") == right.replace(" ", "") else ""
                        result.append(f"{kind}{label}, {field}: ⟦{left} → {right}⟧")
                        continue
                    result.append(f"{label}, {field}: {delta(left, right)}")
    return result


def context_parts(lines):
    """Break on legal paragraph numbers and graph definitions, not PDF pages."""
    text = normalized("\n".join(s for s in lines if not re.fullmatch(r"\[PDF \d+\]", s)))
    return re.split(r" (?=(?:\d+(?:\.\d+)?\. |I{1,3} графа - |[АБВГД] - |ИНД - ))", text)


def context_diff(old, new):
    for key in old:
        before, after = context_parts(old[key]), context_parts(new[key])
        if before != after:
            lines = []
            for op, a, b, c, d in difflib.SequenceMatcher(None, before, after, autojunk=False).get_opcodes():
                if op == "equal":
                    continue
                if b - a == d - c == 1 and len(before[a]) + len(after[c]) < 20000:
                    lines.append(delta(before[a], after[c]))
                lines.extend("- " + line for line in before[a:b])
                lines.extend("+ " + line for line in after[c:d])
            yield key, "\n".join(lines)


def paragraphs(text, raw):
    # Keep only likely paragraph boundaries. All changed paragraphs require visual review.
    if not text:
        return []
    offsets = set()
    for boundary in re.finditer(r'[.;:)!?]\n', raw):
        tail = normalized(raw[boundary.end():])
        if tail and text.endswith(" " + tail):
            offsets.add(len(text) - len(tail))
    cuts = [0, *sorted(offsets), len(text)]
    return [text[a:b].strip() for a, b in zip(cuts, cuts[1:])]


def edit_paragraph(data, before, after):
    """Keep manual paragraph boundaries for a local edit within a single paragraph."""
    first = next((i for i, (a, b) in enumerate(zip(before, after)) if a != b),
                 min(len(before), len(after)))
    shared_end = 0
    for a, b in zip(reversed(before[first:]), reversed(after[first:])):
        if a != b:
            break
        shared_end += 1
    end = len(before) - shared_end
    note = data["paragraph_note"]
    parts = data["paragraphs"][:]
    offset = 0
    for i, paragraph in enumerate(parts):
        if offset <= first and end <= offset + len(paragraph):
            replacement = after[first:len(after) - shared_end]
            parts[i] = paragraph[:first-offset] + replacement + paragraph[end-offset:]
            rebuilt = normalized(" ".join(f"{p} {note}" for p in parts))
            if parts[i].strip() and rebuilt == after:
                data["paragraphs"] = parts
                return True
        offset += len(paragraph) + 1 + (len(note) + 1 if note else 0)
    return False


def draft(current, old, new, raw):
    """Reuse verified paragraph boundaries and PDF-only data wherever possible."""
    data = dict(current)
    data.update(title=new["title"], rows=list(new["rows"].values()))
    if "table_note" in current or new["table_note"]:
        data["table_note"] = new["table_note"]
    if not old or new["section"] != old["section"]:
        heading = data.get("section", "")
        if heading and new["section"].startswith(heading + " "):
            data["section_notes"] = [new["section"][len(heading)+1:]]
        else:
            data["section"] = new["section"]
            data.pop("section_notes", None)
    if not old or (old["notes"] != new["notes"]
                   and not edit_paragraph(data, old["notes"], new["notes"])):
        data.update(paragraphs=paragraphs(new["notes"], raw), paragraph_note="")
    if new.get("revoked"):
        data.pop("pdf_formula", None)
    return data
