"""Strict argument decoding for the proposed tools, before SDK coercion."""

from dataclasses import fields

from packet_tracer_mcp.domain.enterprise.models.mail_authorization import (
    MailRequest,
    valid_operation,
)

_FIELDS = {
    "pt_request_mail": frozenset(field.name for field in fields(MailRequest)),
    "pt_mail_status": frozenset({"deployment_id", "operation_id"}),
}


def decode_mail_call(
    name: str, arguments: object
) -> MailRequest | tuple[str, str] | None:
    """Return only exact string inputs. Never echo invalid fields or SDK errors.

    A future host must run this on the raw arguments before FastMCP converts
    values or discards extra keys. Decoding conveys no execution authority.
    """
    if (
        type(name) is not str
        or type(arguments) is not dict
        or arguments.keys() != _FIELDS.get(name)
        or not all(
            type(value) is str
            and 0 < len(value) <= 256
            and value.isprintable()
            and value.strip() == value
            for value in arguments.values()
        )
        or not valid_operation(arguments["operation_id"])
    ):
        return None
    if name == "pt_mail_status":
        return arguments["deployment_id"], arguments["operation_id"]
    return MailRequest(**arguments)
