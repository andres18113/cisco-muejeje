"""Require separately issued authority for the A1 name-configuration trial."""

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import Enum, auto
from hashlib import sha256
from ipaddress import ip_address
from threading import Lock

from ...domain.enterprise.models.deployment import (
    DeploymentManifest,
    deployment_manifest_semantic_hash,
)
from ...domain.enterprise.models.intent import EnterpriseIntent
from ...domain.enterprise.models.service_entry import ServiceEffectClosure
from ...domain.enterprise.models.service_plan import (
    ConfigureEmailClient,
    SendMailMessage,
    ServicePlan,
)
from ...domain.enterprise.models.service_run_record import SourceTreeIdentity
from ...domain.enterprise.services.named_mail_setup import named_scope
from ...domain.enterprise.services.service_compiler import service_plan_semantic_hash


class _Step(Enum):
    ISSUED = auto()
    CLAIMED = auto()
    CHECKING = auto()
    ADMITTED = auto()
    SPENT = auto()


class _Use:
    """Serialize decisions on the one issued permit, including shallow aliases."""

    def __init__(self) -> None:
        self._step = _Step.ISSUED
        self._lock = Lock()

    def advance(self, expected: _Step, target: _Step) -> bool:
        with self._lock:
            if self._step is not expected:
                return False
            self._step = target
            return True


@dataclass(frozen=True)
class NamedSetupPermit:
    """An independent issuer must supply the previously reviewed scope and digest."""

    scope: str
    digest: str
    # Defense against accidental in-process reuse. The issuer still owns
    # the durable reservation and recovery across process boundaries.
    _use: _Use = field(default_factory=_Use, kw_only=True, repr=False, compare=False)


def _uses_names(plan: ServicePlan) -> bool:
    for item in plan.actions:
        if isinstance(item, (ConfigureEmailClient, SendMailMessage)):
            try:
                ip_address(item.smtp_server)
                if isinstance(item, ConfigureEmailClient):
                    ip_address(item.pop3_server)
            except ValueError:
                return True
    return False


def _deployment_pin(manifest: DeploymentManifest) -> str:
    # The ordinary semantic hash deliberately omits the live runtime IDs.
    data = manifest.model_dump(mode="json", exclude={"created_at"})
    return sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def named_setup_permit(
    intent: EnterpriseIntent,
    plan: ServicePlan,
    manifest: DeploymentManifest,
    source: SourceTreeIdentity,
    label: str,
) -> NamedSetupPermit:
    """Compute a comparison value. The caller cannot authorize itself with this value."""
    scope = named_scope([item for site in intent.sites for item in site.services])
    environment = manifest.environment_fingerprint
    if not (
        scope
        and label == scope.upper()
        and manifest.deployment_id == "qualification/" + scope
        and manifest.backend == environment.backend == "packet_tracer"
        and manifest.backend_version == environment.backend_version == "9.0.1.0858"
        and environment.bridge_transport == "http"
        and environment.runtime_mode == "logical-workspace"
        and manifest.semantic_hash == deployment_manifest_semantic_hash(manifest)
        and plan.source_topology_hash == manifest.physical_topology_hash
        and plan.semantic_hash == service_plan_semantic_hash(plan)
        and source.dirty is False
        and re.fullmatch("[0-9a-f]{40}", source.sha)
        and re.fullmatch("[0-9a-f]{40}", source.tree)
        and _uses_names(plan)
        and not any(isinstance(a, SendMailMessage) for a in plan.actions)
    ):
        raise ValueError("Invalid named configuration boundary.")
    payload = [
        "sp3-named-setup-v1",
        label,
        manifest.deployment_id,
        _deployment_pin(manifest),
        source.sha,
        source.tree,
        intent.model_dump(mode="json"),
        plan.semantic_hash,
    ]
    return NamedSetupPermit(
        scope, sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    )


@dataclass(frozen=True)
class _NamedSetupExecution:
    """Internal single-use handoff after private admission, never a public tool input."""

    deployment_id: str
    deployment_pin: str
    service_hash: str
    _permit: NamedSetupPermit

    def matches(self, plan: ServicePlan, manifest: DeploymentManifest) -> bool:
        """Confirm the original, unmodified manifest and complete service plan."""
        return (
            type(self._permit) is NamedSetupPermit
            and manifest.deployment_id == self.deployment_id
            and self.deployment_pin == _deployment_pin(manifest)
            and plan.semantic_hash
            == self.service_hash
            == service_plan_semantic_hash(plan)
        )

    def admit_closure(
        self,
        closure: ServiceEffectClosure,
        answer: object,
        plan: ServicePlan,
        manifest: DeploymentManifest,
    ) -> str:
        """Accept only an explicit empty string for this exact A11 closure."""
        refusal = "Private named setup closure refused."
        if not self._permit._use.advance(_Step.CLAIMED, _Step.CHECKING):
            return refusal
        try:
            accepted = (
                type(answer) is str
                and answer == ""
                and type(closure) is ServiceEffectClosure
                and closure.deployment_id == self.deployment_id
                and closure.manifest_hash == manifest.semantic_hash
                and self.matches(plan, manifest)
                and closure.service_semantic_hash == self.service_hash
                and closure.transport == "http"
            )
        except Exception:
            accepted = False
        target = _Step.ADMITTED if accepted else _Step.SPENT
        if self._permit._use.advance(_Step.CHECKING, target) and accepted:
            return ""
        return refusal


def authorize_named_setup(
    intent: EnterpriseIntent,
    plan: ServicePlan,
    manifest: DeploymentManifest,
    source: SourceTreeIdentity,
    label: str,
    *,
    channel: str,
    reader: Callable[[], NamedSetupPermit | None] | None,
    guarded: bool,
    default_catalogs: bool,
) -> _NamedSetupExecution | None:
    """Reject absent, substituted and failed issuer responses without exposing details."""
    try:
        marked = named_scope([item for site in intent.sites for item in site.services])
        if not marked and reader is None and not _uses_names(plan):
            return None
        if not (
            channel == "http" and guarded and default_catalogs and callable(reader)
        ):
            raise PermissionError()
        expected = named_setup_permit(intent, plan, manifest, source, label)
        issued = reader()
        if (
            type(issued) is NamedSetupPermit
            and type(issued._use) is _Use
            and issued._use.advance(_Step.ISSUED, _Step.CLAIMED)
            and type(issued.digest) is str
            and type(issued.scope) is str
            and issued == expected
        ):
            return _NamedSetupExecution(
                manifest.deployment_id,
                _deployment_pin(manifest),
                plan.semantic_hash,
                issued,
            )
    except Exception:
        pass
    raise PermissionError("Private named setup was not admitted.")


def consume_named_setup(
    execution: _NamedSetupExecution | None,
    plan: ServicePlan,
    manifest: DeploymentManifest | None,
) -> bool:
    """Refuse a copied service plan or issuer pin without A11 admission."""
    if execution is None:
        return not _uses_names(plan)
    return (
        type(execution) is _NamedSetupExecution
        and type(execution._permit) is NamedSetupPermit
        and execution._permit._use.advance(_Step.ADMITTED, _Step.SPENT)
        and manifest is not None
        and execution.matches(plan, manifest)
    )
