"""Verify optional single-script panel inputs and local view isolation."""

import hashlib
import json
import shutil
import subprocess
from zipfile import ZipFile

import pytest

from scripts.build_agent import PANEL, assemble, verify_loaded
from scripts.package_agent import package


def test_panel_bound_to_single_script(tmp_path):
    """Embed normalized HTML in the source pin and package only declared inputs."""
    staged = tmp_path / "panel"
    default = assemble(tmp_path / "engine")
    result = assemble(staged, panel=True)
    assert default["build"] != result["build"]
    source = (staged / "main.js").read_bytes()
    assert hashlib.sha256(source).hexdigest() == result["source_sha256"]
    html = (PANEL / "index.html").read_text(encoding="utf-8")
    assert json.dumps(html).encode() in source
    assert html.count("$se(") == 1 and '$se("cmPanelStatus")' in html
    for token in ("$seev", "fetch(", "ipc.", "http:", "https:", "innerHTML"):
        assert token not in html
    assert "default-src 'none'" in html
    first = package(tmp_path / "first", panel=True)
    assert first.read_bytes() == package(tmp_path / "second", panel=True).read_bytes()
    with ZipFile(first) as archive:
        assert archive.read("main.js") == source
        assert archive.read("source/panel/index.html") == html.encode()
        assert json.loads(archive.read("manifest.json")) == result


@pytest.mark.parametrize("resource", [False, True])
def test_local_panel_lifecycle(tmp_path, resource):
    """Render only counters, never data or request identifiers."""
    node = shutil.which("node")
    if not node:
        pytest.skip("Node required for web view lifecycle")
    assemble(tmp_path, panel=not resource, panel_resource=resource)
    subprocess.run(
        [
            node,
            "tests/agent_panel.js",
            tmp_path / "main.js",
            "resource" if resource else "embedded",
        ],
        check=True,
        timeout=10,
    )


