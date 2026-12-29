"""Check evidence of link identity, transport health and device placement."""

from __future__ import annotations

import json

from packet_tracer_mcp.infrastructure.execution.topology_observation import (
    LayoutApplicationStatus,
    LayoutPoint,
    LinkEndpoint,
    LinkExpectation,
    LinkObservationStatus,
    assess_layout_application,
    build_exact_link_readback_js,
    parse_exact_link_readback,
    verify_exact_link_convergence,
)
from packet_tracer_mcp.infrastructure.execution.transport_health import (
    TransportHealth,
    TransportHealthState,
    TransportName,
    select_transport,
)


def _expectation() -> LinkExpectation:
    return LinkExpectation(
        endpoint_a=LinkEndpoint("R1", "GigabitEthernet0/0"),
        endpoint_b=LinkEndpoint("SW1", "GigabitEthernet0/1"),
    )


def _link_payload(*, exact: bool, reason: str) -> str:
    endpoints = [
        {"device": "R1", "port": "GigabitEthernet0/0"},
        {"device": "SW1", "port": "GigabitEthernet0/1"},
    ]
    return json.dumps(
        {
            "exact": exact,
            "reason": reason,
            "both_ports_bound": exact,
            "same_link": exact,
            "observed_link_a": endpoints if exact else [],
            "observed_link_b": list(reversed(endpoints)) if exact else [],
        }
    )


def test_exact_link_js_reads_both_links_and_serializes_every_endpoint():
    """Read both ends and encode the requested ports as data."""
    expectation = LinkExpectation(
        endpoint_a=LinkEndpoint("R1');globalThis.pwned=true;//", "Gi0/0"),
        endpoint_b=LinkEndpoint("SW1", "Gi0/1"),
    )

    script = build_exact_link_readback_js(expectation)

    assert json.dumps(expectation.endpoint_a.device) in script
    assert ".getLink()" in script
    assert ".getPort1()" in script
    assert ".getPort2()" in script
    assert ".getOwnerDevice()" in script
    assert ".getName()" in script
    assert ".getModel()" in script
    assert (
        "__o.same_link&&__matches(__o.observed_link_a)&&__matches(__o.observed_link_b)"
    ) in script


def test_one_sided_or_wrong_peer_never_counts_as_exact_link_evidence():
    """Require reciprocal evidence from the intended peers."""
    observation = parse_exact_link_readback(
        json.dumps(
            {
                "exact": False,
                "reason": "ENDPOINT_MISMATCH",
                "both_ports_bound": True,
                "same_link": False,
                "observed_link_a": [
                    {"device": "R1", "port": "GigabitEthernet0/0"},
                    {"device": "OTHER", "port": "GigabitEthernet0/1"},
                ],
                "observed_link_b": [],
            }
        )
    )

    assert observation.exact is False
    assert observation.status is LinkObservationStatus.ENDPOINT_MISMATCH


def test_matching_endpoints_from_distinct_link_objects_are_not_exact():
    """Require both endpoints to refer to a single link."""
    endpoints = [
        {"device": "R1", "port": "GigabitEthernet0/0"},
        {"device": "SW1", "port": "GigabitEthernet0/1"},
    ]

    observation = parse_exact_link_readback(
        json.dumps(
            {
                "exact": True,
                "reason": "EXACT",
                "both_ports_bound": True,
                "same_link": False,
                "observed_link_a": endpoints,
                "observed_link_b": list(reversed(endpoints)),
            }
        )
    )

    assert not observation.exact
    assert not observation.same_link
    assert observation.status is LinkObservationStatus.ENDPOINT_MISMATCH


