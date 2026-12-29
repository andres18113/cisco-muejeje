"""What a read-only discovery established about a port or a device.

These records say which observers exist and which were invoked. They grant no
capability: the qualification pass decides what a value means.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class ObserverProbe:
    """Un nombre candidato y lo que se pudo establecer sobre él."""

    name: str
    present: bool = False
    is_callable: bool = False
    invoked: bool = False
    value: object = None
    error: str = ""


@dataclass(frozen=True)
class PortObserverDiscovery:
    """El resultado de una pasada de descubrimiento sobre UN puerto."""

    device_found: bool = False
    port_found: bool = False
    interface: str = ""
    port_class_name: str = ""
    owner_device_name: str = ""
    enumerated_members: tuple[str, ...] = ()
    port_observers: tuple[ObserverProbe, ...] = ()
    vlan_manager_present: bool = False
    vlan_manager_observers: tuple[ObserverProbe, ...] = ()
    error: str = ""

    @property
    def readable_port_observers(self) -> tuple[ObserverProbe, ...]:
        """Return the port observers that were invoked."""
        return tuple(item for item in self.port_observers if item.invoked)

    @property
    def readable_vlan_manager_observers(self) -> tuple[ObserverProbe, ...]:
        """Return the VLAN manager observers that were invoked."""
        return tuple(item for item in self.vlan_manager_observers if item.invoked)


@dataclass(frozen=True)
class DeviceObserverDiscovery:
    """Qué expone un dispositivo, y qué procesos responden por nombre."""

    device_found: bool = False
    device_class_name: str = ""
    enumerated_members: tuple[str, ...] = ()
    processes_present: tuple[str, ...] = ()
    process_members: dict[str, tuple[str, ...]] = field(default_factory=dict)
    error: str = ""

    def __post_init__(self) -> None:
        """Normalize an omitted process map to an empty one."""
        if self.process_members is None:
            object.__setattr__(self, "process_members", {})