def test_resource_is_local_and_independently_pinned(tmp_path):
    """One script and one static custom interface must both survive readback."""
    stage = tmp_path / "stage"
    manifest = assemble(stage, panel_resource=True)
    html = (stage / "Interface0.htm").read_bytes()
    script = (stage / "main.js").read_bytes()
    digest = hashlib.sha256(html).hexdigest()
    assert html == (PANEL / "index.html").read_text(encoding="utf-8").encode()
    assert manifest["interface"] == {"file": "Interface0.htm", "sha256": digest}
    assert manifest["source_sha256"] == hashlib.sha256(script).hexdigest()
    assert digest.encode() in script and b"Network snapshot" not in script
    assert script.count(b".createWebView(") == 1
    assert html.count(b"$se(") == 1 and b'$se("cmPanelStatus")' in html
    assert b"default-src 'none'" in html
    for token in (
        b"$seev",
        b"fetch(",
        b"ipc.",
        b"http:",
        b"https:",
        b"XMLHttpRequest",
        b"WebSocket",
        b"sendBeacon",
        b"localStorage",
        b"document.write",
    ):
        assert token not in html
    loaded = tmp_path / "readback.js"
    interface = tmp_path / "readback.htm"
    loaded.write_bytes(script)
    interface.write_bytes(html)
    assert verify_loaded(stage, loaded, interface=interface)
    assert not verify_loaded(stage, loaded)
    assert not verify_loaded(stage, loaded, interface=stage / "Interface0.htm")
    for path in (interface, loaded, stage / "Interface0.htm", stage / "main.js"):
        original = path.read_bytes()
        path.write_bytes(original + b" ")
        assert not verify_loaded(stage, loaded, interface=interface)
        path.write_bytes(original)
    del manifest["interface"]
    (stage / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    assert not verify_loaded(stage, loaded)
    assert not verify_loaded(stage, loaded, interface=interface)


def test_resource_kit_is_separate_and_reproducible(tmp_path):
    """An optional resource must never replace a single-script kit."""
    root = tmp_path / "first"
    plain = package(root)
    original = plain.read_bytes()
    archive = package(root, panel_resource=True)
    assert plain != archive and plain.read_bytes() == original
    assert (
        archive.read_bytes()
        == package(tmp_path / "second", panel_resource=True).read_bytes()
    )
    with ZipFile(archive) as kit:
        assert kit.read("Interface0.htm") == kit.read("source/panel/index.html")
        manifest = json.loads(kit.read("manifest.json"))
        assert (
            hashlib.sha256(kit.read("Interface0.htm")).hexdigest()
            == manifest["interface"]["sha256"]
        )
        assert manifest["interface"]["sha256"].encode() in kit.read("BUILD.md")
        assert b"Custom Interfaces" in kit.read("BUILD.md")
    with pytest.raises(ValueError):
        assemble(root, panel=True, panel_resource=True)
    with pytest.raises(ValueError):
        package(root, panel=True, panel_resource=True)


def test_interface_change_updates_build_and_cannot_mix_staging_modes(
    tmp_path, monkeypatch
):
    """A page-only change must invalidate the module pin and the earlier readback."""
    panel = tmp_path / "panel"
    shutil.copytree(PANEL, panel)
    monkeypatch.setattr("scripts.build_agent.PANEL", panel)
    stage = tmp_path / "stage"
    first = assemble(stage, panel_resource=True)
    with pytest.raises(ValueError):
        assemble(stage)
    with pytest.raises(ValueError):
        assemble(stage, panel=True)
    single = tmp_path / "single"
    assemble(single)
    with pytest.raises(ValueError):
        assemble(single, panel_resource=True)
    old = tmp_path / "old.htm"
    shutil.copyfile(stage / "Interface0.htm", old)
    with (panel / "index.html").open("ab") as page:
        page.write(b"\n")
    second = assemble(stage, panel_resource=True)
    assert first["build"] != second["build"]
    assert first["source_sha256"] != second["source_sha256"]
    loaded = tmp_path / "readback.js"
    shutil.copyfile(stage / "main.js", loaded)
    assert not verify_loaded(stage, loaded, interface=old)
    assert not verify_loaded(stage, loaded, interface=tmp_path / "missing.htm")


@pytest.mark.parametrize(
    "fault",
    [
        "renamed",
        "wrong_id",
        "lone_cr_html",
        "lone_cr_js",
        "build",
        "input",
        "missing",
        "crossed_html",
        "crossed_script",
    ],
)
def test_resource_readback_rejects_mixed_inputs(tmp_path, fault):
    """The staged resource ID, input digest, build and exported bytes must agree."""
    stage = tmp_path / "stage"
    manifest = assemble(stage, panel_resource=True)
    page = stage / "Interface0.htm"
    exported = tmp_path / "export.htm"
    script = tmp_path / "export.js"
    shutil.copyfile(page, exported)
    shutil.copyfile(stage / "main.js", script)
    if fault == "renamed":
        page.rename(stage / "Interface1.htm")
    elif fault == "wrong_id":
        manifest["interface"]["file"] = "Interface1.htm"
    elif fault in {"lone_cr_html", "lone_cr_js"}:
        file = exported if fault == "lone_cr_html" else script
        file.write_bytes(file.read_bytes().replace(b"\n", b"\r", 1))
    elif fault == "build":
        manifest["build"] = assemble(tmp_path / "other", panel=True)["build"]
    elif fault == "input":
        item = next(i for i in manifest["inputs"] if i["file"] == "panel/index.html")
        item["sha256"] = "f" * 64
    elif fault == "crossed_html":
        # Even a matching page, exported page and sidecar must agree with the JS pin.
        edited = page.read_bytes() + b" "
        page.write_bytes(edited)
        exported.write_bytes(edited)
        digest = hashlib.sha256(edited).hexdigest()
        manifest["interface"]["sha256"] = digest
        for item in manifest["inputs"]:
            if item["file"] == "panel/index.html":
                item["sha256"] = digest
    elif fault == "crossed_script":
        # A complete single-script kit mixed into a two-file staging directory.
        single = tmp_path / "single"
        manifest = assemble(single)
        shutil.copyfile(single / "main.js", stage / "main.js")
        shutil.copyfile(single / "main.js", script)
    elif fault == "missing":
        exported.unlink()
    (stage / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    assert not verify_loaded(stage, script, interface=exported)
    assert not verify_loaded(stage, script)


@pytest.mark.parametrize("windows", ["js", "html", "both"])
def test_cisco_resource_readback_accepts_only_newline_conversion(tmp_path, windows):
    """Accept Windows editor lines while preserving every other byte."""
    stage = tmp_path / "stage"
    assemble(stage, panel_resource=True)
    script = tmp_path / "exported.js"
    page = tmp_path / "exported.htm"
    for filename, target, kind in (
        ("main.js", script, "js"),
        ("Interface0.htm", page, "html"),
    ):
        content = (stage / filename).read_bytes()
        if windows in {kind, "both"}:
            content = content.replace(b"\n", b"\r\n")
        target.write_bytes(content)
    originals = (script.read_bytes(), page.read_bytes())
    assert verify_loaded(stage, script, interface=page)
    assert originals == (script.read_bytes(), page.read_bytes())
    for path, raw in zip((script, page), originals, strict=True):
        for suffix in (b"\r", b" ", b"\r\n"):
            path.write_bytes(raw + suffix)
            assert not verify_loaded(stage, script, interface=page)
        path.write_bytes(raw)
