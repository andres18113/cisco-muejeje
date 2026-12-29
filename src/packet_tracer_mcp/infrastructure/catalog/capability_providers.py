"""Fuentes de evidencia versionables; runtime/probe se implementarán en E3.5."""

from __future__ import annotations

from collections.abc import Iterable

from ...application.ports.enterprise_catalog import CapabilitySnapshotReader
from ...domain.enterprise.models.capabilities import (
    CapabilityEvidence,
    CapabilityStatus,
    EvidenceSource,
)
from ...domain.enterprise.services.poe_claims import (
    poe_claim_has_delivery_basis,
)


class StaticVerifiedCapabilityProvider:
    """Provider inmutable para overrides comprobados, vacío por defecto en E3."""

    def __init__(
        self, evidence_by_model: dict[str, list[CapabilityEvidence]] | None = None
    ) -> None:
        """Index verified evidence by model."""
        self._evidence_by_model = evidence_by_model or {}

    def evidence_for(
        self, model: str, packet_tracer_version: str | None = None
    ) -> Iterable[CapabilityEvidence]:
        """Return the fixed records for the requested model."""
        return tuple(self._evidence_by_model.get(model, ()))


class RuntimeCapabilityProvider:
    """Expone hechos runtime sólo cuando la versión de PT coincide exactamente."""

    def __init__(
        self, store: CapabilitySnapshotReader, packet_tracer_version: str | None = None
    ) -> None:
        """Bind the source of runtime observations and the optional build."""
        self._store = store
        self._packet_tracer_version = packet_tracer_version

    def evidence_for(
        self, model: str, packet_tracer_version: str | None = None
    ) -> Iterable[CapabilityEvidence]:
        """Read only runtime observations for the requested model."""
        version = packet_tracer_version or self._packet_tracer_version
        return tuple(
            _snapshot_evidence(
                self._store.list_runtime(version),
                model,
                EvidenceSource.PACKET_TRACER_RUNTIME,
            )
        )


class ProbeCapabilityProvider:
    """Expone sólo resultados de probes controlados verificables y versionados."""

    def __init__(
        self, store: CapabilitySnapshotReader, packet_tracer_version: str | None = None
    ) -> None:
        """Bind the probe source and optional build."""
        self._store = store
        self._packet_tracer_version = packet_tracer_version

    def evidence_for(
        self, model: str, packet_tracer_version: str | None = None
    ) -> Iterable[CapabilityEvidence]:
        """Collect controlled probe evidence for the selected build."""
        version = packet_tracer_version or self._packet_tracer_version
        return tuple(
            _snapshot_evidence(
                self._store.list_runtime(version),
                model,
                EvidenceSource.CONTROLLED_PROBE,
            )
        )


class ManualVerificationCapabilityProvider:
    """Expose governed manual results without relabelling their provenance."""

    def __init__(
        self,
        store: CapabilitySnapshotReader,
        packet_tracer_version: str | None = None,
    ) -> None:
        """Bind the source of manual verification records."""
        self._store = store
        self._packet_tracer_version = packet_tracer_version

    def evidence_for(
        self,
        model: str,
        packet_tracer_version: str | None = None,
    ) -> Iterable[CapabilityEvidence]:
        """Select manual evidence for the requested model and build."""
        version = packet_tracer_version or self._packet_tracer_version
        return tuple(
            _snapshot_evidence(
                self._store.list_runtime(version),
                model,
                EvidenceSource.MANUAL_VERIFICATION,
            )
        )


class VerifiedCapabilityProvider:
    """Expose the store's reviewed namespace without changing provenance."""

    def __init__(
        self,
        store: CapabilitySnapshotReader,
        packet_tracer_version: str | None = None,
    ) -> None:
        """Bind the reviewed snapshot source and optional build."""
        self._store = store
        self._packet_tracer_version = packet_tracer_version

    def evidence_for(
        self,
        model: str,
        packet_tracer_version: str | None = None,
    ) -> Iterable[CapabilityEvidence]:
        """Project the reviewed observations with their original provenance."""
        version = packet_tracer_version or self._packet_tracer_version
        for snapshot in self._store.list_verified(version):
            for result in snapshot.session.results:
                if result.model != model:
                    continue
                evidence = result.evidence()
                if evidence is not None:
                    yield evidence.model_copy(
                        update={
                            "source_detail": "verified-store:" + evidence.source_detail,
                        }
                    )


def _snapshot_evidence(
    snapshots, model: str, source: EvidenceSource
) -> Iterable[CapabilityEvidence]:
    for snapshot in snapshots:
        for result in snapshot.session.results:
            if result.model != model or result.evidence_source is not source:
                continue
            evidence = result.evidence()
            if evidence is not None:
                if not poe_claim_has_delivery_basis(result):
                    evidence = evidence.model_copy(
                        update={
                            "status": CapabilityStatus.UNKNOWN,
                            "observed_value": None,
                            "notes": (
                                f"{evidence.notes} Claim capped at UNKNOWN: the "
                                "snapshot has no coherent powered-device delivery "
                                "measurement."
                            ).strip(),
                        }
                    )
                yield evidence
