"""Per-mutation topology and transport preconditions for an isolated routed run."""

import json
import stat
from collections import Counter
from collections.abc import Callable

from packet_tracer_mcp.domain.enterprise.models.execution import MutationDisposition
from packet_tracer_mcp.domain.enterprise.models.physical_deployment import (
    PhysicalMutationResult,
    PhysicalWorkspaceObservation,
)
from packet_tracer_mcp.infrastructure.execution.bridge_token import _read_existing
from packet_tracer_mcp.infrastructure.execution.packet_tracer_physical_runtime import (
    PacketTracerPhysicalTopologyRuntime,
    _remove_device_command,
    _workspace_observation_js,
)
from packet_tracer_mcp.infrastructure.generator.ptbuilder_generator import (
    generate_device_command,
    generate_link_command,
)


def need(yes):
    """Stop the episode on any unproven topology condition."""
    if yes is not True:
        raise ValueError("graph observation")


def persisted(path):
    """Reject missing, aliased or invalid credentials. Never provision or rotate."""
    before = path.lstat()
    need(
        stat.S_ISREG(before.st_mode)
        and before.st_nlink == 1
        and path.resolve(strict=True) == path
    )
    token = _read_existing(path)

    def identity(s):
        return (s.st_dev, s.st_ino, s.st_nlink, s.st_mode, s.st_size, s.st_mtime_ns)

    need(bool(token) and identity(path.lstat()) == identity(before))
    return token


def graph_guard(state):
    """Compare the entire physical inventory again in the same JS turn as a mutation."""
    devices = [[d.name, d.model, sorted(d.ports)] for d in state.devices]
    links = [
        [e.class_name, e.device_a, e.port_a, e.device_b, e.port_b] for e in state.links
    ]
    # Reuse the production reader, whose local callback cannot send an HTTP reply.
    return (
        "if(ipc.simulation().isSimulationMode()!==false){throw new Error('mode');}"
        "(function(planned,links){"
        "var raw=null;(function(reportResult){"
        + _workspace_observation_js()
        + "})(function(text){raw=JSON.parse(text);});"
        "function key(name,model,ports){return JSON.stringify([name,model,ports.sort()]);}"
        "function ends(kind,a,p,b,q){return JSON.stringify([kind,[JSON.stringify([a,p]),JSON.stringify([b,q])].sort()]);}"
        "function same(expected,observed){"
        "if(JSON.stringify(expected.sort())!==JSON.stringify(observed.sort())){throw new Error('changed');}}"
        "var dx=[],da=[],lx=[],la=[],j,d,l;"
        "if(!raw||raw.inventory_error||!raw.items||!raw.links||raw.items.length!==planned.length||raw.links.length!==links.length){throw new Error('shape');}"
        "for(j=0;j<planned.length;j++){d=raw.items[j];"
        "if(d.unreadable||d.kind!=='device'){throw new Error('device');}"
        "dx.push(key.apply(null,planned[j]));da.push(key(d.name,d.model,d.ports));}"
        "same(dx,da);"
        "for(j=0;j<links.length;j++){l=raw.links[j];"
        "if(l.unreadable||l.kind!=='link'){throw new Error('link');}"
        "lx.push(ends.apply(null,links[j]));la.push(ends(l.class_name,l.a_device,l.a_port,l.b_device,l.b_port));}"
        "same(lx,la);"
        "})(" + json.dumps(devices) + "," + json.dumps(links) + ");"
    )


def residual(first, now, names):
    """Preserve the first complete observation except for intended removals."""
    devices = [d for d in first.devices if d.backend_managed or d.name in names]
    links = [e for e in first.links if {e.device_a, e.device_b} <= names]

    def equipment(items):
        return sorted((d.identity_key(), d.backend_managed) for d in items)

    return (
        first.observed is True
        and now.observed is True
        and equipment(devices) == equipment(now.devices)
        and sorted(e.identity_key() for e in links)
        == sorted(e.identity_key() for e in now.links)
    )


