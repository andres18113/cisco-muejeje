"""Construct a separate A1 request before compilation, without issuing a grant."""

from packet_tracer_mcp.domain.enterprise.models.intent import EnterpriseIntent
from packet_tracer_mcp.domain.enterprise.services.named_mail_setup import (
    named_requirements,
)

from .sp3a_fixtures import _topology_intent


def named_a1_intent(scope: str) -> EnterpriseIntent:
    """Return the full DNS, SMTP and POP3 intent for a private name trial."""
    services = named_requirements(scope)
    payload = _topology_intent(1, scope)
    payload["sites"][0]["services"] = services
    return EnterpriseIntent.model_validate(payload)
