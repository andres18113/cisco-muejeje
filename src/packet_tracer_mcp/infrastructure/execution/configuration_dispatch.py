"""Dispatch of typed configuration actions through their owning channels.

Routing and rendering are settled for the whole batch before the first send, so
a batch this module refuses has touched no device. An accepted send says only
that the channel took it; verification reads the effect separately.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Protocol

from ...application.ports.enterprise_runtime import (
    ConfigurationDispatchInterrupted,
    PreDispatchRefusal,
)
from ...domain.enterprise.models.configuration import (
    ConfigurationAction,
    ConfigureAccessPort,
    ConfigureDhcpPool,
    ConfigureDhcpRelay,
    ConfigureEthernetLinkMode,
    ConfigureHostname,
    ConfigureInterfaceBandwidth,
    ConfigureRoutedInterface,
    ConfigureSerialClock,
    ConfigureStaticRoute,
    ConfigureSubinterface,
    ConfigureSvi,
    ConfigureTrunk,
    CreateVlan,
    SetEndpointDhcp,
    SetEndpointStaticAddress,
)
from ...domain.enterprise.models.configuration_runtime import (
    ConfigurationFailureCode,
    RuntimeActionMutation,
    RuntimeConfigurationTarget,
    decide_mutation,
)
from ...domain.enterprise.models.execution import (
    DispatchFact,
    PostconditionFact,
    ResultFact,
    TransitionFact,
)
from ..generator.configuration_renderer import RenderedConfigurationBatch
from .endpoint_payloads import (
    endpoint_call_script,
    native_binding_is_supported,
    native_mode_script,
)
from .native_mode_decision import decide_native_mode, unsupported_native_mode

EndpointAction = SetEndpointStaticAddress | SetEndpointDhcp

#: Actions the IOS channel applies. The union of this tuple and
#: ``ENDPOINT_ACTIONS`` must cover every typed action: one that is missing here
#: is refused before the renderer ever sees it.
IOS_ACTIONS = (
    ConfigureHostname,
    CreateVlan,
    ConfigureAccessPort,
    ConfigureTrunk,
    ConfigureRoutedInterface,
    ConfigureSvi,
    ConfigureSubinterface,
    ConfigureDhcpPool,
    ConfigureDhcpRelay,
    ConfigureSerialClock,
    ConfigureInterfaceBandwidth,
    ConfigureEthernetLinkMode,
    ConfigureStaticRoute,
)
ENDPOINT_ACTIONS = (SetEndpointStaticAddress, SetEndpointDhcp)
#: Endpoint addressing calls per fire-and-forget send. One call renders to
#: about two hundred bytes, so one script stays near thirteen kilobytes however
#: many endpoints a plan addresses; a plan within it sends exactly as before.
MAX_ENDPOINT_CALLS_PER_SEND = 64


class IosConfigurationChannel(Protocol):
    """Submit one IOS payload and report only the channel's acceptance."""

    def configure_ios(self, device: str, ios_payload: str) -> bool:
        """Return whether Packet Tracer accepted the payload."""
        ...


class IosBatchRenderer(Protocol):
    """Render the actions of one device, or refuse them with ValueError."""

    def render_device_batches(
        self, device_name: str, model: str, actions: list[ConfigurationAction]
    ) -> list[RenderedConfigurationBatch]:
        """Return one IOS batch per configuration phase."""
        ...


@dataclass(frozen=True)
class RoutedActions:
    """One batch split by the channel that owns each action."""

    ios_by_device: dict[str, list[ConfigurationAction]]
    endpoints: list[EndpointAction]
    unroutable: list[ConfigurationAction]


@dataclass(frozen=True)
class EndpointBatch:
    """The endpoint actions of one send and the identity they report."""

    batch_id: str
    actions: list[EndpointAction]


