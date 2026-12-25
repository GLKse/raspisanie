"""Check the rendered articles in the cloud workspace's headless Chromium."""

import json
import os
import re
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from shutil import which
from threading import Thread
from urllib.parse import quote

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def expected_text(paragraphs):
    # Only standalone history notices may disappear from the official text.
    history = re.compile(r"(?:\(.*Постановлен.*\)|Абзац.*утратил.*силу\. - Постановление .*)", re.I)
    return [p for p in paragraphs if not history.fullmatch(p)]


def check_pages(page, base, files):
    page.goto(base)
    source = page.locator(".source").inner_text()
    edition = (ROOT / "sources/565.txt").read_text(encoding="utf-8").splitlines()[0].removeprefix("Редакция ")
    edition_text = f"Редакция от {edition}."
    assert edition_text in source
    assert page.locator(".intro h1 + .edition").text_content().replace("\xa0", " ") == (
        f"Постановление Правительства РФ от 04.07.2013 № 565. {edition_text}")
    assert "утративших силу абзацах" in source
    assert "№ 565" in source and "sources/565.txt" in source
    assert page.locator('a[href="#source"]').count() == 1
    published = [(path.stem, json.loads(path.read_text(encoding="utf-8"))) for path in files]
    expected_sections = list(dict.fromkeys(data["section"] for _, data in published))
    assert page.locator(".contents-title").all_text_contents() == expected_sections
    assert page.locator(".contents-title").first.evaluate(
        "el => getComputedStyle(el).fontWeight") == "600"
    assert page.locator("body").evaluate(
        "el => Math.abs(el.getBoundingClientRect().width - Math.min(1088, innerWidth - 40)) < 1")
    for section in expected_sections:
        nums = [int(n) for n, d in published if d["section"] == section]
        group = page.locator(f'.contents-section#section-{section.split(".", 1)[0]}')
        expected = []
        for n in nums:
            if expected and expected[-1][-1] + 1 == n:
                expected[-1].append(n)
            else:
                expected.append([n])
        range_text = f"Статья {nums[0]}" if len(nums) == 1 else "Статьи " + ", ".join(
            str(r[0]) if len(r) == 1 else f"{r[0]}–{r[-1]}" for r in expected)
        assert group.locator(".contents-range").text_content() == range_text
        assert group.locator(".contents-range").is_visible()
        assert group.locator(".contents-title").evaluate(
            "el => parseFloat(getComputedStyle(el).fontSize) >= 16")
        assert group.locator("summary").evaluate("el => el.getBoundingClientRect().height >= 44")
    assert page.locator("html").evaluate("el => el.scrollWidth <= el.clientWidth")
    assert page.locator(".contents summary").first.evaluate(
        "el => el.getBoundingClientRect().height <= (innerWidth >= 768 ? 48 : 76)")
    assert page.locator(".contents-section[open]").count() == 0
    assert not page.locator(".contents-section a").first.is_visible()
    assert page.locator('a[href="articles/1.html"] span').text_content() == "Кишечные инфекции"
    page.locator('a[href="guide.html"]').click()
    assert page.url == base + "guide.html"
    assert page.locator("h1").inner_text() == "Как пользоваться Расписанием болезней"
    assert page.locator("script").count() == 0
    assert page.locator("html").evaluate("el => el.scrollWidth <= el.clientWidth")
    guide = page.locator(".guide")
    assert guide.locator("h2").count() == 7
    graph_text = guide.locator("h2").first.evaluate("""heading => {
        let parts = [];
        for (let el = heading.nextElementSibling; el && el.tagName !== 'H2'; el = el.nextElementSibling) {
            parts.push(el.textContent);
        }
        return parts.join(' ');
    }""")
    assert "в том числе" not in graph_text
    assert all(text in graph_text for text in (
        "I графа:", "II графа:", "III графа:",
        "допризывники", "призывники", "непризывной категории годности",
        "при призыве на сборы", "срочную службу", "действующие военнослужащие",
        "перед выпуском из ВУЦ", "перед выпуском из военно-учебных заведений",
        "действующие контрактники", "бывшие контрактники",
        "мобилизационном людском резерве", "офицеры запаса",
        "в период мобилизации", "подготовки офицеров запаса"))
    for label, count in (("I графа:", 4), ("II графа:", 4), ("III графа:", 6)):
        group = guide.locator("p").filter(has=page.locator("strong", has_text=re.compile("^"+label+"$")))
        assert group.count() == 1
        assert group.locator("xpath=following-sibling::*[1]").locator("li").count() == count
    assert guide.locator("tbody th").all_text_contents() == list("АБВГД")
    assert guide.locator('a[href^="https://"]').count() == 6
    assert guide.locator(".disclaimer").text_content() == (
        "Материал носит информационный характер и не заменяет индивидуальную юридическую или медицинскую консультацию.")
    link = guide.locator('.disclaimer + a[href="index.html#contents"]:last-child')
    assert link.inner_text() == "Перейти к Расписанию болезней"
    link.click()
    assert page.url == base + "index.html#contents"
    page.go_back()
    page.locator('.document-header a[href="index.html#contents"]').click()
    assert page.url == base + "index.html#contents"
    assert page.locator(".contents-section[open]").count() == 0
    for i, (number, data) in enumerate(published):
        path = files[i]
        assert page.locator("html").evaluate("el => el.scrollWidth <= el.clientWidth")
        group = page.locator(f'.contents-section#section-{data["section"].split(".", 1)[0]}')
        group.locator("summary").click()
        assert group.get_attribute("open") is not None
        group.locator("summary").click()
        assert group.get_attribute("open") is None
        group.locator("summary").click()
        group.locator(f'a[href="articles/{path.stem}.html"]').click()
        assert page.locator("html").evaluate("el => el.scrollWidth <= el.clientWidth")
        title = data["title"].removesuffix(":")
        assert page.locator("h1").inner_text() == f"Статья {path.stem}. {title}"
        assert page.locator(".article-title").text_content() == title
        assert data["edition"] in source
        assert page.locator(".source, script").count() == 0
        assert page.locator(".section-name").inner_text() == data["section"]
        section_notes = expected_text(data.get("section_notes", []))
        paragraphs = expected_text(data["paragraphs"])
        intro = page.locator(".section-notes")
        assert intro.locator("p").all_text_contents() == section_notes
        if section_notes:
            intro.locator("summary").click()
            assert intro.locator("p").first.is_visible()
        if path.stem == "13":
            formula = page.locator(".formula")
            assert formula.locator(".fraction span").all_text_contents() == [
                "масса тела (кг)", "квадрат величины роста (м)"]
            assert formula.locator("span").first.text_content() == "ИМТ ="
            assert page.locator("p:has-text('определяется по формуле:') + .formula").count() == 1
        labels = [row[0] if len(row) > 1 else row[0].split()[0]
                  for row in data["rows"] if row[0] is not None]
        assert page.locator("thead th").all_text_contents() == [
            "Наименование болезней" if labels else "Статья", "Графа I", "Графа II", "Графа III"
        ]
        points = page.locator("th[id^=point]").all_text_contents()
        assert points == labels
        rows = page.locator("tbody tr").all()
        assert len(rows) == len(data["rows"])
        for row, (_, *cells) in zip(rows, data["rows"]):
            if not labels:
                assert row.locator("th").text_content() == path.stem
            if cells:
                assert row.locator(".category-value").all_text_contents() == cells
                assert row.locator(".mobile-graph").all_text_contents() == ["Графа I", "Графа II", "Графа III"]
                categories = row.locator(".category")
                for category in categories.all():
                    assert category.evaluate("el => el.scrollWidth <= el.clientWidth + 1")
                if page.viewport_size["width"] <= 800:
                    condition = row.locator("th").bounding_box()
                    boxes = [cell.bounding_box() for cell in categories.all()]
                    assert all(box["y"] >= condition["y"] + condition["height"] - 1 for box in boxes)
                    assert max(box["y"] for box in boxes) - min(box["y"] for box in boxes) <= 1
                    assert row.locator(".mobile-graph").first.is_visible()
                    assert row.locator(".mobile-graph").first.evaluate(
                        "el => parseFloat(getComputedStyle(el).fontSize)") >= 14
                    assert row.locator(".category-value").first.evaluate(
                        "el => parseFloat(getComputedStyle(el).fontSize)") >= 16
                else:
                    assert not row.locator(".mobile-graph").first.is_visible()
            else:
                assert row.locator("td").all_text_contents() == ["Утратил силу"]
                assert row.locator("td").get_attribute("colspan") == "3"
        assert page.locator(".notes h3, .notes p").all_text_contents() == paragraphs
        assert page.locator(".notes li").evaluate_all(
            "items => items.every(item => getComputedStyle(item).listStyleType === 'none')")
        leads = [p for p in paragraphs if p.startswith(('К пункту "', 'По пункту "', 'Пункт "'))]
        assert page.locator(".notes h3, .notes .point-start").evaluate_all("""els => els
            .filter(el => !el.textContent.startsWith('Статья предусматривает'))
            .map(el => {
                const style = getComputedStyle(el.querySelector('strong') || el);
                return Number(style.fontWeight) >= 700 && style.borderBottomStyle === 'none'
                    ? el.textContent : null;
            })""") == leads
        if path.stem == "2":
            assert page.locator(".notes h3").count() == 3
            assert page.locator(".notes ul").first.locator("li").count() == 5
        assert page.locator("table + small, article section small").count() == 0
        notes = int(bool(paragraphs))
        assert page.locator('#notes').count() == notes
        assert page.locator('a[href="#notes"]').count() == notes
        if notes:
            page.locator('a[href="#notes"]').click()
            assert page.url.endswith("#notes")
            page.locator(".back-to-top").click()
            assert page.url.endswith("#top")
        assert page.locator('a[rel="prev"], a[rel="next"]').count() == 0
        assert page.get_by_role("table").count() == 1
        assert page.get_by_role("rowheader").count() == len(data["rows"])
        assert page.get_by_role("columnheader").count() == 4
        mobile = page.locator(".mobile-nav")
        desktop = page.locator(".desktop-nav")
        if page.viewport_size["width"] <= 1088:
            assert mobile.is_visible() and not desktop.is_visible()
            assert mobile.get_attribute("open") is None
            mobile.locator(":scope > summary").click()
            nav = mobile.locator(".document-nav")
        else:
            assert desktop.is_visible() and not mobile.is_visible()
            assert desktop.evaluate("el => getComputedStyle(el).position") == "sticky"
            nav = desktop.locator(".document-nav")
        assert nav.is_visible()
        assert nav.locator("summary").all_text_contents() == expected_sections
        current = nav.locator('a[aria-current="page"]')
        assert current.count() == 1 and current.is_visible()
        assert current.get_attribute("href") == f"{path.stem}.html"
        assert current.locator("span").last.text_content() == (
            "Кишечные инфекции" if number == "1" else data["title"].rstrip(":"))
        assert nav.locator('a[href="1.html"] span').last.text_content() == "Кишечные инфекции"
        assert page.locator('.document-header a[href="../guide.html"]').count() == 1
        current_section = nav.locator("details[open]")
        assert current_section.count() == 1
        assert current_section.locator("summary").text_content() == data["section"]
        expected_links = [f"{number}.html" for number, d in published if d["section"] == data["section"]]
        assert current_section.locator("a").evaluate_all("els => els.map(a => a.getAttribute('href'))") == expected_links
        # Expand another group and use one of its real links, even without JS.
        other_index = next((j for j, section in enumerate(expected_sections) if section != data["section"]), None)
        if other_index is not None:
            other = nav.locator("details").nth(other_index)
            other.locator("summary").click()
            assert other.locator("a").first.is_visible()
            if i == 0:
                other_href = other.locator("a").first.get_attribute("href")
                other.locator("a").first.click()
                assert page.url == base + "articles/" + other_href
                page.goto(base + f"articles/{path.stem}.html")
        section_href = page.locator(".section-name a").get_attribute("href")
        assert section_href == f'../index.html#section-{data["section"].split(".", 1)[0]}'
        page.locator(".section-name a").click()
        assert page.url == base + section_href.removeprefix("../")
        assert page.locator(".contents-section#" + section_href.split("#")[1]).count() == 1
        # Return the page to the full contents for the next iteration.
        page.goto(base + "index.html#contents")
        assert page.locator(".contents-section[open]").count() == 0



