"""Read-only admission of one paired public setup for private mail trials.

The caller supplies the independently authorized source and receipt. A positive
answer binds the setup only. It grants no permission to dispatch or read mail.
"""

import hashlib
import re
from dataclasses import replace

from packet_tracer_mcp.adapters.cli.sp3a_fixtures import Sp3aFixture, sp3a_fixture
from packet_tracer_mcp.application.use_cases.mail_setup import (
    mail_setup_episode,
    paired_mail_setup,
)
from packet_tracer_mcp.application.use_cases.prepare_server_pt_commissioning import (
    SERVER_PT_BUILD,
)
from packet_tracer_mcp.domain.enterprise.models.deployment import (
    DeploymentManifest,
    deployment_manifest_semantic_hash,
)
from packet_tracer_mcp.domain.enterprise.models.mail_authorization import (
    AccountGrant,
    MailRequest,
)
from packet_tracer_mcp.domain.enterprise.models.service_plan import ConfigureEmailClient
from packet_tracer_mcp.domain.enterprise.models.service_run_record import (
    SourceTreeIdentity,
)
from packet_tracer_mcp.infrastructure.catalog.service_capabilities import (
    capability_snapshot_hash,
)
from packet_tracer_mcp.infrastructure.persistence.service_run_record_store import (
    ServiceRunRecordStore,
)


def _devices(manifest: DeploymentManifest) -> list[tuple[str, str, str]]:
    return sorted(
        (b.semantic_device_id, b.deployed_name, b.model) for b in manifest.bindings
    )


def verify_mail_setup(
    store: ServiceRunRecordStore,
    fixture: Sp3aFixture,
    manifest: DeploymentManifest,
    *,
    run_id: str,
    record_sha256: str,
    source_sha: str,
    source_tree: str,
) -> bool:
    """Reconstruct the exact selected contract and verify the pinned public receipt."""
    try:
        scope = re.fullmatch(
            r"qualification/([a-z0-9][a-z0-9-]{0,63})", manifest.deployment_id
        )
        env = manifest.environment_fingerprint
        if not (
            scope
            and (not scope[1].startswith("sp3c-a1-") or fixture.private_a1 is True)
            and re.fullmatch("[0-9a-f]{64}", record_sha256)
            and all(
                re.fullmatch("[0-9a-f]{40}", value)
                for value in (source_sha, source_tree)
            )
            and env.backend == manifest.backend == "packet_tracer"
            and env.backend_version == manifest.backend_version == SERVER_PT_BUILD
            and env.bridge_transport == "http"
            and env.runtime_mode == "logical-workspace"
            and deployment_manifest_semantic_hash(manifest) == manifest.semantic_hash
        ):
            return False
        pair = fixture.private_routed_pair
        episode = mail_setup_episode(scope[1], pair)
        expected = sp3a_fixture(
            episode,
            SERVER_PT_BUILD,
            scope[1],
            private_a1=fixture.private_a1,
            private_routed_pair=pair,
        )
        # Fixture timestamps vary per composition. The deployed manifest is
        # separately pinned by its own hash and the exact public receipt.
        planned = fixture.manifest.model_copy(
            update={"created_at": expected.manifest.created_at}
        )
        if not (
            replace(fixture, manifest=planned) == expected
            and _devices(manifest) == _devices(expected.manifest)
            and manifest.physical_topology_hash
            == expected.manifest.physical_topology_hash
        ):
            return False
        record, _, digest = store.load_evidence(manifest.deployment_id, run_id)
        return (
            digest == record_sha256
            and record.run_id == run_id
            and record.run_label == scope[1].upper()
            and record.source_tree
            == SourceTreeIdentity(sha=source_sha, tree=source_tree, dirty=False)
            and record.packet_tracer_version == SERVER_PT_BUILD
            and record.transport == "http"
            and paired_mail_setup(
                record,
                expected,
                manifest,
                catalog_hash=capability_snapshot_hash(expected.service_capabilities),
                private_routed_pair=pair,
            )
        )
    except Exception:
        # Provider and validation diagnostics may contain sensitive material.
        return False


def mail_clients(
    fixture: Sp3aFixture, request: MailRequest
) -> tuple[ConfigureEmailClient, ConfigureEmailClient]:
    """Resolve the single approved pair without accepting caller-supplied addresses."""
    clients = [
        a for a in fixture.service_plan.actions if isinstance(a, ConfigureEmailClient)
    ]
    by_id = {a.host_device_id: a for a in clients}
    pair = fixture.private_routed_pair
    scope = fixture.manifest.deployment_id.removeprefix("qualification/")
    episode = mail_setup_episode(scope, pair)
    expected_count = (2, 6, 9)[episode - 1]
    if type(request) is MailRequest and len(clients) == len(by_id) == expected_count:
        sender = by_id.get(request.sender_device_id)
        recipient = by_id.get(request.recipient_device_id)
        if (
            sender
            and recipient
            and sender != recipient
            and sender.smtp_server == recipient.smtp_server
            and (
                pair is None
                or (
                    not fixture.private_a1
                    and request.deployment_id == fixture.manifest.deployment_id
                    and request.mode == "dispatch_and_observe"
                    and (sender.username, recipient.username) == pair
                    and sender.smtp_server
                    == sender.pop3_server
                    == recipient.pop3_server
                )
            )
        ):
            return sender, recipient
    raise ValueError("Invalid mail pair")


def account_binding(
    sender: ConfigureEmailClient, recipient: ConfigureEmailClient
) -> tuple[str, str, str]:
    """Derive the physical sender and both account pins from setup."""
    return (
        sender.host_device_name,
        hashlib.sha256(sender.mail_id.encode()).hexdigest(),
        hashlib.sha256(recipient.mail_id.encode()).hexdigest(),
    )


def verify_mail_grant(
    grant: AccountGrant,
    store: ServiceRunRecordStore,
    fixture: Sp3aFixture,
    manifest: DeploymentManifest,
    *,
    source_sha: str,
    source_tree: str,
    session_digest: str,
) -> bool:
    """Bind account permissions to the two exact clients on the owned session.

    The host must independently observe the current session and source.
    This checks the setup and membership only, never a mail password.
    """
    try:
        if not (
            type(grant) is AccountGrant
            and grant.valid()
            and grant.session == session_digest
            and grant.manifest == manifest.semantic_hash
            and grant.request.deployment_id == manifest.deployment_id
            and verify_mail_setup(
                store,
                fixture,
                manifest,
                run_id=grant.request.configuration_run_id,
                record_sha256=grant.record,
                source_sha=source_sha,
                source_tree=source_tree,
            )
        ):
            return False
        return account_binding(*mail_clients(fixture, grant.request)) == (
            grant.sender_name,
            grant.sender_account,
            grant.recipient_account,
        )
    except Exception:
        return False
