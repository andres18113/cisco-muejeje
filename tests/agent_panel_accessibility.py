"""Run directly with Playwright and local Chromium. Uses only synthetic data."""

from pathlib import Path

HTML = Path(__file__).resolve().parents[1] / "EXTENSION" / "panel" / "index.html"


def check_panel(page):
    """Exercise the same HTML as the optional panel, with no live bridge."""
    from playwright.sync_api import expect

    page.clock.install()
    page.evaluate(
        """() => {
            window.snapshot = {state:"ready", count:42, build:"0123456789",
                version:"9.0.1.0858",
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
    one_line = """el => {
        const range = document.createRange();
        range.selectNodeContents(el);
        return range.getClientRects().length === 1;
    }"""
    # An 880 x 590 physical viewport at 125% and 150% effective scale.
    for width, height in ((704, 472), (586, 393)):
        page.set_viewport_size({"width": width, "height": height})
        build = page.locator("#build")
        assert build.is_visible() and build.inner_text() == "0123456789"
        assert build.evaluate("el => el.getBoundingClientRect().bottom <= innerHeight")
        assert page.locator("#history").evaluate(
            "el => el.scrollWidth <= el.clientWidth"
        )
        assert page.locator("tbody td:last-child").first.evaluate(one_line)
    page.set_viewport_size({"width": 375, "height": 380})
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
        ("blocked", "Blocked"),
        ("unavailable", "Unavailable"),
        ("stopped", "Stopped"),
    ):
        page.evaluate("state => {window.snapshot = {state}}", state)
        page.clock.fast_forward(1500)
        assert status.inner_text() == text
        assert not page.get_by_role("table").count()
        assert page.locator("#count").inner_text() == ""
        assert "Waiting" not in page.locator("#empty").inner_text()


def check_refresh(page, *, close: bool):
    """Control the read promise and visibility without a native bridge."""
    requests = []
    page.on("request", lambda _: requests.append(True))
    page.clock.install(time="2026-01-01T00:00:00Z")
    page.clock.pause_at("2026-01-01T00:00:01Z")
    page.evaluate(
        """() => {
            window.calls = [];
            window.hide = value => {
                Object.defineProperty(document, "hidden", {configurable:true, value});
                document.dispatchEvent(new Event("visibilitychange"));
            };
            hide(true);
            window.ready = JSON.stringify({state:"ready", count:1, devices:3,
                build:"0123456789",version:"9.0.1.0858",links:2,ports:4,
                events:[{seq:1,name:"hello",outcome:"COMPLETED",ms:10}]});
            window.$se = name => {
                calls.push(name);
                if (calls.length === 1) return ready;
                return new Promise(resolve => { window.answer = resolve; });
            };
        }"""
    )
    page.set_content(HTML.read_text(encoding="utf-8"))
    status = page.get_by_role("status")
    page.clock.run_for(6000)
    assert page.evaluate("calls.length") == 0
    page.evaluate("hide(false); hide(false)")
    assert status.inner_text() == "Ready"
    page.get_by_role("region", name="Operation history").focus()
    # Suspend between reads. A new request must not leave the old Ready
    # state, build, counts or rows visible until its promise settles.
    if close:
        page.evaluate(
            "window.dispatchEvent(new PageTransitionEvent('pagehide',{persisted:true}))"
        )
    else:
        page.evaluate("hide(true)")
    page.clock.run_for(6000)
    assert page.evaluate("calls.length") == 1
    if close:
        page.evaluate(
            "window.dispatchEvent(new PageTransitionEvent('pageshow',{persisted:true}))"
        )
    else:
        page.evaluate("hide(false); hide(false)")
    assert status.inner_text() == "Connecting"
    assert not page.locator("tbody tr").count()
    assert page.locator("#devices").inner_text() == "—"
    assert page.locator("#count").inner_text() == ""
    assert page.locator("#build").inner_text() == "Waiting for build"
    assert page.get_by_role("button", name="Overview").evaluate(
        "el => document.activeElement === el"
    )
    for key in ("Tab", "Shift+Tab"):
        page.keyboard.press(key)
        page.keyboard.press("Enter")
        assert status.inner_text() == "Connecting"
        assert not page.get_by_role("table").count()
    page.clock.run_for(1500)
    assert page.evaluate("calls.length") == 2

    # A return to the foreground invalidates the old sample. Wait for the
    # original promise before allowing a replacement, even after a long gap.
    page.evaluate("hide(true)")
    page.clock.run_for(6000)
    page.evaluate("hide(false)")
    assert status.inner_text() == "Unavailable"
    assert page.evaluate("calls.length") == 2
    assert page.get_by_role("button", name="Overview").evaluate(
        "el => document.activeElement === el"
    )
    page.evaluate("answer(ready)")
    assert status.inner_text() == "Unavailable"
    assert page.evaluate("calls.length") == 3
    page.evaluate("answer(ready)")
    assert status.inner_text() == "Ready"

    # A hung read clears stale results but does not repoll or infer a stop.
    page.clock.run_for(1500 + 4499)
    assert status.inner_text() == "Ready"
    page.clock.run_for(1)
    assert status.inner_text() == "Unavailable"
    assert not page.locator("tbody tr").count()
    page.clock.run_for(30000)
    assert status.inner_text() == "Unavailable"
    assert page.evaluate("calls.length") == 4
    if close:
        page.evaluate("window.dispatchEvent(new PageTransitionEvent('pagehide'))")
        assert status.inner_text() == "Stopped"
        page.evaluate("answer(ready)")
    else:
        page.evaluate("answer(JSON.stringify({state:'stopped'}))")
    page.evaluate("hide(true); hide(false)")
    page.clock.run_for(30000)
    assert status.inner_text() == "Stopped"
    assert page.evaluate("calls") == ["cmPanelStatus"] * 4
    assert not requests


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
            for close in (False, True):
                page = browser.new_page(offline=True, color_scheme=scheme)
                page.set_default_timeout(2000)
                check_refresh(page, close=close)
                page.close()
        browser.close()
