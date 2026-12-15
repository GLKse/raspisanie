"""Check the rendered articles in the cloud workspace's headless Chromium."""

import json
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from shutil import which
from threading import Thread

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def check_pages(page, base, files):
    page.goto(base)
    source = page.locator(".source").inner_text()
    assert "№ 565" in source and "sources/565.txt" in source
    assert page.locator('a[href="#source"]').count() == 1
    for i, path in enumerate(files):
        data = json.loads(path.read_text(encoding="utf-8"))
        assert page.locator("html").evaluate("el => el.scrollWidth <= el.clientWidth")
        page.locator(f'nav a[href="articles/{path.stem}.html"]').click()
        assert page.locator("html").evaluate("el => el.scrollWidth <= el.clientWidth")
        assert page.locator("h1").inner_text() == f"Статья {path.stem}"
        assert page.locator("article > p").nth(1).inner_text() == data["title"]
        assert data["edition"] in source
        assert page.locator(".source, script").count() == 0
        assert page.locator(".section-name").inner_text() == data["section"]
        intro = page.locator(".section-notes")
        assert intro.locator("p").all_text_contents() == data.get("section_notes", [])
        if data.get("section_notes"):
            intro.locator("summary").click()
            assert intro.locator("p").first.is_visible()
        if path.stem == "13":
            formula = page.locator(".formula")
            assert formula.locator(".fraction span").all_text_contents() == [
                "масса тела (кг)", "квадрат величины роста (м)"]
            assert formula.locator("span").first.text_content() == "ИМТ ="
            assert page.locator("p:has-text('определяется по формуле:') + .formula").count() == 1
        labels = [row[0] for row in data["rows"] if row[0] is not None]
        assert page.locator("thead th").all_text_contents() == [
            "Пункт" if labels else "Статья", "Графа I", "Графа II", "Графа III"
        ]
        points = page.locator("p[id^=point]").all_text_contents()
        assert points == labels
        rows = page.locator("tbody tr").all()
        assert len(rows) == len(data["rows"])
        for row, (point, *cells) in zip(rows, data["rows"]):
            assert row.locator("th").text_content() == (point.split()[0] if point else path.stem)
            if cells:
                assert row.locator("td").all_text_contents() == cells
            else:
                assert row.locator("td").all_text_contents() == ["Утратил силу"]
                assert row.locator("td").get_attribute("colspan") == "3"
        assert page.locator(".notes h3, .notes p").all_text_contents() == data["paragraphs"]
        if path.stem == "2":
            assert page.locator(".notes h3").count() == 3
            assert page.locator(".notes ul").first.locator("li").count() == 5
        assert page.locator("table + small").all_text_contents() == (
            [data["table_note"]] if "table_note" in data else [])
        note = data["paragraph_note"]
        assert page.locator("article section small").all_text_contents() == (
            [f"Все абзацы пояснений {note}"] if note else [])
        notes = int(bool(data["paragraphs"]))
        assert page.locator('#notes').count() == notes
        assert page.locator('a[href="#notes"]').count() == notes
        if notes:
            page.locator('a[href="#notes"]').click()
            assert page.url.endswith("#notes")
            page.locator(".back-to-top").click()
            assert page.url.endswith("#top")
        for j, rel in [(i - 1, "prev"), (i + 1, "next")]:
            link = page.locator(f'nav a[rel="{rel}"]')
            if 0 <= j < len(files):
                assert link.get_attribute("href") == f"{files[j].stem}.html"
            else:
                assert link.count() == 0
        page.get_by_role("link", name="К оглавлению").click()
        assert page.url == base + "index.html#contents"


def main():
    files = sorted((ROOT / "content").glob("*.json"), key=lambda path: int(path.stem))
    assert files, "Нет статей для проверки"
    handler = partial(SimpleHTTPRequestHandler, directory=str(ROOT / "site"))
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server, sync_playwright() as pw:
        Thread(target=server.serve_forever, daemon=True).start()
        browser = pw.chromium.launch(executable_path=which("chromium"))
        try:
            page = browser.new_page(java_script_enabled=False)
            base = f"http://127.0.0.1:{server.server_port}/"
            external = []

            def local_only(route):
                if route.request.url.startswith(base):
                    route.continue_()
                else:
                    external.append(route.request.url)
                    route.abort()

            page.route("**/*", local_only)
            page.set_default_timeout(5000)
            for width in (320, 375, 768, 1280):
                page.set_viewport_size({"width": width, "height": 950})
                check_pages(page, base, files)
                assert not external, external
                print(f"{width} px. Проверено статей: {len(files)}")
        finally:
            browser.close()
            server.shutdown()


if __name__ == "__main__":
    main()
