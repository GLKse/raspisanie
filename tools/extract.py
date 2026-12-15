"""Extract the article pages of the ConsultantPlus printout to standard output."""

import hashlib
import re
import subprocess
import sys
from pathlib import Path


def extract(pdf):
    raw = subprocess.check_output(["pdftotext", "-raw", str(pdf.resolve()), "-"],
                                  encoding="utf-8")
    edition = re.search(r"N 565 \(ред\. от (\d{2}\.\d{2}\.\d{4})\)", raw)
    if not edition:
        sys.exit("Не найдена дата редакции Постановления № 565")

    lines = []
    for number, page in enumerate(raw.split("\f"), 1):
        lines.append(f"[PDF {number}]")
        for line in page.splitlines():
            if re.match(r"^\d\d/\d\d/\d{4}, .*КонсультантПлюс|^https?://", line):
                continue
            lines.append(line.rstrip())

    start = lines.index("II. Расписание болезней")
    end = lines.index("Таблица 1", start)
    first_page = next(line for line in reversed(lines[:start]) if line.startswith("[PDF "))
    body = "\n".join([first_page, *lines[start:end]])
    if "://" in body or "cacheid=" in body or "КонсультантПлюс" in body:
        sys.exit("Проверьте колонтитулы PDF")
    print(f"Редакция {edition[1]}")
    print("SHA-256", hashlib.sha256(pdf.read_bytes()).hexdigest())
    print(body)


if __name__ == "__main__":
    extract(Path(sys.argv[1]))
