"""Read a complete ConsultantPlus printout; keep only the schedule in sources/565.txt."""

import hashlib
import re
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path


@dataclass
class Document:
    edition: str
    digest: str
    schedule: str
    context: dict


def unpack(raw, digest):
    dates = set(re.findall(r"[N№]\s*565\s*\(ред\. от (\d{2}\.\d{2}\.\d{4})\)", raw))
    if len(dates) != 1 or not re.search(r"от 4 июля 2013 г\. [N№] 565", raw):
        raise ValueError("Не удалось однозначно определить Постановление № 565 и редакцию")
    edition = dates.pop()
    datetime.strptime(edition, "%d.%m.%Y")
    lines = []
    pages = raw.rstrip("\f").split("\f")
    for number, page in enumerate(pages, 1):
        lines.append(f"[PDF {number}]")
        for line in page.splitlines():
            if re.match(r"^\d\d/\d\d/\d{4}, .*КонсультантПлюс", line):
                continue
            if re.match(r"^https?://", line) and ("consultant.ru/" in line or "cacheid=" in line):
                counter = re.search(r"(\d+)/(\d+)\s*$", line)
                if counter and tuple(map(int, counter.groups())) != (number, len(pages)):
                    raise ValueError(f"Нарушена нумерация PDF на с. {number}")
                continue
            if line.strip():
                lines.append(line.rstrip())
    if "cacheid=" in "\n".join(lines):
        raise ValueError("Проверьте колонтитулы PDF")
    if lines.count("II. Расписание болезней") != 1:
        raise ValueError("Неоднозначные границы раздела II")
    start = lines.index("II. Расписание болезней")
    appendix = next((i for i in range(start - 1, -1, -1)
                     if re.fullmatch(r"Приложение [N№] 1", lines[i])), None)
    if appendix is None:
        raise ValueError("Нет приложения № 1")
    general = lines.index("I. Общие положения", appendix, start)
    end = lines.index("Таблица 1", start)
    if "I графа II графа III графа" not in lines[start:end] or not any(
            s.startswith("II. Расписание увечий") for s in lines[end:]):
        raise ValueError("Нужен полный PDF с текстовым слоем. Проверьте границы приложений")
    first_page = next(line for line in reversed(lines[:start]) if line.startswith("[PDF "))
    body = "\n".join([first_page, *lines[start:end]])
    if "://" in body or "КонсультантПлюс" in body:
        raise ValueError("Проверьте колонтитулы PDF")

    def with_page(first, last):
        page = next(s for s in reversed(lines[:first]) if s.startswith("[PDF "))
        return [page, *lines[first:last]]

    context = {"До общих положений приложения № 1": lines[:general],
               "Общие положения приложения № 1": with_page(general, start),
               "Таблица 1 и остальной документ": with_page(end, len(lines))}
    return Document(edition, digest, f"Редакция {edition}\nSHA-256 {digest}\n{body}\n", context)


def read_pdf(pdf):
    content = pdf.read_bytes()
    raw = subprocess.check_output(["pdftotext", "-raw", "-enc", "UTF-8", "-", "-"], input=content)
    return unpack(raw.decode("utf-8"), hashlib.sha256(content).hexdigest())


if __name__ == "__main__":
    print(read_pdf(Path(sys.argv[1])).schedule, end="")