def extends(first, now, *, device=None, link=None):
    """Admit one planned addition without mutating any previous identity."""
    if (
        first.observed is not True
        or now.observed is not True
        or (device is None) == (link is None)
    ):
        return False
    if len({d.name.casefold() for d in now.devices}) != len(now.devices):
        return False
    if any(
        d.model != "Power Distribution Device"
        or d.ports
        or not d.name.strip()
        or d.name.strip() != d.name
        for d in now.backend_managed_devices
    ):
        return False

    def equipment(items):
        return Counter(d.identity_key() for d in items)

    existing = equipment(first.semantic_devices)
    added = equipment(now.semantic_devices)
    power = equipment(first.backend_managed_devices)
    present = equipment(now.backend_managed_devices)
    edges = Counter(e.identity_key() for e in first.links)
    current = Counter(e.identity_key() for e in now.links)
    if device is not None:
        return (
            power <= present
            and existing <= added
            and current == edges
            and [(n, m) for n, m, _ in (added - existing).elements()]
            == [(device.name, device.model)]
        )
    ends = tuple(sorted(((link.device_a, link.port_a), (link.device_b, link.port_b))))
    return (
        power == present
        and existing == added
        and edges <= current
        and [pair for _, pair in (current - edges).elements()] == [ends]
    )


class Topology(PacketTracerPhysicalTopologyRuntime):
    """Keep the product checks and bind one extra guard inside its mutation wrapper."""

    _expected: tuple[PhysicalWorkspaceObservation, str] | None = None

    def _mutation_ack(self, trusted_command):
        expected, self._expected = self._expected, None
        if expected is None:
            raise ValueError("graph observation")
        state, command = expected
        need(command == trusted_command and state.observed is True)
        return super()._mutation_ack(graph_guard(state) + trusted_command)

    def change(self, state, action, item):
        """Consume one intent, one correlated ACK and one complete successor."""
        actions: dict[
            str, tuple[Callable[..., str], Callable[..., PhysicalMutationResult]]
        ] = {
            "device": (generate_device_command, self.ensure_device),
            "link": (generate_link_command, self.ensure_link),
            "remove": (_remove_device_command, self.remove_device),
        }
        generate, apply = actions[action]
        need(self._expected is None and state.observed is True)
        self._expected = (state, generate(item))
        try:
            result = apply(item)
            need(
                self._expected is None
                and result.disposition is MutationDisposition.CHANGED
            )
        finally:
            self._expected = None
        latest = self.observe_workspace()
        if action == "remove":
            remaining = {d.name for d in state.semantic_devices}
            remaining.remove(item.name)
            need(residual(state, latest, remaining))
        else:
            need(extends(state, latest, **{action: item}))
        return latest


def matches(obs, owned, links):
    """Match all attributed devices and both ends of every physical link."""

    def key(link):
        return sorted(((link.device_a, link.port_a), (link.device_b, link.port_b)))

    return (
        obs.observed
        and sorted((d.name, d.model) for d in obs.semantic_devices)
        == sorted((d.name, d.model) for d in owned)
        and sorted(map(key, obs.links)) == sorted(map(key, links))
    )


def same_graph(state, owned, links, managed):
    """Require a single complete physical view, including any portless managed equipment."""
    return (
        matches(state, owned, links)
        and type(managed) is tuple
        and len(state.devices) == len(owned) + len(managed)
        and tuple(state.backend_managed_devices) == managed
        and len({d.name.casefold() for d in state.devices}) == len(state.devices)
        and all(
            d.backend_managed is True
            and d.model == "Power Distribution Device"
            and d.ports == []
            and d.name.strip() == d.name
            and d.name
            for d in managed
        )
    )


def physical(first, manifest):
    """Require a one-to-one pre-E5 census, before considering logical ports."""
    devices = first.semantic_devices
    initial = {b.deployed_name: frozenset(b.ports) for b in manifest.bindings}
    need(
        first.observed is True
        and len(initial) == len(manifest.bindings) == len(devices)
        and sorted((d.name, d.model, sorted(d.ports)) for d in devices)
        == sorted(
            (b.deployed_name, b.model, sorted(b.ports)) for b in manifest.bindings
        )
        and all(
            len(b.ports) == len(initial[b.deployed_name]) for b in manifest.bindings
        )
    )
    return initial