def test_link_convergence_waits_for_exact_current_readback():
    """Poll until current evidence matches both ends."""
    replies = iter(
        [
            _link_payload(exact=False, reason="NO_LINK"),
            _link_payload(exact=True, reason="EXACT"),
        ]
    )
    seen: list[tuple[str, float]] = []

    def send(script: str, timeout: float) -> str:
        seen.append((script, timeout))
        return next(replies)

    result = verify_exact_link_convergence(
        send,
        _expectation(),
        timeout_seconds=1.0,
        poll_interval_seconds=0.01,
    )

    assert result.verified is True
    assert result.attempts == 2
    assert result.observation.status is LinkObservationStatus.EXACT
    assert len(seen) == 2


def test_link_convergence_rejects_an_exact_flag_for_the_wrong_peer_pair():
    """Reject unrelated endpoints even when the exact flag is true."""
    wrong = json.dumps(
        {
            "exact": True,
            "reason": "EXACT",
            "both_ports_bound": True,
            "same_link": True,
            "observed_link_a": [
                {"device": "R1", "port": "GigabitEthernet0/0"},
                {"device": "WRONG", "port": "GigabitEthernet0/1"},
            ],
            "observed_link_b": [
                {"device": "WRONG", "port": "GigabitEthernet0/1"},
                {"device": "R1", "port": "GigabitEthernet0/0"},
            ],
        }
    )
    now = [0.0]

    result = verify_exact_link_convergence(
        lambda _script, _timeout: wrong,
        _expectation(),
        timeout_seconds=0.01,
        clock=lambda: now[0],
        sleeper=lambda seconds: now.__setitem__(0, now[0] + seconds),
    )

    assert result.verified is False
    assert result.observation.status is LinkObservationStatus.ENDPOINT_MISMATCH


def test_link_convergence_rejects_model_drift_when_model_identity_is_required():
    """Compare the device model when the request specifies one."""
    expectation = LinkExpectation(
        endpoint_a=LinkEndpoint("R1", "GigabitEthernet0/0", "2911"),
        endpoint_b=LinkEndpoint("SW1", "GigabitEthernet0/1", "2960-24TT"),
    )
    wrong_model = json.dumps(
        {
            "exact": True,
            "reason": "EXACT",
            "both_ports_bound": True,
            "same_link": True,
            "observed_link_a": [
                {"device": "R1", "port": "GigabitEthernet0/0", "model": "1841"},
                {"device": "SW1", "port": "GigabitEthernet0/1", "model": "2960-24TT"},
            ],
            "observed_link_b": [
                {"device": "SW1", "port": "GigabitEthernet0/1", "model": "2960-24TT"},
                {"device": "R1", "port": "GigabitEthernet0/0", "model": "1841"},
            ],
        }
    )
    now = [0.0]

    result = verify_exact_link_convergence(
        lambda _script, _timeout: wrong_model,
        expectation,
        timeout_seconds=0.01,
        clock=lambda: now[0],
        sleeper=lambda seconds: now.__setitem__(0, now[0] + seconds),
    )

    assert result.verified is False
    assert result.observation.status is LinkObservationStatus.ENDPOINT_MISMATCH


def test_link_convergence_has_a_hard_deadline():
    """Stop polling at the convergence deadline."""
    now = [0.0]

    def clock() -> float:
        return now[0]

    def sleep(seconds: float) -> None:
        now[0] += seconds

    result = verify_exact_link_convergence(
        lambda _script, _timeout: _link_payload(exact=False, reason="NO_LINK"),
        _expectation(),
        timeout_seconds=0.05,
        poll_interval_seconds=0.02,
        clock=clock,
        sleeper=sleep,
    )

    assert result.verified is False
    assert result.elapsed_seconds <= 0.05
    assert result.attempts == 4
    assert result.observation.status is LinkObservationStatus.NO_LINK


def test_transport_health_separates_polling_from_command_roundtrip():
    """Keep poll recency separate from command availability."""
    polling = TransportHealth(
        transport=TransportName.HTTP,
        transport_up=True,
        polling=True,
        command_path_responsive=False,
        command_probe_attempted=False,
    )
    degraded = TransportHealth(
        transport=TransportName.HTTP,
        transport_up=True,
        polling=True,
        command_path_responsive=False,
        command_probe_attempted=True,
    )

    assert polling.state is TransportHealthState.POLLING
    assert polling.selectable is True
    assert degraded.state is TransportHealthState.DEGRADED
    assert degraded.selectable is False


