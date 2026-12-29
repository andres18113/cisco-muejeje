"""Check the immutable inputs of a two-file Cisco editor comparison."""

import codecs
import json
import shutil
import sys

import pytest

from scripts.build_agent import INTERFACE, SOURCE, assemble, main, verify_loaded


@pytest.fixture
def readback(tmp_path):
    """Simulate two separate Windows editor exports."""
    stage = tmp_path / "stage"
    assemble(stage, panel_resource=True)
    script = tmp_path / "readback.js"
    page = tmp_path / "readback.htm"
    for source, target in ((stage / "main.js", script), (stage / INTERFACE, page)):
        target.write_bytes(source.read_bytes().replace(b"\n", b"\r\n"))
    return stage, script, page


@pytest.mark.parametrize(
    "change",
    [
        {"module": "org.example.other"},
        {"pt": "9.0.1"},
        {"version": "1.0.0"},
        {"protocol": True},
        {"protocol": 1.0},
        {"protocol": "1"},
        {"protocol": 2},
    ],
)
def test_manifest_must_describe_the_resource_agent(readback, change):
    """Reject identities that are unbound to the resource build."""
    stage, script, page = readback
    path = stage / "manifest.json"
    data = json.loads(path.read_bytes())
    path.write_bytes(json.dumps(data | change).encode())
    assert not verify_loaded(stage, script, interface=page)


@pytest.mark.parametrize(
    "change", ["hash", "order", "partial", "duplicate", "encoding"]
)
def test_resource_manifest_is_complete_and_unambiguous(readback, change):
    """The other inputs also belong to this exact script and page."""
    stage, script, page = readback
    path = stage / "manifest.json"
    manifest = json.loads(path.read_bytes())
    inputs = manifest["inputs"]
    if change == "hash":
        inputs[0]["sha256"] = "f" * 64
    elif change == "order":
        inputs.reverse()
    elif change == "partial":
        del inputs[0]
    text = json.dumps(manifest)
    if change == "duplicate":
        text = '{"module":"org.example.foreign",' + text[1:]
    path.write_bytes(text.encode("utf-16" if change == "encoding" else "utf-8"))
    assert not verify_loaded(stage, script, interface=page)


@pytest.mark.parametrize("change", ["hardlink", "bom", "missing"])
@pytest.mark.parametrize(
    "name", ["manifest.json", INTERFACE, "main.js", "readback.js", "readback.htm"]
)
def test_resource_evidence_requires_single_files(readback, tmp_path, name, change):
    """Refuse even a hard link to a third file outside the comparison."""
    stage, script, page = readback
    path = (tmp_path if name.startswith("readback.") else stage) / name
    if change == "hardlink":
        (tmp_path / "other").hardlink_to(path)
    elif change == "bom":
        path.write_bytes(codecs.BOM_UTF8 + path.read_bytes())
    else:
        path.unlink()
    assert not verify_loaded(stage, script, interface=page)


def test_cli_compares_both_exports_without_rewriting(readback, monkeypatch, capsys):
    """Keep the CRLF exports and report a single failure on an invalid manifest."""
    stage, script, page = readback
    argv = [
        "build_agent",
        "--panel-resource",
        "--output",
        str(stage),
        "--verify-loaded",
        str(script),
        "--verify-interface",
        str(page),
    ]
    monkeypatch.setattr(sys, "argv", argv)
    original = (script.read_bytes(), page.read_bytes())
    main()
    assert "Both inputs match" in capsys.readouterr().out
    path = stage / "manifest.json"
    path.write_bytes(b'{"module":"example"')
    with pytest.raises(SystemExit, match="Source readback differs"):
        main()
    assert not capsys.readouterr().out
    assert original == (script.read_bytes(), page.read_bytes())


def test_resource_readback_cannot_be_accepted_in_embedded_mode(
    readback, monkeypatch, capsys
):
    """The CLI must honor the selected panel variant."""
    stage, script, page = readback
    argv = [
        "build_agent",
        "--panel",
        "--output",
        str(stage),
        "--verify-loaded",
        str(script),
        "--verify-interface",
        str(page),
    ]
    monkeypatch.setattr(sys, "argv", argv)
    with pytest.raises(SystemExit) as error:
        main()
    assert error.value.code == 2
    assert not capsys.readouterr().out


def test_coherent_foreign_kit_is_not_the_local_build(readback, tmp_path):
    """A matching pair of exports from a different revision cannot qualify here."""
    stage, script, page = readback
    source = tmp_path / "another"
    shutil.copytree(SOURCE, source)
    with (source / "main.js").open("ab") as stream:
        stream.write(b" ")
    assemble(stage, source, panel_resource=True)
    shutil.copyfile(stage / "main.js", script)
    assert not verify_loaded(stage, script, interface=page)
