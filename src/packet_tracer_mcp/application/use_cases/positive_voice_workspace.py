"""Own one disposable voice topology, its original mode and teardown evidence."""

from __future__ import annotations

from dataclasses import dataclass, field

from ...domain.enterprise.models.execution import MutationDisposition
from ...domain.enterprise.models.physical_deployment import (
    PhysicalWorkspaceObservation,
    physical_workspace_restoration_matches,
)
from ...domain.models.plans import DevicePlan, LinkPlan
from .positive_voice_dispatch import mutation_applied
from .positive_voice_ports import VoiceModeRuntime, VoicePhysicalRuntime


def _observed_mode(reading: object) -> bool | None:
    """Keep Realtime distinct from the fallback on an unreadable response."""
    if getattr(reading, "observed", None) is not True:
        return None
    value = getattr(reading, "simulation_mode", None)
    return value if isinstance(value, bool) else None


@dataclass(frozen=True)
class VoiceRestoration:
    """Report acknowledgements separately from the final workspace reading."""

    removed: tuple[str, ...]
    final_inventory: PhysicalWorkspaceObservation | None
    workspace_restored: bool
    mode_restored: bool


@dataclass
class VoiceWorkspace:
    """Reserve ownership before dispatch and retire only this run's attempts."""

    physical: VoicePhysicalRuntime
    mode: VoiceModeRuntime
    baseline: PhysicalWorkspaceObservation
    owned_links: list[str] = field(default_factory=list, init=False)
    _devices: list[DevicePlan] = field(default_factory=list, init=False)
    _original: bool | None = field(default=None, init=False)

    def capture_mode(self, errors: list[str]) -> None:
        """Never infer the original mode from its default value."""
        try:
            reading = self.mode.read_simulation_state()
        except Exception as exc:
            errors.append(f"simulation_state_unreadable: {exc}")
            return
        self._original = _observed_mode(reading)
        if self._original is None:
            errors.append("simulation_state_unobserved")

    def realtime(self, errors: list[str], label: str) -> bool:
        """Confirm Realtime from one authoritative mode observation."""
        try:
            reading = self.mode.read_simulation_state()
        except Exception as exc:
            errors.append(f"realtime_unreadable_{label}: {exc}")
            return False
        current = _observed_mode(reading)
        if current is None:
            errors.append(f"realtime_unobserved_{label}")
        return current is False

    def create(self, device: DevicePlan, errors: list[str]) -> bool:
        """Own the reserved device even if its creation reply is lost."""
        self._devices.append(device)
        try:
            outcome = self.physical.ensure_device(device)
        except Exception as exc:
            errors.append(f"device_create_raised:{device.name}: {exc}")
            return False
        if not mutation_applied(outcome):
            message = getattr(outcome, "message", "")
            errors.append(f"device_not_created:{device.name}: {message}")
            return False
        return True

    def link(self, link: LinkPlan, errors: list[str]) -> bool:
        """Journal the link before submitting it to the physical runtime."""
        self.owned_links.append(
            f"{link.device_a}:{link.port_a}->{link.device_b}:{link.port_b}"
        )
        try:
            outcome = self.physical.ensure_link(link)
        except Exception as exc:
            errors.append(f"link_raised:{link.device_a}->{link.device_b}: {exc}")
            return False
        if not mutation_applied(outcome):
            message = getattr(outcome, "message", "")
            errors.append(f"link_failed:{link.device_a}->{link.device_b}: {message}")
            return False
        return True

    def _restore_mode(self, errors: list[str], *, publishing: bool) -> bool:
        if self._original is None:
            return False
        try:
            reply = self.mode.set_simulation_mode(self._original)
            if reply is None:
                if not publishing:
                    return False
                # Command-only implementations need one independent readback.
                matched = (
                    _observed_mode(self.mode.read_simulation_state()) is self._original
                )
            else:
                matched = (
                    getattr(reply, "observed", None) is True
                    and getattr(reply, "after", None) is self._original
                )
        except Exception as exc:
            errors.append(f"mode_restore_failed: {exc}")
            return False
        if not matched:
            errors.append("mode_restore_unconfirmed")
        return matched

    def release(self, errors: list[str], *, publishing: bool) -> VoiceRestoration:
        """Try each owned removal once, inspect the workspace, then propagate a stop."""
        removed: list[str] = []
        interrupted: KeyboardInterrupt | None = None
        final = None
        restored = False
        try:
            mode_restored = self._restore_mode(errors, publishing=publishing)
        finally:
            for device in reversed(self._devices):
                try:
                    result = self.physical.remove_device(device)
                    if result.applied is True:
                        removed.append(device.name)
                    elif result.disposition is not MutationDisposition.NO_OP:
                        errors.append(f"cleanup_failed:{device.name}: {result.message}")
                except KeyboardInterrupt as stop:
                    # Its effect is uncertain. Continue with the next owned target.
                    if interrupted is None:
                        interrupted = stop
                except Exception as exc:
                    errors.append(f"cleanup_failed:{device.name}: {exc}")
            try:
                final = self.physical.observe_workspace()
                restored = physical_workspace_restoration_matches(self.baseline, final)
            except Exception as exc:
                errors.append(f"final_inventory_failed: {exc}")
        if interrupted is not None:
            raise interrupted
        return VoiceRestoration(tuple(removed), final, restored, mode_restored)
