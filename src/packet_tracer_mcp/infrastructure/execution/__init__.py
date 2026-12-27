"""Keep legacy package exports available without loading them in the agent."""

from importlib import import_module

_EXPORTS = {
    "ExecutorBase": ".executor_base",
    "ManualExecutor": ".manual_executor",
    "DeployExecutor": ".deploy_executor",
    "PTCommandBridge": ".live_bridge",
    "PacketTracerEnterpriseConfigurationRuntime": ".enterprise_configuration_runtime",
    "PacketTracerEnterpriseServiceRuntime": ".enterprise_service_runtime",
    "PacketTracerEnterpriseVoiceRuntime": ".enterprise_voice_runtime",
    "PacketTracerEnterpriseSecurityRuntime": ".enterprise_security_runtime",
    "PacketTracerSerialOrientationRuntime": ".serial_orientation_runtime",
    "PacketTracerPoEDeliveryFixtureRuntime": ".poe_delivery_runtime",
    "GovernedPoEDeliveryObserver": ".poe_delivery_observer",
    "PoEVisualCaptureReceipt": ".poe_delivery_observer",
    "PoEVisualCaptureRequest": ".poe_delivery_observer",
    "GovernedPoEInlineObserver": ".poe_inline_observer",
    "PoEInlineObservation": ".poe_inline_observer",
    "PoEInlineObservationStatus": ".poe_inline_observer",
    "PoEInlinePortObservation": ".poe_inline_observer",
    "PacketTracerLiveFileGuard": ".live_file_integrity",
    "PacketTracerLiveFileIdentity": ".live_file_integrity",
    "PacketTracerLiveSessionSafety": ".live_file_integrity",
    "PacketTracerLiveSessionIntegrity": ".live_file_integrity",
    "PacketTracerFileOperationDenied": ".pt_file_operations",
    "PacketTracerFileOperationGuard": ".pt_file_operations",
    "PacketTracerFileOperationLedger": ".pt_file_operations",
    "PacketTracerFileOperationResult": ".pt_file_operations",
    "PacketTracerPoE3BSession": ".poe3b_session",
    "PoE3BCleanupResult": ".poe3b_session",
    "PoE3BSessionDispatch": ".poe3b_session",
    "PoE3BSessionOperation": ".poe3b_session",
    "PoE3BSessionTransport": ".poe3b_session",
    "PoEInlineMode": ".poe3b_session",
    "ImportIsolationPreflight": ".import_isolation_preflight",
    "ImportIsolationResult": ".import_isolation_preflight",
    "ImportIsolationState": ".import_isolation_preflight",
    "governed_root_from_env": ".import_isolation_preflight",
}
__all__ = tuple(_EXPORTS)


def __getattr__(name: str) -> object:
    """Resolve only the requested public export, retaining its original identity."""
    if name not in _EXPORTS:
        raise AttributeError(name)
    return getattr(import_module(_EXPORTS[name], __name__), name)
