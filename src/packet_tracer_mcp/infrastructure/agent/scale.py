"""Wire contract for one bounded page of endpoint observations."""

from ...application.ports.endpoint_page import PAGE_SIZE, valid_targets

SCALE_FIELDS = {"endpoint.batch": {"targets"}}


def validate_scale(name: str, args: dict) -> bool:
    """Reject oversized or ambiguous pages before publication."""
    return (
        name == "endpoint.batch"
        and type(args) is dict
        and args.keys() == SCALE_FIELDS[name]
        and valid_targets(args["targets"], PAGE_SIZE)
    )
