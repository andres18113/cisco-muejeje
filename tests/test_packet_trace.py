"""Tests del trace de simulación (pt_read_packet_trace y compañía).

La forma de los datos está verificada contra PT 9.0.0.0810: un `ping` desde un
PC-PT a su gateway genera dos frames — el ICMP queda en buffer (traffic type 0)
mientras sale primero el ARP broadcast (type 5) — y cada uno trae su log de
decisiones por capa OSI.
"""

from pathlib import Path

import pytest

from packet_tracer_mcp.domain.services.packet_trace import (
    FAILURE_STATUSES,
    TRAFFIC_TYPES,
    frame_status,
    summarize_trace,
    traffic_type_label,
)

# Frame real capturado de PT: el ICMP que queda esperando la resolución ARP.
ICMP_BUFFERED = {
    "device": "PC1",
    "destination": "192.168.0.1",
    "traffic_type": "ICMP",
    "buffered": True,
    "decisions": [
        {
            "layer": 3,
            "inbound": False,
            "description": "The Ping process starts the next ping request.",
        },
        {
            "layer": 2,
            "inbound": False,
            "description": "The next-hop IP address is not in the ARP table. The ARP "
            "process tries to send an ARP request for that IP address "
            "and buffers this packet.",
        },
    ],
}


def _frame(**overrides) -> dict:
    base = {
        "device": "PC1",
        "destination": "192.168.0.1",
        "traffic_type": "ICMP",
        "decisions": [],
    }
    base.update(overrides)
    return base


class TestTrafficTypeLabel:
    """Check traffic labels for captured frames."""

    @pytest.mark.parametrize("raw,label", [(0, "ICMP"), (5, "ARP")])
    def test_measured_types(self, raw, label):
        """Solo 0 y 5 fueron observados contra PT real."""
        assert traffic_type_label(raw) == label
        assert TRAFFIC_TYPES[raw] == label

    def test_unobserved_type_is_not_invented(self):
        """Inventar un nombre para un valor no observado sería una claim falsa."""
        assert traffic_type_label(9) == "type9"


class TestFrameStatus:
    """Check flag precedence and blocking frame states."""

    def test_pending_when_nothing_is_set(self):
        """Treat an unmarked frame as pending."""
        assert frame_status(_frame()) == "pending"

    @pytest.mark.parametrize(
        "flag,status",
        [
            ("dropped", "dropped"),
            ("collided_on_link", "collided_on_link"),
            ("collided_at_device", "collided_at_device"),
            ("not_forwarded", "not_forwarded"),
            ("unexpected", "unexpected"),
            ("buffered", "buffered"),
            ("in_transit", "in_transit"),
            ("accepted", "accepted"),
            ("sent", "sent"),
        ],
    )
    def test_each_flag_maps_to_its_status(self, flag, status):
        """Recognize the state associated with each flag."""
        assert frame_status(_frame(**{flag: True})) == status

    def test_failure_wins_over_success(self):
        """Un frame descartado importa más que uno 'enviado' en el mismo tick."""
        assert frame_status(_frame(sent=True, dropped=True)) == "dropped"

    def test_collision_wins_over_buffered(self):
        """Prefer a collision when both flags are present."""
        assert (
            frame_status(_frame(buffered=True, collided_on_link=True))
            == "collided_on_link"
        )

    def test_failure_statuses_are_the_ones_that_block(self):
        """Limit blocking states to failures."""
        assert "sent" not in FAILURE_STATUSES
        assert "buffered" not in FAILURE_STATUSES
        assert "dropped" in FAILURE_STATUSES


