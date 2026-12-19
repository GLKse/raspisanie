"""Offline fixtures: no PDF, network, or changes to the working tree required."""

import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import edition
from compare import context_diff, draft, parse
from extract import Document, unpack
from schedule import split_source

SOURCE = (ROOT / "sources/565.txt").read_text(encoding="utf-8")
HEADER = "Статья расписания\nболезней\nI графа II графа III графа\n"
ROW = "1 Инфекции:\nа) выраженные В В Б (В - ИНД)\nб) прочие - - Г\nСрок менее 6 месяцев."
SAMPLE = "Редакция 16.11.2026\nSHA-256 abc\n[PDF 10]\nII. Расписание болезней\n1. Болезни\n" + HEADER + ROW


def edits(new):
    return list(edition.analyze(SAMPLE, new))[0][-2]


class Comparison(unittest.TestCase):
    def test_all_saved_tables(self):
        _, refs = split_source(SOURCE)
        for n, reference in refs.items():
            with self.subTest(article=n):
                data = edition.load(ROOT / f"content/{n}.json")
                parsed = parse(n, reference)
                self.assertEqual(parsed["title"], data["title"])
                self.assertEqual(list(parsed["rows"].values()), data["rows"])
                self.assertEqual(draft(data, parsed, parsed, reference[2]), data)

    def test_word_negation_duration_and_graph(self):
        changed = SAMPLE.replace("менее 6", "не менее 8").replace("выраженные", "стойкие")
        changed = changed.replace("В В Б", "В Д Б").replace("Инфекции", "Иное")
        diff = "\n".join(edits(changed))
        for phrase in ("название", "пункт а, текст", "выраженные → стойкие",
                       "графа II: ⟦В → Д⟧", "пояснения", "∅ → не", "6 → 8"):
            self.assertIn(phrase, diff)
        self.assertNotIn("удалён", diff)

    def test_rewrap_pagination_and_spaces(self):
        self.assertEqual(edits(SAMPLE.replace("менее 6", "менее\n6")),
                         ["техническое: переносы строк или порядок извлечения"])
        self.assertEqual(edits(SAMPLE.replace("PDF 10", "PDF 12")), ["техническое: пагинация"])
        self.assertIn("оформление", edits(SAMPLE.replace("В - ИНД", "В-ИНД"))[0])
        self.assertIn("графа I:", edits(SAMPLE.replace("- - Г", "В - Г"))[0])

    def test_hyphen_at_break_requires_review(self):
        incoming = SAMPLE.replace("месяцев", "меся-\nцев")
        result = list(edition.analyze(SAMPLE, incoming))[0]
        self.assertIn("дефис", " ".join(result[-1]))
        self.assertIn("пояснения", " ".join(result[-2]))

    def test_repeal_is_not_deletion(self):
        repeal = "б) утратил силу. - Постановление Правительства РФ от 01.01.2026 N 1"
        self.assertIn("пункт б: утратил силу", edits(SAMPLE.replace("б) прочие - - Г", repeal)))
        self.assertIn("пункт б: удалён", edits(SAMPLE.replace("б) прочие - - Г\n", "")))
        self.assertIn("пункт в: добавлен", edits(SAMPLE.replace("Срок", "в) иные Д Д Д\nСрок")))
        self.assertEqual(edits(SAMPLE.replace(HEADER + ROW, "Статья 1. Утратила силу. - Закон")),
                         ["статья утратила силу"])

    def test_number_not_position(self):
        incoming = SAMPLE + "\n" + HEADER + "3 Лепра Д Д Д"
        result = list(edition.analyze(SAMPLE, incoming))
        self.assertEqual(result[1][-2], ["добавлена статья"])
        self.assertIn("отсутствует", list(edition.analyze(incoming, SAMPLE))[1][-2][0])
        with self.assertRaises(ValueError):
            split_source(SAMPLE + "\n" + HEADER + ROW)

    def test_problem_table(self):
        self.assertIn("Не разобрано", edits(SAMPLE.replace("В В Б", "В Б"))[0])

    def test_common_rules(self):
        self.assertIn("общие положения", edits(SAMPLE.replace("1. Болезни", "1. Болезни\nПравило."))[0])
        old = {"Общие": ["[PDF 51]", "I графа - при призыве"]}
        new = {"Общие": ["[PDF 54]", "I графа - при", "призыве"]}
        self.assertFalse(list(context_diff(old, new)))
        new["Общие"].insert(2, "повторном")
        self.assertIn("∅ → повторном", list(context_diff(old, new))[0][1])

    def test_full_printout_boundaries(self):
        raw = ("от 4 июля 2013 г. N 565\nПриложение N 1\nI. Общие положения\n"
               "I графа - граждане\n" + SAMPLE[SAMPLE.index("II. Расписание"):] +
               "\nТаблица 1\nII. Расписание увечий, заболеваний\n"
               "15/12/2026, 18:05 N 565 (ред. от 16.11.2026) КонсультантПлюс\n"
               "https://demo.consultant.ru/print 1/1\n")
        doc = unpack(raw, "abc")
        self.assertNotIn("увечий", doc.schedule)
        self.assertIn("I графа - граждане", doc.context["Общие положения приложения № 1"])
        with self.assertRaises(ValueError):
            unpack(raw.replace("1/1", "1/2"), "abc")
        with self.assertRaises(ValueError):
            edition.baseline(doc, SOURCE)

    def test_single_edit_keeps_boundaries(self):
        data = {"paragraphs": ["Первый.", "Второй."], "paragraph_note": "(в ред.)"}
        old = parse(1, ("1. Раздел", "1", ROW.replace("Срок менее 6 месяцев.",
                                                          "Первый. (в ред.) Второй. (в ред.)")))
        new = dict(old, notes=old["notes"].replace("Второй", "Другой"))
        candidate = draft(data, old, new, "")
        self.assertEqual(candidate["paragraphs"], ["Первый.", "Другой."])
        self.assertEqual(candidate["paragraph_note"], "(в ред.)")

    def test_review_and_build(self):
        # A synthetic text layer, never a real legal revision.
        source = SAMPLE.replace("16.11.2026", "01.01.2024") + "\n" + HEADER + "2 Болезнь Д Д Д"
        old = Document("01.01.2024", "abc", source, {})
        text = source.replace("01.01.2024", "02.01.2024").replace("abc", "def")
        text = text.replace("менее", "более").replace("2 Болезнь Д Д Д", "2 Утратила силу. - Закон")
        new = Document("02.01.2024", "def", text, {})
        with tempfile.TemporaryDirectory() as tmp, patch.object(edition, "ROOT", Path(tmp)):
            root = Path(tmp)
            out = root / "trial"
            for folder in ("tools", "templates"):
                shutil.copytree(ROOT / folder, root / folder)
            for folder in ("content", "sources", "site"):
                (root / folder).mkdir()
            shutil.copyfile(ROOT / "site/styles.css", root / "site/styles.css")
            (root / "sources/565.txt").write_text(source, encoding="utf-8")
            for n, ref in split_source(source)[1].items():
                data = draft({}, None, parse(n, ref), ref[2])
                data.update(edition=old.edition, checked="2024-01-01")
                edition.write_json(root / f"content/{n}.json", data)
            run = edition.subprocess.run
            run([sys.executable, "tools/site.py", "--write"], cwd=root, check=True)
            with patch.object(edition, "read_pdf", side_effect=[old, new]):
                edition.compare(None, None, out)
            self.assertIn("менее → более", (out / "report.txt").read_text(encoding="utf-8"))
            with self.assertRaisesRegex(ValueError, "Нет результата сверки"):
                edition.check(out)
            extracted = out / "565.txt"
            extracted.write_text(text + " ", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Выгрузка изменена"):
                edition.check(out)
            extracted.write_text(text, encoding="utf-8")
            review = edition.load(out / "review.json")
            for entry in review.values():
                entry["decision"] = "Тест"
            edition.write_json(out / "review.json", review)
            # Run the real generator twice but keep offline unit tests independent of Chromium.

            def offline(args, **kwargs):
                if args[1] != "tools/smoke.py":
                    return run(args, **kwargs)
            with patch.object(edition.subprocess, "run", side_effect=offline) as calls:
                edition.check(out)
                self.assertEqual(calls.call_args.args[0][1], "tools/smoke.py")
            self.assertTrue((out / "build/PASSED").exists())
            self.assertIn("Срок более 6 месяцев", (out / "build/site/articles/1.html").read_text(encoding="utf-8"))
            self.assertNotIn("<table", (out / "build/site/articles/2.html").read_text(encoding="utf-8"))
            self.assertEqual(edition.load(out / "build/content/2.json")["edition"], "02.01.2024")
            self.assertEqual((root / "sources/565.txt").read_text(encoding="utf-8"), source)
