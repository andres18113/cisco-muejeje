"""The cheap per-operation process check gives the verdict of the full one.

Each case changes one process state and asks both readers. The full reading is
the oracle; the continuous reader may only be faster.
"""

from __future__ import annotations

import pytest
from test_receiver_continuity import HELPER, PRIMARY, FakeProcessApi

from packet_tracer_mcp.domain.enterprise.models.service_qualification import (
    diagnostic_lifecycle_continuity,
)
from packet_tracer_mcp.infrastructure.execution.cp_scale_live_preflight import (
    CPScaleProcessObservation,
    CPScaleProcessRecord,
)
from packet_tracer_mcp.infrastructure.execution.receiver_continuity import (
    ProcessTableRow,
)
from packet_tracer_mcp.infrastructure.execution.service_qualification_lifecycle import (
    ContinuousDiagnosticLifecycleReader,
    PacketTracerDiagnosticLifecycleReader,
)

FAR = float("inf")


class Machine:
    """One process state read by both the native and the PowerShell fakes."""

    def __init__(self) -> None:
        """Start with one primary and its progress helper."""
        self.api = FakeProcessApi()
        self.full_reads = 0

    @property
    def primaries(self) -> list[ProcessTableRow]:
        """List the processes a full reading counts as receivers."""
        return [
            row
            for row in self.api.rows
            if row.image_name == "PacketTracer.exe" and row.parent_pid != PRIMARY
        ]

    def full(self, directory) -> PacketTracerDiagnosticLifecycleReader:
        """Compose the authoritative reader over this state."""
        machine = self

        class Processes:
            def read(self, *, timeout_seconds=None):
                machine.full_reads += 1
                return CPScaleProcessObservation(
                    processes=tuple(
                        CPScaleProcessRecord(
                            pid=row.pid,
                            name="PacketTracer",
                            main_window_handle=1,
                            product_version="9.0.1.0858",
                            file_version="9.0.1.0858",
                            executable_path=machine.api.path,
                        )
                        for row in machine.primaries
                    )
                )

        class Incarnation:
            def read(self, pid, *, timeout_seconds=None):
                return f"created-{machine.api.created}"

        return PacketTracerDiagnosticLifecycleReader(
            process_reader=Processes(),
            incarnation_reader=Incarnation(),
            mailbox_dir=directory,
        )


@pytest.fixture
def machine() -> Machine:
    """Provide one healthy process state."""
    return Machine()


def _reader(machine: Machine, directory) -> ContinuousDiagnosticLifecycleReader:
    return ContinuousDiagnosticLifecycleReader(
        machine.full(directory), api=lambda: machine.api
    )


def test_an_unchanged_process_costs_two_full_readings_however_long_the_run(
    machine, tmp_path
):
    """A long run must not pay one PowerShell launch per operation."""
    reader = _reader(machine, tmp_path)
    observed = [reader.read(FAR) for _ in range(50)]

    assert len(set(observed)) == 1
    assert observed[0] == machine.full(tmp_path).read(FAR)
    assert machine.full_reads == 3  # admission, confirmation, and this oracle


def _exit(api):
    api.rows = [row for row in api.rows if row.pid not in (PRIMARY, HELPER)]
    api.exited_state = True


def _second_primary(api):
    api.rows = [*api.rows, ProcessTableRow(9000, 1, "PacketTracer.exe")]


def _replaced_with_the_same_pid(api):
    api.created = 9999


def _moved(api):
    api.path = r"D:\other\PacketTracer.exe"


def _helper_left(api):
    api.rows = [row for row in api.rows if row.pid != HELPER]


def _helper_replaced(api):
    _helper_left(api)
    api.rows = [*api.rows, ProcessTableRow(6000, PRIMARY, "PacketTracer.exe")]


def _table_unreadable(api):
    api.table_readable = False


@pytest.mark.parametrize(
    ("change", "accepted"),
    [
        (_helper_left, True),
        (_helper_replaced, True),
        (_table_unreadable, True),
        (_exit, False),
        (_second_primary, False),
        (_replaced_with_the_same_pid, False),
        (_moved, False),
    ],
)
@pytest.mark.parametrize("bound", [False, True])
def test_every_change_gets_the_verdict_of_a_full_reading(
    machine, tmp_path, change, accepted, bound
):
    """Accepted and refused states match the previous reader."""
    reader = _reader(machine, tmp_path)
    admitted = reader.read(FAR)
    if bound:
        assert reader.read(FAR) == admitted
    change(machine.api)

    for _ in range(6):
        observed = reader.read(FAR)
        full = machine.full(tmp_path).read(FAR)
        assert diagnostic_lifecycle_continuity(admitted, observed) == (
            diagnostic_lifecycle_continuity(admitted, full)
        )
        assert (not diagnostic_lifecycle_continuity(admitted, observed)) is accepted


def test_the_mailbox_is_read_again_every_time(machine, tmp_path):
    """Finalization decides drainage from this reading."""
    reader = _reader(machine, tmp_path)
    reader.read(FAR)
    assert reader.read(FAR).mailbox_entries == ()
    pending = tmp_path / "res_1.txt.claimed"
    pending.write_text("late", encoding="utf-8")
    assert reader.read(FAR).mailbox_entries == ("res_1.txt.claimed",)
    pending.unlink()
    assert reader.read(FAR).mailbox_entries == ()


def test_a_binding_that_is_always_declined_stops_being_attempted(machine, tmp_path):
    """Without a handle every reading is a full one, as before this reader."""
    machine.api.open_refused = True
    reader = _reader(machine, tmp_path)
    clean = [reader.read(FAR) for _ in range(20)]

    assert not any(item.error for item in clean)
    assert machine.full_reads == 20
    assert reader.declined == "primary_handle_refused"


def test_a_restarted_helper_costs_two_full_readings_each_time(machine, tmp_path):
    """Packet Tracer may restart its helper often in a long run."""
    reader = _reader(machine, tmp_path)
    for _ in range(3):
        reader.read(FAR)
    for restart in range(6):
        _helper_left(machine.api)
        machine.api.rows = [
            row for row in machine.api.rows if not 7000 <= row.pid < 8000
        ] + [ProcessTableRow(7000 + restart, PRIMARY, "PacketTracer.exe")]
        before = machine.full_reads
        assert not any(reader.read(FAR).error for _ in range(20))
        assert machine.full_reads - before == 2


def test_no_native_api_means_full_readings(machine, tmp_path):
    """A host without the Win32 reads keeps the previous behavior."""
    reader = ContinuousDiagnosticLifecycleReader(
        machine.full(tmp_path), api=lambda: None
    )
    assert reader.read(FAR) == reader.read(None)
    assert machine.full_reads == 2
    assert reader.declined == "process_api_unavailable"


def test_an_expired_deadline_is_refused_by_both_paths(machine, tmp_path):
    """The cheap path may not outlive the phase."""
    reader = _reader(machine, tmp_path)
    reader.read(FAR)
    reader.read(FAR)
    assert reader.read(0.0).error.startswith("local_observation_deadline_exhausted")


def test_close_releases_every_handle(machine, tmp_path):
    """Both the primary and the helper are held."""
    reader = _reader(machine, tmp_path)
    reader.read(FAR)
    reader.read(FAR)
    reader.close()
    assert machine.api.closed == 2
