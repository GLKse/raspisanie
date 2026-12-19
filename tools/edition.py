"""Prepare and validate a separate edition workspace. Never write to the checkout."""

import argparse
import difflib
import hashlib
import json
import re
import shutil
import subprocess
import sys
from datetime import date, datetime
from pathlib import Path

from compare import changes, context_diff, delta, draft, parse
from extract import read_pdf
from schedule import split_source, table_text

ROOT = Path(__file__).resolve().parents[1]


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def checksum(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def baseline(old, saved):
    if old.digest != saved.splitlines()[1].removeprefix("SHA-256 "):
        raise ValueError("Нужен исходный полный PDF с SHA-256 из sources/565.txt")
    if old.schedule != saved:
        raise ValueError("Повторная выгрузка отличается. Сверьте версию Poppler и границы вручную")


def analyze(saved, incoming):
    old_headers, new_headers = {}, {}
    _, before = split_source(saved, old_headers)
    _, after = split_source(incoming, new_headers)
    for number in sorted(before.keys() | after.keys()):
        a, b = before.get(number), after.get(number)
        old = parse(number, a) if a else None
        reasons = []
        try:
            new = parse(number, b) if b else None
        except ValueError as exc:
            # No guessed cells or false deletion when a new table is unreadable.
            yield number, a, b, old, None, [f"Не разобрано: {exc}"], ["ручной разбор PDF"]
            continue
        edits = changes(old, new)
        if (a and b and not (old.get("revoked") or new.get("revoked"))
                and old_headers[number] != new_headers[number]):
            edits.append("заголовок таблицы: " + delta(old_headers[number], new_headers[number]))
        if edits:
            reasons.append("изменение, проверить текст и графы")
            if a and b and any(re.search(r"[-\xad]\n", ref[2]) for ref in (a, b)):
                def joined(ref):
                    return table_text(number, re.sub(r"(?<=\w)[-\xad]\n(?=[а-яё])", "", ref[2]))
                if joined(a) == joined(b) and a[2] != b[2]:
                    reasons.append("возможный перенос внутри слова — проверить дефис по PDF")
        if b and not new_headers[number] and not new.get("revoked"):
            reasons.append("таблица без собственной шапки")
        if a and b:
            if not edits and a[2] != b[2]:
                edits.append("техническое: переносы строк или порядок извлечения")
            if a[1] != b[1]:
                edits.append("техническое: пагинация")
        if b and (number in (13, 76) or re.search(r"[±²³≤≥°�]|\bм[23]\b|формул", b[2], re.I)):
            reasons.append("формула / специальные знаки")
        if b and (number in (29, 38, 56, 80) or "–" in b[1] or "ИНД" in b[2]):
            reasons.append("разрыв страницы / положение ячеек")
        yield number, a, b, old, new, edits, reasons


def compare(old_path, new_path, out):
    saved = (ROOT / "sources/565.txt").read_text(encoding="utf-8")
    subprocess.run([sys.executable, "tools/site.py"], cwd=ROOT, check=True)
    old = read_pdf(old_path)
    baseline(old, saved)
    new = read_pdf(new_path)
    out.mkdir(parents=True)
    content = out / "content"
    content.mkdir()
    (out / "565.txt").write_text(new.schedule, encoding="utf-8")
    raw_diff = difflib.unified_diff(saved.splitlines(), new.schedule.splitlines(), "Было", "Стало", lineterm="")
    (out / "extraction.diff").write_text("\n".join(raw_diff), encoding="utf-8")
    report = [f"Редакции {old.edition} → {new.edition}", f"Было SHA-256 {old.digest}",
              f"Стало SHA-256 {new.digest}", "", "ИНСТРУКЦИЯ И ОБЩИЕ ПОЛОЖЕНИЯ"]
    tasks = {"guide": "Сверить правила граф I–III, категории, ИНД, остальные положения и инструкцию",
             "visual": "Проверить изображения, границы, заголовки и порядок граф таблиц"}
    for key in old.context:
        spans = []
        for document in (old, new):
            pages = [s[5:-1] for s in document.context[key] if s.startswith("[PDF ")]
            spans.append(f"{pages[0]}–{pages[-1]}")
        report.append(f"{key}: с. {spans[0]} → {spans[1]}")
    differences = list(context_diff(old.context, new.context))
    for key, diff in differences:
        report.extend([key, diff])
    if not differences:
        report.append("Текст за пределами расписания совпадает после нормализации")
    report.extend(["", "СТАТЬИ. Слева старые страницы, справа новые. ∅ — нет текста."])
    results = {}
    sections = {}
    for path in (ROOT / "content").glob("*.json"):
        existing = load(path)
        sections[" ".join([existing["section"], *existing.get("section_notes", [])])] = existing

    for n, a, b, previous, current, edits, reasons in analyze(saved, new.schedule):
        data = load(ROOT / f"content/{n}.json") if a else {}
        span = f"{a[1] if a else '—'} → {b[1] if b else '—'}"
        if b and current:
            candidate = draft(data, previous, current, b[2])
            if current["section"] in sections:
                known = sections[current["section"]]
                candidate["section"] = known["section"]
                if "section_notes" in known:
                    candidate["section_notes"] = known["section_notes"]
            candidate.update(edition=new.edition, checked=None)
            if n == 76 and "на уровне 1 см от плоскости гименального кольца" in table_text(n, b[2]):
                # A draft only. Include a separate decision for this missing glyph.
                tasks["sign-76"] = "На изображении перед 1 см есть ±? Сверить pdf_plus_minus и текст."
                candidate["pdf_plus_minus"] = True
                candidate["paragraphs"] = [
                    p.replace("на уровне 1 см от плоскости гименального кольца",
                              "на уровне ± 1 см от плоскости гименального кольца")
                    for p in candidate["paragraphs"]]
            else:
                candidate.pop("pdf_plus_minus", None)
            if candidate.get("pdf_formula"):
                reasons.append("сверить формулу и обновить pdf_formula.page")
            write_json(content / f"{n}.json", candidate)
        if reasons:
            tasks[str(n)] = f"с. {span}: " + ", ".join(reasons)
        results[str(n)] = dict(before=previous, after=current, changes=edits, review=reasons,
                               raw_before=a[2] if a else None, raw_after=b[2] if b else None)
        report.extend([f"Статья {n}, с. {span}", *("  " + s for s in edits or ["текст совпадает"])])
        if reasons:
            report.append("  Визуально: " + ", ".join(reasons))
    changed = [key for key, row in results.items()
               if any(not s.startswith("техническое:") for s in row["changes"])]
    report.insert(3, "Статьи для разбора изменений: " + (", ".join(changed) or "нет"))
    write_json(out / "articles.json", results)
    (out / "report.txt").write_text("\n".join(report) + "\n", encoding="utf-8")
    write_json(out / "review.json", {key: {"task": task, "decision": ""} for key, task in tasks.items()})
    write_json(out / "inputs.json", dict(old=old.digest, new=new.digest, source=checksum(out / "565.txt"),
                                         required=list(tasks)))
    print(f"{out}/report.txt — статей {len(results)}, заданий для проверки {len(tasks)}")


def check(out):
    """Stage a build only after review. Never execute scripts from the report folder."""
    meta = load(out / "inputs.json")
    saved = (ROOT / "sources/565.txt").read_text(encoding="utf-8")
    if meta["old"] != saved.splitlines()[1].removeprefix("SHA-256 "):
        raise ValueError("Исходная редакция изменилась. Повторите сравнение")
    if checksum(out / "565.txt") != meta["source"]:
        raise ValueError("Выгрузка изменена. Повторите сравнение")
    pending = load(out / "review.json")
    for key in meta["required"]:
        if not pending[key]["decision"].strip():
            raise ValueError(f"Нет результата сверки: {key}")
    edition, articles = split_source((out / "565.txt").read_text(encoding="utf-8"))
    previous = saved.splitlines()[0].removeprefix("Редакция ")
    if datetime.strptime(edition, "%d.%m.%Y") <= datetime.strptime(previous, "%d.%m.%Y"):
        raise ValueError("Для обновления нужна более поздняя редакция")
    if {f.name for f in (out / "content").glob("*.json")} != {f"{n}.json" for n in articles}:
        raise ValueError("Заполните отсутствующие JSON и проверьте состав статей")
    target = out / "build"
    target.mkdir()
    (target / "sources").mkdir()
    shutil.copyfile(out / "565.txt", target / "sources/565.txt")
    for folder in ("tools", "templates"):
        shutil.copytree(ROOT / folder, target / folder)
    (target / "site").mkdir()
    shutil.copyfile(ROOT / "site/styles.css", target / "site/styles.css")
    (target / "content").mkdir()
    for n in articles:
        data = load(out / f"content/{n}.json")
        data["checked"] = date.today().isoformat()
        write_json(target / f"content/{n}.json", data)
    for args in (["tools/site.py", "--write"], ["tools/site.py"], ["tools/smoke.py"]):
        subprocess.run([sys.executable, *args], cwd=target, check=True)
    (target / "PASSED").write_text(meta["new"] + "\n", encoding="utf-8")
    print("Проверено. Рабочее дерево не изменено:", target)


def images(out, pdf, pages):
    meta = load(out / "inputs.json")
    digest = checksum(pdf)
    if digest not in (meta["old"], meta["new"]):
        raise ValueError("PDF не относится к этому сравнению")
    folder = out / "images" / digest
    folder.mkdir(parents=True, exist_ok=True)
    for page in pages:
        if page < 1:
            raise ValueError("Номер страницы должен быть положительным")
        subprocess.run(["pdftoppm", "-f", str(page), "-l", str(page), "-singlefile", "-png",
                        "-r", "160", str(pdf.resolve()), str(folder / str(page))], check=True)
    print(folder)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    create = sub.add_parser("compare")
    create.add_argument("old", type=Path)
    create.add_argument("new", type=Path)
    visual = sub.add_parser("images")
    visual.add_argument("out", type=Path)
    visual.add_argument("pdf", type=Path)
    visual.add_argument("pages", type=int, nargs="+")
    for command in (create, sub.add_parser("check")):
        command.add_argument("out", type=Path)
    args = parser.parse_args()
    out = args.out.resolve()
    if out == ROOT or ROOT in out.parents:
        parser.error("Выберите отдельный каталог вне репозитория")
    if args.command == "compare":
        compare(args.old, args.new, out)
    elif args.command == "images":
        images(out, args.pdf, args.pages)
    else:
        check(out)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        sys.exit(f"Проверка остановлена: {error}")
