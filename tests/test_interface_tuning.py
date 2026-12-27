"""Tests de ajuste fino de interfaz."""

import pytest

from packet_tracer_mcp.application.use_cases.apply_interface_tuning import (
    apply_interface_tuning_uc,
)
from packet_tracer_mcp.domain.models.errors import ErrorCode
from packet_tracer_mcp.domain.models.interface_tuning import InterfaceTuning
from packet_tracer_mcp.domain.rules.interface_tuning_rules import (
    validate_interface_tuning,
    validate_interface_tuning_against_topology,
)
from packet_tracer_mcp.infrastructure.generator.classic_ios import render_tuning
from packet_tracer_mcp.infrastructure.generator.interface_tuning_cli_generator import (
    generate_interface_tuning_cli,
)


class TestInterfaceTuningValidation:
    """Check Interface Tuning Validation."""

    def test_clock_rate_on_non_serial_rejected(self):
        """Clock rate on non serial rejected."""
        cfg = InterfaceTuning(
            router="R1", interface="GigabitEthernet0/0", clock_rate=64000
        )
        assert not validate_interface_tuning(cfg).is_valid

    def test_clock_rate_on_serial_passes(self):
        """Clock rate on serial passes."""
        cfg = InterfaceTuning(router="R1", interface="Serial0/0/0", clock_rate=64000)
        assert validate_interface_tuning(cfg).is_valid

    def test_nonstandard_clock_rate_warns(self):
        """Nonstandard clock rate warns."""
        cfg = InterfaceTuning(router="R1", interface="Serial0/0/0", clock_rate=12345)
        result = validate_interface_tuning(cfg)
        assert result.is_valid
        assert result.warnings

    def test_interface_not_found(self):
        """Interface not found."""
        cfg = InterfaceTuning(router="R1", interface="Serial9/9/9", clock_rate=64000)
        live = [
            {
                "name": "R1",
                "model": "2911",
                "ports": [
                    {"name": "GigabitEthernet0/0"},
                    {"name": "GigabitEthernet0/1"},
                ],
            }
        ]
        result = validate_interface_tuning_against_topology(cfg, live)
        assert not result.is_valid


class TestInterfaceTuningGenerator:
    """Check Interface Tuning Generator."""

    def test_cli_lines(self):
        """Cli lines."""
        cfg = InterfaceTuning(
            router="R1",
            interface="Serial0/0/0",
            clock_rate=64000,
            bandwidth=64,
            ospf_cost=10,
        )
        lines = generate_interface_tuning_cli(cfg)
        assert "interface Serial0/0/0" in lines
        assert " clock rate 64000" in lines
        assert " bandwidth 64" in lines
        assert " ip ospf cost 10" in lines


class TestApplyInterfaceTuningUseCase:
    """Check Apply Interface Tuning Use Case."""

    def test_dry_run_payload(self):
        """Dry run payload."""
        cfg = InterfaceTuning(router="R1", interface="Serial0/0/0", clock_rate=64000)
        result = apply_interface_tuning_uc(cfg, render=render_tuning, dry_run=True)
        assert result["valid"]
        assert not result["sent"]
        assert "\n" not in result["js_payload"]
        assert 'configureIosDevice("R1"' in result["js_payload"]


class TestOspfAuthentication:
    """Autenticación y timers OSPF por interfaz.

    Sin autenticación, cualquiera que se cuelgue del segmento puede inyectar
    LSAs. Es la razón por la que estos campos existen.
    """

    def _cfg(self, **kw) -> InterfaceTuning:
        """Cfg."""
        base = {"router": "R1", "interface": "GigabitEthernet0/0"}
        base.update(kw)
        return InterfaceTuning(**base)

    def _codes(self, result) -> set:
        """Codes."""
        return {e.code for e in result.errors}

    def test_md5_emits_key_before_enabling_auth(self):
        """Al revés, la interfaz exige auth sin tener con qué responder."""
        lines = generate_interface_tuning_cli(
            self._cfg(ospf_md5_key_id=1, ospf_md5_key="s3cr3t")
        )
        key_at = lines.index(" ip ospf message-digest-key 1 md5 s3cr3t")
        auth_at = lines.index(" ip ospf authentication message-digest")
        assert key_at < auth_at

    def test_plaintext_auth_emits_both_lines(self):
        """Plaintext auth emits both lines."""
        lines = generate_interface_tuning_cli(self._cfg(ospf_auth_key="clave"))
        assert " ip ospf authentication-key clave" in lines
        assert " ip ospf authentication" in lines

    def test_md5_wins_over_plaintext(self):
        """Pasar las dos no debe emitir dos modos de autenticación en conflicto."""
        cfg = self._cfg(ospf_auth_key="plana", ospf_md5_key_id=1, ospf_md5_key="md5")
        lines = generate_interface_tuning_cli(cfg)
        assert " ip ospf authentication message-digest" in lines
        assert " ip ospf authentication-key plana" not in lines
        assert validate_interface_tuning(cfg).warnings

    def test_plaintext_auth_warns_but_is_valid(self):
        """Plaintext auth warns but is valid."""
        result = validate_interface_tuning(self._cfg(ospf_auth_key="clave"))
        assert result.is_valid
        assert result.warnings

    def test_md5_key_requires_an_id(self):
        """Md5 key requires an id."""
        result = validate_interface_tuning(self._cfg(ospf_md5_key="s3cr3t"))
        assert ErrorCode.IFTUNE_INVALID_OSPF_AUTH in self._codes(result)

    @pytest.mark.parametrize("bad_id", [0, 256, -1])
    def test_md5_key_id_range(self, bad_id):
        """Md5 key id range."""
        result = validate_interface_tuning(
            self._cfg(ospf_md5_key="s3cr3t", ospf_md5_key_id=bad_id)
        )
        assert ErrorCode.IFTUNE_INVALID_OSPF_AUTH in self._codes(result)

    @pytest.mark.parametrize("bad", ["con espacio", "con\nsalto", "  "])
    def test_key_with_spaces_or_newlines_is_rejected(self, bad):
        """La clave viaja en un payload IOS de una sola línea."""
        result = validate_interface_tuning(self._cfg(ospf_auth_key=bad))
        assert ErrorCode.IFTUNE_INVALID_OSPF_AUTH in self._codes(result)

    def test_dead_interval_must_exceed_hello(self):
        """Dead interval must exceed hello."""
        result = validate_interface_tuning(
            self._cfg(ospf_hello_interval=10, ospf_dead_interval=10)
        )
        assert ErrorCode.IFTUNE_INVALID_OSPF_TIMERS in self._codes(result)

    def test_conventional_timers_pass(self):
        """Conventional timers pass."""
        result = validate_interface_tuning(
            self._cfg(ospf_hello_interval=10, ospf_dead_interval=40)
        )
        assert result.is_valid

    def test_dead_interval_alone_is_emitted(self):
        """Dead interval alone is emitted."""
        lines = generate_interface_tuning_cli(self._cfg(ospf_dead_interval=40))
        assert " ip ospf dead-interval 40" in lines

    def test_nothing_ospf_emits_nothing_ospf(self):
        """Nothing ospf emits nothing ospf."""
        lines = generate_interface_tuning_cli(self._cfg(bandwidth=1000))
        assert not any("ospf" in line for line in lines)
