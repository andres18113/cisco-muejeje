"""Exercise the sealed hardware bundle without reaching the native application."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from scripts.build_closed_agent import ROOT, check_exports, render
from scripts.closed_plan import compile_plan


def test_closed_session(tmp_path: Path) -> None:
    """Require one execution per grant and a fresh, strictly read-only reopen."""
    node = shutil.which("node")
    if not node:
        pytest.skip("Node required to run the compiled engine")
    kit = tmp_path / "kit"
    kit.mkdir()
    assets = render("hardware", "1" * 32)
    for name, data in assets.items():
        (kit / name).write_bytes(data)
    script = tmp_path / "independent.js"
    page = tmp_path / "independent.htm"
    for target, name in ((script, "main.js"), (page, "Interface0.htm")):
        target.write_bytes(assets[name].replace(b"\n", b"\r\n"))
    check_exports(assets, kit, script, page)
    with pytest.raises(ValueError):
        check_exports(assets, kit, kit / "main.js", page)
    with pytest.raises(ValueError):
        check_exports(render("hardware", "2" * 32), kit, script, page)
    page.write_bytes(page.read_bytes() + b" ")
    with pytest.raises(ValueError):
        check_exports(assets, kit, script, page)
    for excluded in (b"cmPoll(", b"cmAdmit(", b"cmEnvelope(", b"executeCode("):
        assert excluded not in assets["main.js"]
    subprocess.run(
        [node, "tests/closed_session.js", str(kit / "main.js")], check=True, timeout=20
    )


@pytest.mark.parametrize("trial", ["", "x" * 32, "../trial", "f" * 32 + "\n"])
def test_invalid_trial(trial: str) -> None:
    """Reject trial IDs that cannot denote a fixed slot."""
    with pytest.raises(ValueError):
        render("hardware", trial)


def test_core_session(tmp_path: Path) -> None:
    """Exercise all phases of a compiled three-router module in synthetic IPC."""
    node = shutil.which("node")
    if not node:
        pytest.skip("Node required to run the compiled engine")
    script = tmp_path / "main.js"
    script.write_bytes(render("routing-core", "2" * 32)["main.js"])
    subprocess.run([node, "tests/closed_core.js", str(script)], check=True, timeout=20)


def test_private_radio_sample(tmp_path: Path) -> None:
    """Require the fixed sample to stop safely or produce two observation sets."""
    node = shutil.which("node")
    if not node:
        pytest.skip("Node required to exercise the closed radio pilot")
    bundle = render("radio-sample", "3" * 32)["main.js"]
    assert b"function cmRadioPilot(" in bundle
    assert b"enterCommand(" not in bundle
    assert bundle.count(b".setSsid(") == 1
    assert b"function cmRadioPilot(" not in render("hardware", "3" * 32)["main.js"]
    script = tmp_path / "radio.js"
    script.write_bytes(bundle)
    subprocess.run([node, "tests/radio-pilot.test.js"], check=True, timeout=15)
    subprocess.run([node, "tests/closed_radio.js", str(script)], check=True, timeout=15)


def test_radio_cross(tmp_path: Path) -> None:
    """Exercise the two observed BSSIDs without building a deployment kit."""
    node = shutil.which("node")
    if not node:
        pytest.skip("Node required to exercise radio-cross")
    bundle = render("radio-cross", "4" * 32)["main.js"]
    assert b"enterCommand(" not in bundle
    assert bundle.count(b".setSsid(") == 1
    script = tmp_path / "cross.js"
    script.write_bytes(bundle)
    subprocess.run([node, "tests/closed_radio.js", str(script)], check=True, timeout=15)
    plan = compile_plan(ROOT, "radio-cross")
    subprocess.run(
        [node, "tests/radio-cross.test.js"],
        input=json.dumps(plan).encode(),
        check=True,
        timeout=15,
    )


def test_radio_discovery() -> None:
    """Exercise the conditional phases against the pinned offline plan."""
    node = shutil.which("node")
    if not node:
        pytest.skip("Node required to exercise radio-discovery")
    plan = compile_plan(ROOT, "radio-discovery")
    subprocess.run(
        [node, "tests/radio-discovery.test.js"],
        input=json.dumps(plan).encode(),
        check=True,
        timeout=15,
    )


def test_radio_profile_only(tmp_path: Path) -> None:
    """Allow one profile call and one EXEC read, and refuse any reopening."""
    node = shutil.which("node")
    if not node:
        pytest.skip("Node required to exercise radio-profile-only")
    bundle = render("radio-profile-only", "5" * 32)["main.js"]
    for call in (
        b".setSsid(",
        b".setCurrentProfileStringIPs(",
        b".moveByInPhysicalWS(0, 0)",
        b'query(name, "show ip dhcp binding")',
    ):
        assert bundle.count(call) == 1
    radio = bundle.split(b"function cmRadioPilot(")[1]
    assert not re.search(rb"\.(password|userID|key|setDhcp\w*|dhcpRun)\b", radio)
    effects = set(re.findall(rb"\.((?:set|reset|move|add|remove|delete)\w+)\(", radio))
    assert effects == {b"setSsid", b"setCurrentProfileStringIPs", b"moveByInPhysicalWS"}
    script = tmp_path / "profile.js"
    script.write_bytes(bundle)
    for name in ("hardware", "routing-core", "full", "radio-cross", "radio-discovery"):
        other = render(name, "5" * 32)["main.js"]
        assert b".setCurrentProfileStringIPs(" not in other
    plan = json.dumps(compile_plan(ROOT, "radio-profile-only")).encode()
    for command, data in (
        ([node, "tests/radio-profile-only.test.js"], plan),
        ([node, "tests/closed_radio_profile_only.js", str(script)], None),
    ):
        subprocess.run(command, input=data, check=True, timeout=30)


def test_closed_radio_stock() -> None:
    """Keep the factory pair untouched and exclude profile writes from the build."""
    bundle = render("radio-stock", "6" * 32)["main.js"]
    assert b"function cmRadioStock(" in bundle
    assert b"setCurrentProfile" not in bundle and b"addProfile" not in bundle
    assert bundle.count(b".moveByInPhysicalWS(0, 0)") == 1
    assert bundle.count(b".setSsid(") == 1
    node = shutil.which("node")
    if not node:
        pytest.skip("Node required to exercise radio-stock")
    subprocess.run(
        [node, "tests/radio-stock.test.js"],
        input=json.dumps(compile_plan(ROOT, "radio-stock")).encode(),
        check=True,
        timeout=30,
    )


def test_closed_radio_align(tmp_path: Path) -> None:
    """Write one AP SSID at most and leave every station and profile alone."""
    bundle = render("radio-align", "7" * 32)["main.js"]
    assert b"function cmRadioAlign(" in bundle
    assert b"function cmRadioStock(" not in bundle
    radio = bundle.split(b"function cmRadioPilot(")[1]
    assert not re.search(rb"\.(password|userID|key|authenType|dhcpRun)\b", radio)
    effects = re.findall(rb"\.((?:set|reset|move|add|remove|delete)\w+)\(", radio)
    assert sorted(effects) == [b"moveByInPhysicalWS", b"setSsid"]
    assert bundle.count(b".moveByInPhysicalWS(0, 0)") == 1
    node = shutil.which("node")
    if not node:
        pytest.skip("Node required to exercise radio-align")
    script = tmp_path / "align.js"
    script.write_bytes(bundle)
    plan = json.dumps(compile_plan(ROOT, "radio-align")).encode()
    for command, data in (
        ([node, "tests/radio-align.test.js"], plan),
        ([node, "tests/closed_radio_align.js", str(script)], None),
    ):
        subprocess.run(command, input=data, check=True, timeout=30)


def test_closed_radio_six(tmp_path: Path) -> None:
    """Ask each station once at most, with no station, profile or power write."""
    bundle = render("radio-six", "8" * 32)["main.js"]
    assert b"function cmRadioSix(" in bundle
    assert b"function cmRadioStock(" not in bundle
    radio = bundle.split(b"function cmRadioPilot(")[1]
    assert not re.search(rb"\.(password|userID|key|authenType|dhcpRun)\b", radio)
    effects = re.findall(rb"\.((?:set|reset|move|add|remove|delete)\w+)\(", radio)
    assert sorted(effects) == [b"moveByInPhysicalWS", b"setSsid"]
    assert bundle.count(b".moveByInPhysicalWS(0, 0)") == 1
    node = shutil.which("node")
    if not node:
        pytest.skip("Node required to exercise radio-six")
    script = tmp_path / "six.js"
    script.write_bytes(bundle)
    plan = json.dumps(compile_plan(ROOT, "radio-six")).encode()
    for command, data in (
        ([node, "tests/radio-six.test.js"], plan),
        ([node, "tests/closed_radio_align.js", str(script)], None),
    ):
        subprocess.run(command, input=data, check=True, timeout=30)


def test_closed_radio_zone(tmp_path: Path) -> None:
    """Gate the wired path, then write one AP SSID and ask each station once."""
    bundle = render("radio-zone", "9" * 32)["main.js"]
    assert b"function cmRadioZone(" in bundle and b"function cmClosedZone(" in bundle
    for name in (b"cmRadioStock", b"cmRadioAlign", b"cmRadioSix", b"cmClosedSettle"):
        assert b"function " + name + b"(" not in bundle
    radio = bundle.split(b"function cmRadioPilot(")[1]
    assert not re.search(rb"\.(password|userID|key|authenType|dhcpRun)\b", radio)
    effects = re.findall(rb"\.((?:set|reset|move|add|remove|delete)\w+)\(", radio)
    assert sorted(effects) == [b"moveByInPhysicalWS", b"setSsid"]
    assert bundle.count(b".moveByInPhysicalWS(0, 0)") == 1
    node = shutil.which("node")
    if not node:
        pytest.skip("Node required to exercise radio-zone")
    script = tmp_path / "zone.js"
    script.write_bytes(bundle)
    plan = json.dumps(compile_plan(ROOT, "radio-zone")).encode()
    for command, data in (
        ([node, "tests/radio-zone.test.js"], plan),
        ([node, "tests/closed_radio_zone.js", str(script)], None),
    ):
        subprocess.run(command, input=data, check=True, timeout=60)


def test_closed_simulated_traffic(tmp_path: Path) -> None:
    """Restrict the probe to opt-in full deployments and test the six windows."""
    node = shutil.which("node")
    if not node:
        pytest.skip("Node required to exercise the traffic reader")
    for name in ("hardware", "routing-core"):
        with pytest.raises(ValueError, match="Traffic requires full"):
            render(name, "2" * 32, traffic=True)
    probe = b"function cmClosedTraffic("
    assert probe not in render("full", "2" * 32)["main.js"]
    bundle = render("full", "2" * 32, traffic=True)["main.js"]
    assert bundle.count(probe) == 1
    script = tmp_path / "traffic.js"
    script.write_bytes(bundle)
    subprocess.run([node, "--check", str(script)], check=True, timeout=10)
    subprocess.run([node, "tests/closed_traffic.js"], check=True, timeout=10)


def test_single_session_bundle(tmp_path: Path) -> None:
    """An integrated trial has one executable authority and no reopening role."""
    node = shutil.which("node")
    if not node:
        pytest.skip("Node required")
    for profile in ("hardware", "radio-zone", "routing-core"):
        with pytest.raises(ValueError, match="requires full"):
            render(profile, "3" * 32, integrated=True)
    assets = render("full", "3" * 32, integrated=True)
    script = tmp_path / "integrated.js"
    script.write_bytes(assets["main.js"])
    subprocess.run([node, "--check", str(script)], check=True, timeout=10)
    subprocess.run(
        [node, "tests/closed_integrated.js", str(script)], check=True, timeout=10
    )
