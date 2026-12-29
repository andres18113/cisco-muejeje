"""Read-only admission of one paired public setup for private mail trials.

The caller supplies the independently authorized source and receipt. A positive
answer binds the setup only. It grants no permission to dispatch or read mail.
"""

from packet_tracer_mcp.adapters.cli.sp3a_fixtures import Sp3aFixture, sp3a_fixture
from packet_tracer_mcp.application.use_cases import mail_setup
from packet_tracer_mcp.application.use_cases.prepare_server_pt_commissioning import (
    SERVER_PT_BUILD,
)
from packet_tracer_mcp.domain.enterprise.models.deployment import (
    DeploymentManifest,
)
from packet_tracer_mcp.domain.enterprise.models.mail_authorization import (
    AccountGrant,
    MailRequest,
)
from packet_tracer_mcp.domain.enterprise.models.service_plan import ConfigureEmailClient
from packet_tracer_mcp.infrastructure.catalog.service_capabilities import (
    capability_snapshot_hash,
)
from packet_tracer_mcp.infrastructure.persistence.service_run_record_store import (
    ServiceRunRecordStore,
)


def _authority(store: ServiceRunRecordStore) -> mail_setup.MailSetupAuthority:
    return mail_setup.MailSetupAuthority(
        rebuild=lambda episode, scope, private_a1, pair: sp3a_fixture(
            episode,
            SERVER_PT_BUILD,
            scope,
            private_a1=private_a1,
            private_routed_pair=pair,
        ),
        read_setup=lambda deployment, run: store.load_evidence(deployment, run),
        catalog_hash=capability_snapshot_hash,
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
    return _authority(store).verify_setup(
        fixture,
        manifest,
        run_id=run_id,
        record_sha256=record_sha256,
        source_sha=source_sha,
        source_tree=source_tree,
    )


def mail_clients(
    fixture: Sp3aFixture, request: MailRequest
) -> tuple[ConfigureEmailClient, ConfigureEmailClient]:
    """Resolve the single approved pair without accepting caller-supplied addresses."""
    return mail_setup.mail_clients(fixture, request)


def account_binding(
    sender: ConfigureEmailClient, recipient: ConfigureEmailClient
) -> tuple[str, str, str]:
    """Derive the physical sender and both account pins from setup."""
    return mail_setup.account_binding(sender, recipient)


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
    return _authority(store).verify_grant(
        grant,
        fixture,
        manifest,
        source_sha=source_sha,
        source_tree=source_tree,
        session_digest=session_digest,
    )
