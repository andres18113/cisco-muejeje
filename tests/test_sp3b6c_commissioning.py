"""An isolated commissioning host cannot alter the default tool catalog."""

import inspect

from packet_tracer_mcp.adapters.mcp.mail_operator import OperatorMail
from packet_tracer_mcp.adapters.mcp.mail_tools import register_mail_tools
from packet_tracer_mcp.infrastructure.catalog.mail_capabilities import (
    MailCapabilities,
    mail_capabilities,
)


def test_operator_admission_is_fixed_by_composition():
    """A tool, environment or external credential cannot supply a catalog."""
    assert not {"admit", "trial", "commission", "catalog", "qualify"}.intersection(
        inspect.signature(OperatorMail).parameters.keys()
        | inspect.signature(register_mail_tools).parameters.keys()
    )
    for channel in ("http", "file", ""):
        assert OperatorMail._admission("9.0.1.0858", channel) == mail_capabilities(
            "9.0.1.0858", channel
        )
        assert OperatorMail._admission("other", channel) == MailCapabilities()