def route_actions(actions: Sequence[ConfigurationAction]) -> RoutedActions:
    """Assign every action to its channel without judging the batch."""
    ios_by_device: dict[str, list[ConfigurationAction]] = defaultdict(list)
    endpoints: list[EndpointAction] = []
    unroutable: list[ConfigurationAction] = []
    for action in actions:
        if isinstance(action, IOS_ACTIONS):
            ios_by_device[action.device_name].append(action)
        elif isinstance(action, ENDPOINT_ACTIONS):
            endpoints.append(action)
        else:
            unroutable.append(action)
    return RoutedActions(dict(sorted(ios_by_device.items())), endpoints, unroutable)


def endpoint_batches(endpoints: Sequence[EndpointAction]) -> list[EndpointBatch]:
    """Bound every send by its call count and isolate each guarded action.

    A lone batch keeps the historical identity; several are told apart by
    their position.
    """
    chunks: list[list[EndpointAction]] = []
    open_chunk: list[EndpointAction] = []
    for action in sorted(endpoints, key=lambda item: item.id):
        if _needs_native_guard(action):
            if open_chunk:
                chunks.append(open_chunk)
                open_chunk = []
            chunks.append([action])
            continue
        open_chunk.append(action)
        if len(open_chunk) == MAX_ENDPOINT_CALLS_PER_SEND:
            chunks.append(open_chunk)
            open_chunk = []
    if open_chunk:
        chunks.append(open_chunk)
    return [
        EndpointBatch(
            f"endpoints:{int(chunk[0].phase)}"
            + (f":{index}" if len(chunks) > 1 else ""),
            chunk,
        )
        for index, chunk in enumerate(chunks)
    ]


def _needs_native_guard(action: EndpointAction) -> bool:
    return isinstance(action, SetEndpointDhcp) and bool(
        action.native_effective_pool_name
    )


def _rejected(
    action_id: str,
    message: str,
    failure_code: ConfigurationFailureCode = (
        ConfigurationFailureCode.APPLICATION_FAILED
    ),
) -> RuntimeActionMutation:
    return RuntimeActionMutation(
        action_id=action_id,
        applied=False,
        failure_code=failure_code,
        message=message,
    )


def _batch_outcome(
    action_ids: Sequence[str],
    batch_id: str,
    applied: bool,
    *,
    accepted: str,
    rejected: str,
) -> list[RuntimeActionMutation]:
    """Give every action of one send the acceptance of that send."""
    return [
        RuntimeActionMutation(
            action_id=action_id,
            applied=applied,
            failure_code=(
                ConfigurationFailureCode.NONE
                if applied
                else ConfigurationFailureCode.APPLICATION_FAILED
            ),
            message=accepted if applied else rejected,
            batch_id=batch_id,
        )
        for action_id in action_ids
    ]