def test_transport_health_distinguishes_local_transport_from_unresponsive():
    """Distinguish transport availability from a responsive client."""
    transport_only = TransportHealth(
        transport=TransportName.HTTP,
        transport_up=True,
        polling=False,
        command_path_responsive=False,
        command_probe_attempted=False,
    )
    absent = TransportHealth(
        transport=TransportName.FILE,
        transport_up=False,
        polling=False,
        command_path_responsive=False,
        command_probe_attempted=False,
    )

    assert transport_only.state is TransportHealthState.TRANSPORT_UP
    assert absent.state is TransportHealthState.UNRESPONSIVE


def test_transport_selection_declares_fallback_but_forbids_silent_replay():
    """Disclose fallback without replaying a mutation."""
    responsive_http = TransportHealth(
        transport=TransportName.HTTP,
        transport_up=True,
        polling=True,
        command_path_responsive=True,
    )
    responsive_file = TransportHealth(
        transport=TransportName.FILE,
        transport_up=True,
        polling=True,
        command_path_responsive=True,
    )

    selection = select_transport(responsive_http, responsive_file)

    assert selection.selected is TransportName.HTTP
    assert selection.fallback is TransportName.FILE
    assert selection.pinned_for_operation is True
    assert selection.silent_replay_allowed is False


def test_degraded_http_selects_file_explicitly():
    """Choose file transport explicitly after HTTP degradation."""
    degraded_http = TransportHealth(
        transport=TransportName.HTTP,
        transport_up=True,
        polling=True,
        command_path_responsive=False,
    )
    responsive_file = TransportHealth(
        transport=TransportName.FILE,
        transport_up=True,
        polling=True,
        command_path_responsive=True,
    )

    selection = select_transport(degraded_http, responsive_file)

    assert selection.selected is TransportName.FILE
    assert "explicit fallback" in selection.reason


def test_layout_evidence_preserves_requested_ack_observation_and_tolerance():
    """Report each stage of positioning and its tolerance."""
    evidence = assess_layout_application(
        LayoutPoint(200, 300),
        acknowledged=True,
        observed=LayoutPoint(205, 292),
        tolerance=8,
    )

    assert evidence.status is LayoutApplicationStatus.OBSERVED
    assert evidence.drift is not None
    assert evidence.drift.x == 5
    assert evidence.drift.y == -8
    assert evidence.within_tolerance is True


def test_layout_drift_is_not_misreported_as_verified_position():
    """Detect observed offsets beyond tolerance."""
    evidence = assess_layout_application(
        LayoutPoint(200, 300),
        acknowledged=True,
        observed=LayoutPoint(220, 300),
        tolerance=8,
    )

    assert evidence.status is LayoutApplicationStatus.DRIFTED
    assert evidence.within_tolerance is False


def test_layout_without_ack_remains_requested_even_if_a_coordinate_is_visible():
    """Keep unacknowledged placement at the requested stage."""
    evidence = assess_layout_application(
        LayoutPoint(200, 300),
        acknowledged=False,
        observed=LayoutPoint(200, 300),
        tolerance=8,
    )

    assert evidence.status is LayoutApplicationStatus.REQUESTED
    assert evidence.acknowledged is False
    assert evidence.within_tolerance is None


