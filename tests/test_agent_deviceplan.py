"""Pin CP-SCALE model and action dependencies separately from LIVE support."""

import shutil

import pytest

from tests.agent_deviceplan import _device, _probe, coverage

pytestmark = pytest.mark.skipif(
    not shutil.which("node"), reason="Requires synthetic IPC in Node"
)


@pytest.fixture(scope="module")
def report():
    """Compile the synthetic enterprise plan once."""
    return coverage()


def test_canonical_creation_boundaries(report):
    """Identify the subset that reaches creation before any IPC effect."""
    models = report["by_model"]
    assert report["offline"] and report["devices"] == 314 and len(models) == 14
    assert report["creation_entry"] == 105 and report["creation_blocked"] == 209
    assert models["PC-PT"]["creation"] == {"REACHED_ENTRY": 104}
    assert models["2960-24TT"]["creation"] == {"REACHED_ENTRY": 1}
    assert models["3560-24PS"]["creation"] == {"MODEL_UNAVAILABLE": 11}
    assert models["7960"]["poe"] == 69
    assert sum(m["wireless"] for m in models.values()) == 95
    assert "2911" not in models and "Server-PT" not in models


def test_link_requirements_and_module_guard(report):
    """Count each link only once even if both ends lack the same model."""
    assert report["links"] == report["links_blocked_by_model"] == 219
    pairs = report["link_requirements"]
    assert sum(p["count"] for p in pairs if p["valid_shape"]) == 219
    assert report["new_pairs_if_model_admitted"] == {
        "3560-24PS": 110,
        "2811": 4,
        "3650-24PS": 2,
        "7960": 2,
    }
    assert report["module_requirements"] == [
        dict(
            device="2811",
            slot="1",
            module="NM-4A/S",
            guard="MODULE_INSTALL_UNAVAILABLE",
            count=3,
        )
    ]


def test_action_requirements_do_not_credit_reads(report):
    """Check voice attribution and avoid inferring DHCP pool writes from reads."""
    actions = report["actions"]
    assert sum(a["required"] for a in actions.values()) == 815
    assert (
        sum(a["required"] for a in actions.values() if not a["candidate_writers"])
        == 388
    )
    assert "dhcp.pool.observe" in report["agent_operations"]
    assert actions["configuration.ConfigureDhcpPool"] == dict(
        required=9, candidate_writers=[]
    )
    assert (
        report["by_model"]["2811"]["requirements"]["voice.BindPhoneToExtension"] == 69
    )
    assert (
        report["by_model"]["3560-24PS"]["requirements"][
            "configuration.ConfigureAccessPort.voice"
        ]
        == 57
    )


def test_absent_controls_and_wrong_type_version_or_coordinate():
    """Exercise the other stock models and negative admission controls."""
    data = dict(
        pt="9.0.1.0858",
        devices=[
            _device("one", "2911", 0, 0),
            _device("two", "Server-PT", 0, 0),
            dict(_device("three", "PC-PT", 0, 0), type=9),
            dict(_device("four", "PC-PT", 0, 0), x=-5000000),
        ],
        modules=[],
        links=[],
    )
    assert _probe(data)["creation"] == [
        "REACHED_ENTRY",
        "REACHED_ENTRY",
        "MODEL_UNAVAILABLE",
        "INVALID_ARGUMENTS",
    ]
    assert _probe(dict(data, pt="wrong"))["creation"] == [
        "MODEL_UNAVAILABLE",
        "MODEL_UNAVAILABLE",
        "MODEL_UNAVAILABLE",
        "INVALID_ARGUMENTS",
    ]