@dataclass
class _DispatchProgress:
    """Retain each send as soon as it returns, including phases of one device."""

    actions: Sequence[ConfigurationAction]
    rows: dict[str, RuntimeActionMutation] = field(default_factory=dict)

    def record(self, outcomes: Sequence[RuntimeActionMutation]) -> None:
        """Keep the original per-action facts of one completed batch."""
        self.rows.update((item.action_id, item) for item in outcomes)

    def stopped(self) -> list[RuntimeActionMutation]:
        """Report the unsent suffix in caller order without inventing a send."""
        return [
            self.rows.get(action.id)
            or RuntimeActionMutation(
                action_id=action.id,
                operation=action.operation,
                applied=False,
                dispatch=DispatchFact.NOT_SUBMITTED,
                failure_code=ConfigurationFailureCode.DEPENDENCY_BLOCKED,
                message="Skipped after an interrupted configuration batch.",
            )
            for action in self.actions
        ]

    def denied(
        self, action_ids: Sequence[str], batch_id: str = ""
    ) -> tuple[RuntimeActionMutation, ...]:
        """Separate an unsubmitted batch from the blocked suffix and prior sends."""
        operations = {action.id: action.operation for action in self.actions}
        for action_id in action_ids:
            self.rows[action_id] = RuntimeActionMutation(
                action_id=action_id,
                operation=operations[action_id],
                batch_id=batch_id,
                applied=False,
                dispatch=DispatchFact.NOT_SUBMITTED,
                failure_code=ConfigurationFailureCode.SESSION_FAILED,
                message="Configuration stopped before submission.",
            )
        return tuple(self.stopped())

    def lost(
        self, action_ids: Sequence[str], batch_id: str
    ) -> ConfigurationDispatchInterrupted:
        """Mark acceptance unknown for the entire unanswered batch."""
        operations = {action.id: action.operation for action in self.actions}
        for action_id in action_ids:
            self.rows[action_id] = RuntimeActionMutation(
                action_id=action_id,
                operation=operations[action_id],
                batch_id=batch_id,
                applied=False,
                dispatch=DispatchFact.ACCEPTANCE_UNKNOWN,
                result=ResultFact.NOT_OBSERVED,
                postcondition=PostconditionFact.UNOBSERVED,
                transition=TransitionFact.UNOBSERVED,
                failure_code=ConfigurationFailureCode.OUTCOME_UNKNOWN,
                message="Configuration submission could not be confirmed.",
            )
        return ConfigurationDispatchInterrupted(self.stopped())


class _RenderingRefused(Exception):
    """Carry the device and reason of a refused rendering out of the preflight."""