class TestSummarizeTrace:
    """Check frame annotations and per-device totals."""

    def test_empty_trace(self):
        """Summarize a capture without frames."""
        result = summarize_trace([])
        assert result["frames"] == 0
        assert result["clean"]
        assert result["failures"] == []

    def test_real_ping_pair_is_clean(self):
        """Un ARP + un ICMP en buffer es el arranque normal de un ping, no un fallo."""
        result = summarize_trace(
            [
                dict(ICMP_BUFFERED),
                _frame(traffic_type="ARP", destination="Broadcast", sent=True),
            ]
        )
        assert result["clean"]
        assert result["frames"] == 2
        assert result["by_status"] == {"buffered": 1, "sent": 1}

    def test_status_is_written_back_onto_each_frame(self):
        """Annotate every frame with its status."""
        frames = [_frame(sent=True)]
        summarize_trace(frames)
        assert frames[0]["status"] == "sent"

    def test_counts_group_by_device(self):
        """Group frame counts by device."""
        result = summarize_trace(
            [
                _frame(device="PC1", sent=True),
                _frame(device="SW1", sent=True),
                _frame(device="SW1", dropped=True),
            ]
        )
        assert result["by_device"] == {"PC1": 1, "SW1": 2}

    def test_failure_carries_the_last_decision_as_the_reason(self):
        """La última decisión es la que explica el desenlace."""
        result = summarize_trace(
            [
                _frame(
                    dropped=True,
                    device="R1",
                    decisions=[
                        {
                            "layer": 3,
                            "inbound": True,
                            "description": "The device receives the frame.",
                        },
                        {
                            "layer": 3,
                            "inbound": False,
                            "description": "The routing table has no matching route. The device drops the packet.",
                        },
                    ],
                )
            ]
        )
        assert not result["clean"]
        failure = result["failures"][0]
        assert failure["device"] == "R1"
        assert failure["status"] == "dropped"
        assert "no matching route" in failure["reason"]

    def test_failure_without_decisions_does_not_crash(self):
        """Handle a failed frame without routing decisions."""
        result = summarize_trace([_frame(dropped=True, decisions=[])])
        assert result["failures"][0]["reason"] == ""

    def test_missing_device_is_tolerated(self):
        """Handle a frame without a device name."""
        result = summarize_trace([{"dropped": True}])
        assert result["by_device"] == {"?": 1}


class TestSimulationReaders:
    """Guards sobre el JS, que ahora vive debajo de la fachada.

    Estos guards nacieron leyendo `tool_registry.py`, donde el JS estaba
    inlineado dentro de closures de `register_tools`. Desde que el runtime
    gobernado de diagnostico lee las mismas primitivas, las definiciones se
    unificaron en `simulation_trace_runtime`: mantenerlas duplicadas era la
    unica forma de que la tool publica y el runtime divergieran en silencio.
    Se sigue verificando por texto porque lo que se fija es el JS, no el valor
    de retorno de una llamada a Packet Tracer que aca no existe.
    """

    def _src(self) -> str:
        return Path(
            "src/packet_tracer_mcp/infrastructure/execution/simulation_trace_runtime.py"
        ).read_text(encoding="utf-8")

    def _facade_src(self) -> str:
        return Path("src/packet_tracer_mcp/adapters/mcp/simulation_tools.py").read_text(
            encoding="utf-8"
        )

    def test_uses_pts_misspelled_decision_getter(self):
        """PT expone `getFrameDecsionAt`, con el typo. Corregirlo rompe la lectura."""
        assert "getFrameDecsionAt(__j)" in self._src()

    def test_out_port_access_is_guarded_by_count(self):
        """getOutPort(0) lanza cuando el frame está en buffer y no tiene salida."""
        src = self._src()
        assert "__f.getOutPortCount() > 0" in src

    def test_decisions_are_read_as_properties_not_methods(self):
        """FrameDecsion expone description/osiLayer/osiIn como propiedades."""
        src = self._src()
        assert "__d.osiLayer" in src
        assert "__d.description" in src

    def test_step_refuses_to_act_in_realtime(self):
        """Require simulation mode before stepping."""
        assert "if (!__s.isSimulationMode())" in self._src()

    def test_step_action_is_validated_before_reaching_js(self):
        """`action` no se interpola: se mapea a una llamada de una lista cerrada."""
        assert 'if act not in ("forward", "back", "reset")' in self._facade_src()
        # La misma lista cerrada, del lado del runtime gobernado.
        assert "call = _STEP_CALLS[action]" in self._src()
