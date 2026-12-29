"""Run directly with Playwright and local Chromium. Uses only synthetic data."""

from pathlib import Path

HTML = Path(__file__).resolve().parents[1] / "EXTENSION" / "panel" / "index.html"


def check_panel(page):
    """Exercise the same HTML as the optional panel, with no live bridge."""
    from playwright.sync_api import expect

    page.clock.install()
    page.evaluate(
        """() => {
            window.snapshot = {state:"ready", count:42,
                events:Array.from({length:12}, (_,i)=>({
                    seq:9999-i, ms:120500,
                    name:i%2 ? "module.observe" : "topology.observe",
                    outcome:i%2 ? "COMPLETED" : "REFUSED"
                }))};
            window.$se = name => {
                if (name !== "cmPanelStatus") throw Error("Unexpected call");
                return JSON.stringify(window.snapshot);
            };
        }"""
    )
    page.set_content(HTML.read_text(encoding="utf-8"))
    status = page.get_by_role("status")
    assert status.inner_text() == "Ready"
    assert page.get_by_role("table", name="Recent operations").is_visible()
    assert page.locator("tbody tr").count() == 8
    for _ in range(2):
        page.keyboard.press("Tab")
    page.keyboard.press("Space")
    assert page.get_by_role("button", name="Activity", pressed=True).is_visible()
    assert page.locator("tbody tr").count() == 12

    # A long duration and its unit should keep one baseline in narrow views.
    page.set_viewport_size({"width": 375, "height": 380})
    one_line = """el => {
        const range = document.createRange();
        range.selectNodeContents(el);
        return range.getClientRects().length === 1;
    }"""
    assert page.locator("tbody td:last-child").first.evaluate(one_line)

    page.set_viewport_size({"width": 320, "height": 240})
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert page.get_by_role("columnheader", name="Seq").is_visible()
    page.evaluate("scrollTo(0,document.body.scrollHeight)")
    page.keyboard.press("Tab")
    page.keyboard.press("Enter")
    assert page.get_by_role("button", name="Hardware", pressed=True).is_visible()
    assert page.evaluate(
        'document.querySelector("h1").getBoundingClientRect().top >= 0'
    )
    assert page.locator("#count").inner_text() == "6 of last 12"
    assert page.locator("#count").evaluate(one_line)
    assert page.locator("tbody tr").count() == 6
    page.keyboard.press("Tab")
    history = page.get_by_role("region", name="Operation history")
    assert history.evaluate("el => el === document.activeElement")
    page.keyboard.press("ArrowRight")
    expect(history).not_to_have_js_property("scrollLeft", 0)
    page.evaluate("window.firstRow = document.querySelector('tbody tr')")
    page.clock.fast_forward(3000)
    assert page.evaluate("window.firstRow === document.querySelector('tbody tr')")
    assert history.evaluate("el => el === document.activeElement && el.scrollLeft > 0")

    page.get_by_role("button", name="Overview").focus()
    page.keyboard.press("Enter")
    page.evaluate("window.snapshot = {state:'ready', count:0, events:[]}")
    page.clock.fast_forward(1500)
    assert status.inner_text() == "Ready"
    assert page.locator("#empty").inner_text() == "Waiting for the first request"
    assert page.locator("#devices").inner_text() == "—"

    # The bridge is read-only. Literal strings stay text, and a missing
    # snapshot must clear previous rows without making another kind of call.
    page.evaluate(
        """() => { window.snapshot = {state:"ready", pending:true, count:1,
            events:[{seq:1, name:"<em>demo</em>", outcome:"COMPLETED", ms:4}]}; }"""
    )
    page.clock.fast_forward(1500)
    assert status.inner_text() == "Working"
    assert page.locator("tbody td").nth(1).inner_text() == "<em>demo</em>"
    assert not page.locator("tbody em").count()
    page.evaluate("window.snapshot = null")
    page.clock.fast_forward(1500)
    assert status.inner_text() == "Unavailable"
    assert not page.locator("tbody tr").count()

    for state, text in (
        ("uncertain", "Check pending work"),
        ("stopped", "Stopped"),
        ("blocked", "Blocked"),
        ("unavailable", "Unavailable"),
    ):
        page.evaluate("state => {window.snapshot = {state}}", state)
        page.clock.fast_forward(1500)
        assert status.inner_text() == text
        assert not page.get_by_role("table").count()
        assert page.locator("#count").inner_text() == ""
        assert "Waiting" not in page.locator("#empty").inner_text()


if __name__ == "__main__":
    from playwright.sync_api import sync_playwright

    with sync_playwright() as browser_api:
        browser = browser_api.chromium.launch()
        for scheme in ("light", "dark"):
            page = browser.new_page(
                viewport={"width": 880, "height": 590},
                offline=True,
                color_scheme=scheme,
            )
            page.set_default_timeout(2000)
            check_panel(page)
            page.close()
        browser.close()
