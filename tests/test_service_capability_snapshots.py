"""Pin the admission snapshots observed before moving the static service catalog."""

import hashlib
import json

import pytest

from packet_tracer_mcp.infrastructure.catalog.service_capabilities import (
    capability_snapshot_hash,
    packet_tracer_service_capabilities,
)

# Full records, including provenance, action scopes, channel and build identities.
_BASELINE = "44c594b0910888332d1763a3f5c88af2d9961a62513924f588f27501adb175b0"
_NAMED = "e33c09ed844efc4766e7525e790920d556efded90e5e453e05d0fc09bafcb99c"
_MAIL = "dc5a9361b09ca1e1d77c8cb4b6d900ef73f7d0ef89b5d5f7c3c07d8033907b0b"
_BOTH = "5a226cd827dc54141c4438afaa8bcb5d35b17fee5e86cb4ebe04bddd5c557aeb"
_FOREIGN = "bea7b3d042010fe07a8b700772261490ecf0f6c92f5eeb246cc23ac3976bd98d"


@pytest.mark.parametrize("named", [False, True])
@pytest.mark.parametrize(
    "version,channel,ordinary,opt_in",
    [
        ("9.0.1.0858", "", _BASELINE, _NAMED),
        ("9.0.1.0858", "file", _BASELINE, _NAMED),
        ("9.0.1.0858", "HTTP", _BASELINE, _NAMED),
        ("9.0.1.0858", "http", _MAIL, _BOTH),
        ("", "http", _BASELINE, _NAMED),
        ("9.0.2.0000", "", _FOREIGN, _FOREIGN),
        ("9.0.2.0000", "http", _FOREIGN, _FOREIGN),
    ],
)
def test_service_snapshot_keeps_the_exact_build_and_channel(
    version, channel, ordinary, opt_in, named
):
    """An opt-in must not transfer authority to an unmeasured build or channel."""
    records = packet_tracer_service_capabilities(
        version, named_services=named, mail_configuration_channel=channel
    )
    expected = opt_in if named else ordinary
    payload = {k: v.model_dump(mode="json") for k, v in records.items()}
    data = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    assert hashlib.sha256(data.encode()).hexdigest() == expected
    assert capability_snapshot_hash(records) == expected
