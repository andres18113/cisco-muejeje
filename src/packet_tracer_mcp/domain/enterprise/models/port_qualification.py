"""Represent one observed port inventory and the cleanup evidence of its qualification."""

from __future__ import annotations

from dataclasses import dataclass

from .physical_deployment import PhysicalWorkspaceObservation
from .port_inventory import BackendVerifiedPortInventory


def module_state_token(module: str, slot: str) -> str:
    """Encode an exact module and slot using the measured inventory spelling."""
    return f"{module.strip()}@{slot.strip()}"


@dataclass(frozen=True)
class PortInventoryTarget:
    """Un par (modelo, estado de modulo) a medir. `slot` vacio = sin modulo."""

    model: str
    module: str = ""
    slot: str = ""

    @property
    def module_state(self) -> tuple[str, ...]:
        """Return the requested module and slot as one state token."""
        if not self.module:
            return ()
        return (module_state_token(self.module, self.slot),)

    @property
    def label(self) -> str:
        """Render the exact model and optional module state."""
        state = ", ".join(self.module_state)
        return f"{self.model}[{state}]" if state else self.model


@dataclass(frozen=True)
class PortInventoryMeasurement:
    """Lo que la relectura observo para un objetivo, y nada mas."""

    target: PortInventoryTarget
    observed: bool
    interfaces_observed: bool
    observed_model: str = ""
    ports: tuple[str, ...] = ()
    module_applied: bool | None = None
    message: str = ""

    @property
    def usable(self) -> bool:
        """Si esta medicion puede convertirse en evidencia pinchable.

        Exige las tres cosas por separado: que el device se releyera, que la
        lectura de interfaces cerrara, y -- cuando el objetivo declara modulo --
        que la insercion se haya aplicado de verdad.
        """
        if not (
            self.observed
            and self.interfaces_observed
            and self.observed_model == self.target.model
            and self.ports
        ):
            return False
        return self.module_applied is not False

    def as_evidence(
        self, *, backend: str, backend_version: str, source: str
    ) -> BackendVerifiedPortInventory | None:
        """El inventario tipado, o None si la medicion no lo sostiene."""
        if not self.usable:
            return None
        return BackendVerifiedPortInventory(
            model=self.target.model,
            backend=backend,
            backend_version=backend_version,
            installed_modules=list(self.target.module_state),
            ports=list(self.ports),
            source=source,
        )


@dataclass(frozen=True)
class PortInventoryQualificationResult:
    """Retain measurements, owned cleanup and baseline restoration."""

    measurements: tuple[PortInventoryMeasurement, ...] = ()
    baseline_inventory: PhysicalWorkspaceObservation | None = None
    final_inventory: PhysicalWorkspaceObservation | None = None
    restored: bool | None = None
    removed: tuple[str, ...] = ()
    errors: tuple[str, ...] = ()

    @property
    def usable_measurements(self) -> tuple[PortInventoryMeasurement, ...]:
        """Return only measurements that can support a catalog review."""
        return tuple(item for item in self.measurements if item.usable)