class ConfigurationDispatcher:
    """Send routed actions and remember which devices already proved ready."""

    def __init__(
        self,
        *,
        configuration: IosConfigurationChannel,
        renderer: IosBatchRenderer,
        send: Callable[[str], bool],
        send_and_wait: Callable[[str, float], str | None],
        load_targets: Callable[[], Mapping[str, RuntimeConfigurationTarget]],
        is_ready: Callable[[str], bool],
        native_timeout_seconds: float,
    ) -> None:
        """Bind the channels; `load_targets` runs only for a batch with IOS work."""
        self._configuration = configuration
        self._renderer = renderer
        self._send = send
        self._send_and_wait = send_and_wait
        self._load_targets = load_targets
        self._is_ready = is_ready
        self._native_timeout = native_timeout_seconds
        self._ready_devices: set[str] = set()

    def apply(
        self, actions: Sequence[ConfigurationAction]
    ) -> list[RuntimeActionMutation]:
        """Refuse the batch whole, or send it and answer in the caller's order."""
        routed = route_actions(actions)
        if routed.unroutable:
            names = ", ".join(
                sorted({type(item).__name__ for item in routed.unroutable})
            )
            return self._refuse(actions, f"No runtime channel handles {names}")
        progress = _DispatchProgress(actions)
        try:
            rendered = self._render(routed.ios_by_device)
        except _RenderingRefused as refusal:
            return self._refuse(actions, str(refusal))
        except PreDispatchRefusal as denied:
            denied.mutations = progress.denied([item.id for item in actions])
            raise

        for device_name, batches in rendered.items():
            self._apply_ios(
                device_name, routed.ios_by_device[device_name], batches, progress
            )
        for batch in endpoint_batches(routed.endpoints):
            outcomes = self._apply_endpoints(batch, progress)
            progress.record(outcomes)
            if any(decide_mutation(row).sticky for row in outcomes):
                # Guarded mode reports a lost response as a row.
                return progress.stopped()
        return [
            progress.rows.get(action.id)
            or _rejected(
                action.id, "No Packet Tracer adapter exists for this typed action."
            )
            for action in actions
        ]

    @staticmethod
    def _refuse(
        actions: Sequence[ConfigurationAction], reason: str
    ) -> list[RuntimeActionMutation]:
        """Refuse every action; a half-applied batch is a state nobody asked for."""
        message = f"{reason}; the batch was refused before any device was touched."
        return [_rejected(action.id, message) for action in actions]

    def _render(
        self, ios_by_device: Mapping[str, list[ConfigurationAction]]
    ) -> dict[str, list[RenderedConfigurationBatch]]:
        """Render every device before any of them is contacted."""
        if not ios_by_device:
            return {}
        targets = self._load_targets()
        rendered: dict[str, list[RenderedConfigurationBatch]] = {}
        for device_name, actions in ios_by_device.items():
            target = targets.get(device_name)
            try:
                rendered[device_name] = self._renderer.render_device_batches(
                    device_name, target.model if target else "", actions
                )
            except ValueError as exc:
                raise _RenderingRefused(f"{device_name}: {exc}") from exc
        return rendered

    def _apply_ios(
        self,
        device_name: str,
        actions: Sequence[ConfigurationAction],
        batches: Sequence[RenderedConfigurationBatch],
        progress: _DispatchProgress,
    ) -> None:
        """Send one device's phases in order once its IOS session is ready."""
        if device_name not in self._ready_devices:
            try:
                ready = self._is_ready(device_name)
            except Exception as exc:
                report = progress.denied([action.id for action in actions])
                if isinstance(exc, PreDispatchRefusal):
                    exc.mutations = report
                    raise
                raise ConfigurationDispatchInterrupted(report) from None
            if not ready:
                progress.record(
                    [
                        _rejected(
                            action.id,
                            "IOS did not reach OPERATIONAL_READY before configuration.",
                            ConfigurationFailureCode.SESSION_FAILED,
                        )
                        for action in actions
                    ]
                )
                return
            self._ready_devices.add(device_name)
        for batch in batches:
            batch_id = f"{device_name}:{int(batch.phase)}"
            try:
                accepted = self._configuration.configure_ios(
                    device_name, batch.ios_payload
                )
            except PreDispatchRefusal as denied:
                denied.mutations = progress.denied(batch.action_ids, batch_id)
                raise
            except Exception:
                raise progress.lost(batch.action_ids, batch_id) from None
            progress.record(
                _batch_outcome(
                    batch.action_ids,
                    batch_id,
                    accepted,
                    accepted="Configuration batch accepted by Packet Tracer.",
                    rejected="Packet Tracer rejected the configuration batch.",
                )
            )

    def _apply_endpoints(
        self, batch: EndpointBatch, progress: _DispatchProgress
    ) -> list[RuntimeActionMutation]:
        """Send one endpoint batch. A refusal marks only its own actions."""
        first = batch.actions[0]
        if isinstance(first, SetEndpointDhcp) and _needs_native_guard(first):
            return [self._apply_native_mode(first, batch.batch_id, progress)]
        action_ids = [action.id for action in batch.actions]
        script = "".join(map(endpoint_call_script, batch.actions))
        try:
            accepted = self._send(script)
        except PreDispatchRefusal as denied:
            denied.mutations = progress.denied(action_ids, batch.batch_id)
            raise
        except Exception:
            raise progress.lost(action_ids, batch.batch_id) from None
        return _batch_outcome(
            action_ids,
            batch.batch_id,
            accepted,
            accepted="Endpoint batch accepted by Packet Tracer.",
            rejected="Packet Tracer rejected the endpoint batch.",
        )

    def _apply_native_mode(
        self, action: SetEndpointDhcp, batch_id: str, progress: _DispatchProgress
    ) -> RuntimeActionMutation:
        """Correlate one native DHCP-mode effect with its same-evaluation guard.

        A lost or failed response is reported as unknown and never sent again.
        """
        if not native_binding_is_supported(action):
            return unsupported_native_mode(action, batch_id)
        script = native_mode_script(action)
        try:
            body = self._send_and_wait(script, self._native_timeout)
        except PreDispatchRefusal as denied:
            denied.mutations = progress.denied([action.id], batch_id)
            raise
        except Exception:
            body = None
        return decide_native_mode(action, batch_id, body)
