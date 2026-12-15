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
    for i, path in enumerate(files):
        data = json.loads(path.read_text(encoding="utf-8"))
        assert page.locator("html").evaluate("el => el.scrollWidth <= el.clientWidth")
        page.locator(f'nav a[href="articles/{path.stem}.html"]').click()
        assert page.locator("html").evaluate("el => el.scrollWidth <= el.clientWidth")
        assert page.locator("h1").inner_text() == f"Статья {path.stem}"
        assert page.locator("article > p").nth(1).inner_text() == data["title"]
        assert data["edition"] in page.locator(".source").inner_text()
        assert page.locator("thead th").all_text_contents() == [
            "Пункт", "Графа I", "Графа II", "Графа III"
        ]
        points = page.locator("p[id^=point]").all_text_contents()
        assert points == [row[0] for row in data["rows"]]
        rows = page.locator("tbody tr").all()
        assert len(rows) == len(points)
        for row, (point, *cells) in zip(rows, data["rows"]):
            assert row.locator("th,td").all_text_contents() == [point.split()[0], *cells]
        assert page.locator("article section p").all_text_contents() == data["paragraphs"]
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
            page.set_default_timeout(5000)
            for width in (320, 375, 768, 1280):
                page.set_viewport_size({"width": width, "height": 950})
                check_pages(page, f"http://127.0.0.1:{server.server_port}/", files)
                print(f"{width} px. Проверено статей: {len(files)}")
        finally:
            browser.close()
            server.shutdown()


if __name__ == "__main__":
    main()