def check_sidebar_scroll(page, base):
    """The last group must be reachable without moving the article itself."""
    for width, height in ((1280, 600), (1280, 768), (1280, 950), (1920, 1080), (2560, 1440)):
        page.set_viewport_size({"width": width, "height": height})
        page.goto(base + "articles/1.html")
        nav = page.locator(".desktop-nav")
        assert nav.is_visible()
        assert nav.evaluate("el => el.getBoundingClientRect().bottom <= innerHeight"), (width, height)
        first = nav.locator("details").first
        last = nav.locator("details").last
        assert nav.locator("details").count() == 17
        # Open a second section to guarantee overflow even on tall displays.
        if first.get_attribute("open") is None:
            first.locator("summary").click()
        nav.locator("details").nth(1).locator("summary").click()
        initial_y = page.evaluate("window.scrollY")
        box = nav.bounding_box()
        page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        page.mouse.wheel(0, 6000)
        page.wait_for_timeout(250)
        assert nav.evaluate("el => el.scrollTop + el.clientHeight >= el.scrollHeight - 2"), (width, height)
        assert page.evaluate("window.scrollY") == initial_y, (width, height)
        page.mouse.wheel(0, 3000)
        page.wait_for_timeout(200)
        assert page.evaluate("window.scrollY") == initial_y, (width, height, "scroll chained")
        assert last.locator("summary").evaluate("""el => {
            const r = el.getBoundingClientRect();
            const n = el.closest('.desktop-nav').getBoundingClientRect();
            return r.top >= n.top && r.bottom <= Math.min(n.bottom, innerHeight) + 1;
        }"""), (width, height)
        last.locator("summary").click()
        page.mouse.wheel(0, 6000)
        page.wait_for_timeout(250)
        assert last.locator("a").last.evaluate("""el => {
            const r = el.getBoundingClientRect();
            const n = el.closest('.desktop-nav').getBoundingClientRect();
            return r.top >= n.top && r.bottom <= Math.min(n.bottom, innerHeight) + 1;
        }"""), (width, height)
        assert page.evaluate("window.scrollY") == initial_y
        assert last.locator("a").last.get_attribute("href") == "88.html"
        # Scrolling over the document itself must continue to work.
        article = page.locator(".article-content").bounding_box()
        page.mouse.move(article["x"] + 20, min(article["y"] + 20, height - 10))
        page.mouse.wheel(0, 500)
        page.wait_for_timeout(250)
        assert page.evaluate("window.scrollY") > initial_y
        print(f"Боковое меню: {width} × {height}, все разделы доступны, прокрутка независима.")

