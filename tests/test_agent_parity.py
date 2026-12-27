"""Exercise CP-LIVE and CP-SCALE over isolated stdio and a real temporary mailbox."""

import asyncio
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from packet_tracer_mcp.application.use_cases.compose_cp_scale_canonical import (
    CPScaleCanonicalStage,
    project_cp_scale_canonical_stage,
)
from packet_tracer_mcp.domain.enterprise.models.configuration import (
    SetEndpointDhcp,
    SetEndpointStaticAddress,
)
from packet_tracer_mcp.infrastructure.catalog.measured_port_inventories import (
    MEASURED_BACKEND_VERSION,
)
from scripts.build_agent import assemble
from tests import test_agent_enterprise
from tests.poe_delivery_capabilities import (
    compose_delivery_qualified_cp_scale_canonical,
)


@pytest.fixture(scope="module")
def parity_plan():
    """Reuse the canonical offline PoE capability source across observations."""
    plan = compose_delivery_qualified_cp_scale_canonical(
        packet_tracer_version=MEASURED_BACKEND_VERSION
    )
    assert plan.valid
    return plan


async def _observe(tmp_path, folder, plan):
    # The reconciler sits on the opt-in surface. No artifact or source export
    # exists, so mutation admission cannot succeed in this synthetic session.
    host = Path(test_agent_enterprise.__file__).with_name("agent_isolated_host.py")
    params = StdioServerParameters(
        command=sys.executable,
        args=[
            "-IB",
            str(host),
            "agent",
            "--manifest",
            "manifest.json",
            "--operations",
            "--session",
            folder.name,
            "--artifact",
            str(tmp_path / "absent.pts"),
            "--artifact-sha256",
            "0" * 64,
            "--registered-source",
            str(tmp_path / "absent.js"),
        ],
        cwd=tmp_path,
        env={"LOCALAPPDATA": str(tmp_path)},
    )
    arguments = {
        "topology": plan.topology.model_dump(mode="json"),
        "configuration": plan.configuration.model_dump(mode="json"),
    }
    async with stdio_client(params) as pipes, ClientSession(*pipes) as client:
        await client.initialize()
        tool = "pt_agent_reconcile_plan"
        invalid = dict(
            arguments,
            configuration=dict(arguments["configuration"], semantic_hash="0" * 64),
        )
        refusal = await client.call_tool(tool, invalid)
        assert not refusal.isError
        assert json.loads(refusal.content[0].text)["code"] == "UNBOUND_PLAN"
        assert not (folder / "controller").exists()
        for area in ("in", "mark", "out"):
            assert not list((folder / area).glob("*.json"))
        reply = await client.call_tool(tool, arguments)
        assert not reply.isError
        return json.loads(reply.content[0].text)


@pytest.mark.parametrize(
    ("stage", "counts", "drift"),
    [
        (CPScaleCanonicalStage.ROUTING_CORE, (3, 3, 0), False),
        (CPScaleCanonicalStage.REMAINING, (314, 219, 132), False),
        (CPScaleCanonicalStage.REMAINING, (314, 219, 132), True),
    ],
)
def test_canonical_plan_over_first_party_mailbox(
    tmp_path, parity_plan, stage, counts, drift
):
    """Check all read receipts and detect a wrong gateway in the second page."""
    node = shutil.which("node")
    if not node:
        pytest.skip("Node required for synthetic IPC")
    plan = project_cp_scale_canonical_stage(parity_plan, stage)
    fixture = test_agent_enterprise._fixture(plan)
    targets = [
        action
        for action in plan.configuration.actions
        if isinstance(action, (SetEndpointStaticAddress, SetEndpointDhcp))
    ]
    expected = []
    if drift:
        final = targets[-1]
        assert final.gateway != "0.0.0.0"
        fixture["devices"][final.device_name]["endpoint"]["gateway"] = "0.0.0.0"
        expected.append(
            dict(
                id=final.id,
                name=final.device_name,
                port=final.interface,
                fields=["gateway"],
            )
        )
    data = tmp_path / "fixture.json"
    data.write_text(json.dumps(fixture), encoding="utf-8")
    manifest = assemble(tmp_path)
    command = [
        node,
        Path(__file__).with_name("agent_bundle.js"),
        tmp_path / "main.js",
        "isolated",
        "enterprise",
    ]
    with (
        data.open("rb") as source,
        subprocess.Popen(
            command, cwd=tmp_path, stdin=source, stdout=subprocess.PIPE
        ) as engine,
    ):
        try:
            assert engine.stdout.readline().strip() == b"ready"
            (folder,) = (tmp_path / "packet-tracer-mcp" / "agent" / "v1").iterdir()
            result = asyncio.run(asyncio.wait_for(_observe(tmp_path, folder, plan), 25))
            assert engine.poll() is None
        finally:
            if engine.poll() is None:
                engine.terminate()
    assert result["outcome"] == "COMPLETED"
    assert result["code"] == ("DRIFT" if drift else "MATCH")
    assert result["differences"] == expected and result["verified"] is False
    assert (result["devices"], result["links"], result["endpoints"]) == counts
    receipts = sorted(
        (json.loads(p.read_bytes()) for p in (folder / "out").glob("*.json")),
        key=lambda r: r["seq"],
    )
    assert [r["name"] for r in receipts] == ["hello", "topology.observe"] + [
        "endpoint.batch"
    ] * (2 if targets else 0)
    assert all(
        r["session"] == folder.name
        and r["build"] == manifest["build"]
        and r["outcome"] == "COMPLETED"
        for r in receipts
    )
    assert [r["seq"] for r in receipts] == list(range(1, len(receipts) + 1))
    for record, evidence in zip(receipts[1:], result["evidence"], strict=True):
        assert all(
            record[key] == evidence[key]
            for key in ("op", "seq", "session", "build", "code")
        )
    pages = [json.loads(r["request"])["args"]["targets"] for r in receipts[2:]]
    assert [len(page) for page in pages] == ([128, 4] if targets else [])
    assert [item for page in pages for item in page] == [
        {"name": a.device_name, "port": a.interface} for a in targets
    ]
