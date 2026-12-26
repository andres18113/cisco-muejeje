"""Replay the private credential controls and inject ambiguous responses offline."""

import pytest
from test_sp3_native_records import _bundle, _verify

from packet_tracer_mcp.domain.enterprise.services.mail_qualification import (
    assess_mail_attempt,
)

# Digest of the launcher that chose the input for each sealed recording.
_SOURCES = {
    "p01": (None, "83ed10d6999a4eaae11446b28b606ddfd6ffd401e98d51e267f228def8362dc1"),
    "p04": (
        "smtp_bad_password",
        "180b1f781ccf2f0320000e5ccb02f98b1f0af772dc49b49d7ec2a1ea2828cad3",
    ),
    "p05": (
        "pop3_bad_password",
        "3d62fc6edd79447cd4cb84d944e4b956d89ab99052e3a3c8137425d1fb497aa6",
    ),
    "p06": (
        "missing_recipient",
        "3eeda9c43f103dcb5f863c1659c05156555fd20166267e4a3596a9bc26b79076",
    ),
}


def _control(label):
    bundle = _bundle(label)
    native = _verify(label, bundle)
    mode, launcher = _SOURCES[label]
    assert f"{launcher}  lead/lab.py" in bundle["manifest"]
    assert native["summary"].get("mode") == mode
    return {
        k: row
        for k, row in native.items()
        if k in {"setup", "observe", "send", "fetch", "release"}
        or k.startswith(("smtp-", "pop-"))
    }


@pytest.mark.parametrize("label", _SOURCES)
def test_observed_accounts_are_independent_of_protocol_codes(label):
    """UserNotFound codes occurred even when both expected identities were present."""
    rows = _control(label)
    grade = assess_mail_attempt(rows)
    assert all(rows[k]["sender"] is True for k in rows if k != "release")
    for k in rows.keys() - {"release"}:
        assert rows[k]["recipient"] is (label != "p06")
        assert rows[k].get("absent", False) is (label == "p06")
    assert rows["send"]["attempted"] is rows["send"]["ok"] is True
    smtp = rows["smtp-00"]["events"][0]
    assert smtp["fields"]["sender"] is False and smtp["destination"] is True
    if label == "p04":
        assert grade.smtp_code == 11 and grade.disposition == "explicit_non_success"
        assert not grade.recipient_absent and not grade.delivered
    elif label == "p06":
        assert grade.recipient_absent and grade.smtp_code == 2
        assert not grade.delivered and not grade.retrieved
    else:
        assert grade.delivered and grade.smtp_code == 2
        assert rows["fetch"]["attempted"] is rows["fetch"]["ok"] is True
        pop = rows["pop-00"]["events"][1]
        fields = {k for k, present in pop["fields"].items() if present}
        if label == "p05":
            assert grade.pop3_code == 9 and grade.disposition == "explicit_non_success"
            assert fields == {"responseType"}
            assert rows["pop-00"]["server"] == rows["fetch"]["server"]
        else:
            assert pop["received"] is True and "dest" not in fields
            assert rows["pop-00"]["client"]["count"] == 0


@pytest.mark.parametrize("label", _SOURCES)
def test_fault_label_cannot_supply_or_reverse_a_protocol_observation(label):
    """A summary is neither an authenticated input trace nor a substitute for a callback."""
    rows = _control(label)
    expected = assess_mail_attempt(rows)
    for mode, _ in _SOURCES.values():
        rows["summary"] = dict(mode=mode, observed=True, response_code=2)
        assert assess_mail_attempt(rows) == expected
    rows.pop("smtp-00")
    missing = assess_mail_attempt(rows)
    assert missing.disposition == "inconclusive"
    assert not (missing.smtp_acknowledged or missing.delivered or missing.retrieved)


@pytest.mark.parametrize(
    "label,codes",
    [
        ("p04", (2, 6, 7, 8, 9, 10, 12, 13)),
        ("p05", (2, 4, 5, 6, 7, 8)),
    ],
)
def test_simulated_timeout_or_ambiguous_code_cannot_establish_authentication(
    label, codes
):
    """Replace all copies consistently, preserving independent earlier server evidence."""
    for code in codes:
        rows = _control(label)
        smtp = label == "p04"
        for phase in ("smtp-00" if smtp else "pop-00", "release"):
            event = rows[phase]["events"][-1]
            event.update(code=code, valid=smtp and code == 2)
        grade = assess_mail_attempt(rows)
        assert grade.disposition == "inconclusive"
        assert not grade.retrieved
        assert grade.delivered is (not smtp)
        if smtp:
            assert grade.smtp_acknowledged is (code == 2)
