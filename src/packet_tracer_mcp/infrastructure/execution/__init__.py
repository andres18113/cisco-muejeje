"""Keep legacy exports lazy and their dependencies statically visible."""

__all__ = (
    "DeployExecutor",
    "ExecutorBase",
    "GovernedPoEDeliveryObserver",
    "GovernedPoEInlineObserver",
    "ImportIsolationPreflight",
    "ImportIsolationResult",
    "ImportIsolationState",
    "ManualExecutor",
    "PTCommandBridge",
    "PacketTracerEnterpriseConfigurationRuntime",
    "PacketTracerEnterpriseSecurityRuntime",
    "PacketTracerEnterpriseServiceRuntime",
    "PacketTracerEnterpriseVoiceRuntime",
    "PacketTracerFileOperationDenied",
    "PacketTracerFileOperationGuard",
    "PacketTracerFileOperationLedger",
    "PacketTracerFileOperationResult",
    "PacketTracerLiveFileGuard",
    "PacketTracerLiveFileIdentity",
    "PacketTracerLiveSessionIntegrity",
    "PacketTracerLiveSessionSafety",
    "PacketTracerPoE3BSession",
    "PacketTracerPoEDeliveryFixtureRuntime",
    "PacketTracerSerialOrientationRuntime",
    "PoE3BCleanupResult",
    "PoE3BSessionDispatch",
    "PoE3BSessionOperation",
    "PoE3BSessionTransport",
    "PoEInlineMode",
    "PoEInlineObservation",
    "PoEInlineObservationStatus",
    "PoEInlinePortObservation",
    "PoEVisualCaptureReceipt",
    "PoEVisualCaptureRequest",
    "governed_root_from_env",
)


def __getattr__(name: str) -> object:
    """Load the requested export without starting an unrelated backend."""
    if name == "ExecutorBase":
        from . import executor_base

        return getattr(executor_base, name)
    if name == "ManualExecutor":
        from . import manual_executor

        return getattr(manual_executor, name)
    if name == "DeployExecutor":
        from . import deploy_executor

        return getattr(deploy_executor, name)
    if name == "PTCommandBridge":
        from . import live_bridge

        return getattr(live_bridge, name)
    if name == "PacketTracerEnterpriseConfigurationRuntime":
        from . import enterprise_configuration_runtime

        return getattr(enterprise_configuration_runtime, name)
    if name == "PacketTracerEnterpriseServiceRuntime":
        from . import enterprise_service_runtime

        return getattr(enterprise_service_runtime, name)
    if name == "PacketTracerEnterpriseVoiceRuntime":
        from . import enterprise_voice_runtime

        return getattr(enterprise_voice_runtime, name)
    if name == "PacketTracerEnterpriseSecurityRuntime":
        from . import enterprise_security_runtime

        return getattr(enterprise_security_runtime, name)
    if name == "PacketTracerSerialOrientationRuntime":
        from . import serial_orientation_runtime

        return getattr(serial_orientation_runtime, name)
    if name == "PacketTracerPoEDeliveryFixtureRuntime":
        from . import poe_delivery_runtime

        return getattr(poe_delivery_runtime, name)
    if name in (
        "GovernedPoEDeliveryObserver",
        "PoEVisualCaptureReceipt",
        "PoEVisualCaptureRequest",
    ):
        from . import poe_delivery_observer

        return getattr(poe_delivery_observer, name)
    if name in (
        "GovernedPoEInlineObserver",
        "PoEInlineObservation",
        "PoEInlineObservationStatus",
        "PoEInlinePortObservation",
    ):
        from . import poe_inline_observer

        return getattr(poe_inline_observer, name)
    if name in (
        "PacketTracerLiveFileGuard",
        "PacketTracerLiveFileIdentity",
        "PacketTracerLiveSessionSafety",
        "PacketTracerLiveSessionIntegrity",
    ):
        from . import live_file_integrity

        return getattr(live_file_integrity, name)
    if name in (
        "PacketTracerFileOperationDenied",
        "PacketTracerFileOperationGuard",
        "PacketTracerFileOperationLedger",
        "PacketTracerFileOperationResult",
    ):
        from . import pt_file_operations

        return getattr(pt_file_operations, name)
    if name in (
        "PacketTracerPoE3BSession",
        "PoE3BCleanupResult",
        "PoE3BSessionDispatch",
        "PoE3BSessionOperation",
        "PoE3BSessionTransport",
        "PoEInlineMode",
    ):
        from . import poe3b_session

        return getattr(poe3b_session, name)
    if name in (
        "ImportIsolationPreflight",
        "ImportIsolationResult",
        "ImportIsolationState",
        "governed_root_from_env",
    ):
        from . import import_isolation_preflight

        return getattr(import_isolation_preflight, name)
    raise AttributeError(name)