def test_tool_registry_wires_exact_link_readback_and_pinned_transports(monkeypatch):
    """Check the evidence and transport guards at each tool entry point."""
    from inspect import getsource

    from mcp.server.fastmcp import FastMCP

    from packet_tracer_mcp.adapters.mcp import deployment_tools, tool_registry

    monkeypatch.setattr(tool_registry, "FileBridge", object)
    server = FastMCP("link-layout")
    tool_registry.register_tools(server)

    def handler(name: str) -> str:
        registered = server._tool_manager.get_tool(name)
        assert registered is not None
        return getsource(registered.fn)

    add_link = handler("pt_add_link")
    deploy = handler("pt_live_deploy")
    move = handler("pt_move_device")
    bridge_status = handler("pt_bridge_status")
    capability_probe = handler("pt_probe_capabilities")
    assert "verify_exact_link_convergence(" in add_link
    classic = getsource(deployment_tools._deploy_classic)
    enterprise = getsource(deployment_tools._deploy_enterprise)
    assert "verify_exact_link_convergence(" in classic
    assert "request, expectation" in classic
    assert "PacketTracerPhysicalTopologyRuntime(request)" in enterprise
    assert "channel=operation_channel" in add_link
    assert "channel=operation_channel" in deploy
    assert "require_command_path=True" in add_link
    assert "require_command_path=True" in deploy
    assert "no se reejecutó por otro canal" in add_link
    assert "build_layout_observation_js(" in move
    assert "assess_layout_application(" in move
    assert "tolerance" in move
    assert "health_checks.snapshot(" in bridge_status
    assert "format_transport_health(" in bridge_status
    assert "silent_replay_allowed=false" in bridge_status
    assert "_run_on_pinned_transport" in capability_probe
    assert "operation_channel=operation_channel" in capability_probe
    assert "require_command_path=True" in capability_probe
    assert (
        deploy.index('if plan.hash_schema_version == "2":')
        < deploy.index("return _deploy_enterprise(")
        < deploy.index("return _deploy_classic(")
    )
    assert "script = generate_executable_script(plan)" in classic
    assert "generate_executable_script(" not in enterprise + deploy
    assert "EnterprisePhysicalTopologyDeployer(" in enterprise
    assert "E5-E9 no fueron aplicados por esta operación física" in enterprise


def test_explicit_channel_is_consumed_only_by_send_and_wait_helper(monkeypatch):
    """Pass an explicit channel to dispatch and keep preflight independent."""
    from inspect import getsource

    from packet_tracer_mcp.adapters.mcp import tool_registry

    monkeypatch.setattr(tool_registry, "FileBridge", object)
    bridge = tool_registry._compose_session().bridge
    bridge_helper = getsource(bridge.send_and_wait)
    check_bridge = getsource(bridge.check)

    assert "ch = channel if channel is not None else _pick_channel()" in bridge_helper
    assert "ch = _pick_channel()" in check_bridge
    assert "channel if channel is not None" not in check_bridge


class TestExactLinkIdentityUsesUuid:
    """Dos `getLink()` sobre el mismo enlace no son el mismo objeto.

    Medido en PT 9.0.1.0858 sobre un enlace recien creado: `la === lb` dio
    false mientras `getObjectUuid()` devolvio el mismo valor en ambos extremos.
    Comparar por identidad de objeto habria declarado ENDPOINT_MISMATCH en todo
    enlace real.
    """

    def _script(self):
        from packet_tracer_mcp.infrastructure.execution.topology_observation import (
            LinkEndpoint,
            LinkExpectation,
            build_exact_link_readback_js,
        )

        return build_exact_link_readback_js(
            LinkExpectation(
                endpoint_a=LinkEndpoint("R1", "GigabitEthernet0/0"),
                endpoint_b=LinkEndpoint("R2", "GigabitEthernet0/0"),
            )
        )

    def test_the_declared_identity_is_compared_before_object_identity(self):
        """Prefer the declared link UUID to JavaScript reference identity."""
        script = self._script()

        assert "getObjectUuid" in script
        assert script.index("getObjectUuid") < script.index("__l1===__l2")

    def test_object_identity_remains_only_as_a_fallback(self):
        """Compare references only when the UUID is unavailable."""
        assert "__l1===__l2" in self._script()