def main():
    files = sorted((ROOT / "content").glob("*.json"), key=lambda path: int(path.stem))
    assert files, "Нет статей для проверки"
    favicon = "data:image/svg+xml," + quote((ROOT / "templates/favicon.svg").read_text(encoding="utf-8").strip())
    mark = "data:image/svg+xml," + quote((ROOT / "templates/tree.svg").read_text(encoding="utf-8").strip())
    assert favicon != mark
    for path in (ROOT / "site").rglob("*.html"):
        html = path.read_text(encoding="utf-8")
        assert html.count(f'<link rel="icon" type="image/svg+xml" href="{favicon}">') == 1, path
        assert html.count(f'<img src="{mark}" width="20" height="20" alt="">') == 2, path
    handler = partial(SimpleHTTPRequestHandler, directory=str(ROOT / "site"))
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server, sync_playwright() as pw:
        Thread(target=server.serve_forever, daemon=True).start()
        browser = pw.chromium.launch(executable_path=None if os.getenv("CI") else which("chromium"))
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
            check_sidebar_scroll(page, base)
            for width in (320, 375, 768, 1280):
                page.set_viewport_size({"width": width, "height": 950})
                check_pages(page, base, files)
                screenshots = os.getenv("SMOKE_SCREENSHOTS")
                if screenshots and width in (375, 1280):
                    folder = Path(screenshots)
                    folder.mkdir(parents=True, exist_ok=True)
                    page.goto(base)
                    page.screenshot(path=folder / f"contents-{width}.png")
                    page.goto(base + "articles/2.html")
                    page.screenshot(path=folder / f"article-2-{width}.png")
                assert not external, external
                print(f"{width} px. Проверено статей: {len(files)}")
        finally:
            browser.close()
            server.shutdown()


if __name__ == "__main__":
    main()
