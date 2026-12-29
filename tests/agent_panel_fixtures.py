"""Capture synthetic Overview text and ordered accessibility names offline."""

import argparse
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts.build_agent import INTERFACE, assemble
from tests.agent_panel_visible import compare_visible

FIXTURE = Path(__file__).with_name("fixtures") / "agent_panel_visible.json"
# Keep the page evidence independent of unrelated Script Engine changes.
BUILD = "0123456789abcdef" * 4
_EXPECTED = {
    "idle": "READY_IDLE",
    "hello": "STALE",
    "two": "READY_TWO",
    "mobile": "INCONCLUSIVE",
    "unavailable": "UNAVAILABLE",
}


def panel_html(folder: Path, resource: bool) -> str:
    """Extract the actual page from a freshly assembled kit without executing JS."""
    manifest = assemble(folder, panel=not resource, panel_resource=resource)
    script = (folder / "main.js").read_bytes()
    if resource:
        page = (folder / INTERFACE).read_bytes()
        digest = hashlib.sha256(page).hexdigest()
        if manifest["interface"]["sha256"] != digest or digest.encode() not in script:
            raise ValueError("Resource and script disagree")
        return page.decode()
    prefix = b"var CM_PANEL_HTML = "
    declarations = [line for line in script.splitlines() if line.startswith(prefix)]
    if len(declarations) != 1:
        raise ValueError("Expected a single inline page")
    return json.loads(declarations[0].removeprefix(prefix).removesuffix(b";"))


def _names(client) -> list[str]:
    # Traverse document order, retaining parent/child repetitions. Inline
    # text boxes fragment according to font layout and repeat StaticText.
    nodes = client.send("Accessibility.getFullAXTree")["nodes"]
    by_id = {n["nodeId"]: n for n in nodes}

    def walk(node):
        name = node.get("name", {}).get("value", "").strip()
        if name and node["role"]["value"] != "InlineTextBox":
            yield name
        for key in node.get("childIds", []):
            yield from walk(by_id[key])

    return list(walk(nodes[0]))


def _capture(page, html: str) -> dict:
    common = dict(state="ready", version="9.0.1.0858", build=BUILD[:10])
    hello = dict(seq=1, name="hello", outcome="COMPLETED", ms=0)
    observe = dict(seq=2, name="topology.observe", outcome="COMPLETED", ms=14)
    two = dict(common, count=2, events=[observe, hello], devices=0, links=0, ports=0)
    snapshots = {
        "idle": dict(common, count=0, events=[]),
        "hello": dict(common, count=1, events=[hello]),
        "two": two,
        "mobile": two,
        "unavailable": {"state": "unavailable"},
    }
    client = page.context.new_cdp_session(page)
    page.clock.install()
    page.evaluate(
        """data => {
            window.snapshot = data;
            window.unexpected = false;
            window.$se = name => {
                if (name !== "cmPanelStatus") { window.unexpected = true; throw Error(); }
                return JSON.stringify(window.snapshot);
            };
        }""",
        snapshots["idle"],
    )
    page.set_content(html)
    cases = {}
    for key, data in snapshots.items():
        width = 320 if key == "mobile" else 880
        page.set_viewport_size({"width": width, "height": 590})
        page.evaluate("data => {window.snapshot = data}", data)
        page.clock.fast_forward(1500)
        cases[key] = {"dom": page.locator("body").inner_text(), "ax": _names(client)}
        for visible in cases[key].values():
            actual = compare_visible(
                visible,
                build=BUILD,
                after_two=key != "idle",
                checkpoint_ms=100,
                captured_ms=110,
                now_ms=120,
                max_age_ms=50,
            )
            if actual != _EXPECTED[key]:
                raise ValueError(f"Unexpected synthetic panel state for {key}")
    # The compact layout hides the build. Never persist arbitrary text merely
    # because the comparison correctly deemed an incomplete view inconclusive.
    full, small = cases["two"], cases["mobile"]
    after_build = full["ax"].index(BUILD[:10]) + 1
    nav = ["Muejeje", "Views", "Overview", "Activity", "Hardware"]
    if (
        small["dom"] != full["dom"].split(BUILD[:10] + "\n", 1)[1]
        or small["ax"] != nav + full["ax"][after_build:]
    ):
        raise ValueError("Unexpected compact panel text")
    if page.evaluate("window.unexpected"):
        raise ValueError("Unexpected bridge call")
    return cases


def generate() -> dict:
    """Require both packaging modes and color schemes to render identical text."""
    from playwright.sync_api import sync_playwright

    reference = None
    with TemporaryDirectory() as root, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        for mode in ("inline", "resource"):
            html = panel_html(Path(root) / mode, resource=mode == "resource")
            for scheme in ("light", "dark"):
                page = browser.new_page(
                    offline=True, color_scheme=scheme, service_workers="block"
                )
                requests = []
                page.on("request", lambda _, seen=requests: seen.append(True))
                try:
                    result = {
                        "scope": "SYNTHETIC_CHROMIUM",
                        "html_sha256": hashlib.sha256(html.encode()).hexdigest(),
                        "cases": _capture(page, html),
                    }
                finally:
                    page.close()
                if requests or (reference is not None and result != reference):
                    raise ValueError(f"Inconsistent offline view for {mode} {scheme}")
                reference = result
        browser.close()
    return reference


def main() -> None:
    """Check the committed fixture or explicitly replace it with a fresh capture."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    text = json.dumps(generate(), indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    if args.write:
        FIXTURE.write_bytes(text.encode())
    elif FIXTURE.read_text(encoding="utf-8") != text:
        raise SystemExit("The synthetic panel fixture differs")
    print("Inline and resource panels agree in light and dark Chromium")


if __name__ == "__main__":
    main()
