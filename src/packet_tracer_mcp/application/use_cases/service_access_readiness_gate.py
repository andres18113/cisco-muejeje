"""The bounded operational-readiness gate in front of HTTP client requests.

One question, asked once per group, immediately before the first request that
depends on it: do the exact access ports of that path forward user frames
right now, and, for a path between two access switches, do forwarding trunks
join them in the path's VLAN. The observations are the ones the configuration
runtime already performs with registered readers, and the decisions are the
ones the domain already makes; this module only places them, bounds them and
remembers the answers for the rest of the invocation.

Four properties are deliberate.

Lazy, not staged. Readiness is observed when the first dependent expectation
becomes admissible, not at an earlier stage, because a sample taken before E6
applied would be answering about a different moment. A run whose HTTP
expectations are all blocked upstream therefore observes nothing at all.

Grouped, not per client. Four clients on one switch and VLAN cost one query,
and a thousand clients behind forty access switches cost forty access groups
and one continuity group per component. The memo lives for exactly one
invocation and is keyed by the group's complete identity and its dependency
revision: a relevant configuration change advances the revision and the next
dependent observes again. A result from an earlier run is never reused.

Dependency-local. A dependent names every group its path needs and is
admitted only when all of them admit it. A group that refuses blocks exactly
its dependents; every other dependent is decided by its own groups. When a
group refused only because some of its interfaces (or some of its pairs) never
forwarded while the last authoritative sample showed the others forwarding,
the gate asks once more, with a fresh bounded episode, about exactly that
forwarding subset. It is a different question with its own identity; it can
admit only the dependents it fully covers, and it never rescues the rest.

Fail-closed in every direction. A missing observer, an exhausted budget, an
observer that raised, a path the plan could not place and every refusing
dimension of a sample all produce the same kind of answer -- a named refusal
-- and none of them lets a request through. There is no argument, flag or
setting that turns the gate off.
"""

from __future__ import annotations

import ipaddress
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import replace
from typing import Protocol

from ...domain.enterprise.models.forwarding import AccessForwardingObservation
from ...domain.enterprise.models.routed_forwarding import (
    DeviceForwardingReading,
    RoutedForwardingObservation,
    RoutedForwardingRound,
)
from ...domain.enterprise.services.access_forwarding import (
    CAUSE_GROUP_DEADLINE_REACHED,
    access_forwarding_admission,
    access_forwarding_facts,
    forwarding_subset,
)
from ...domain.enterprise.services.routed_readiness import (
    ROUTED_DEADLINE,
    ROUTED_DRIFT,
    RoutedGroupResult,
    RoutedRequirement,
    RoutedVerdict,
    admitted_in_last_round,
    observed_routed_result,
    revoked_dependents,
    round_admits_all,
    routed_facts,
    routed_round_facts,
    routed_verdicts,
    unobserved_routed_result,
)
from ...domain.enterprise.services.service_access_readiness import (
    CAUSE_ANSWER_DOES_NOT_MATCH_REQUEST,
    CAUSE_BUDGET_EXHAUSTED,
    CAUSE_OBSERVATION_FAILED,
    CAUSE_OBSERVER_UNAVAILABLE,
    AccessReadinessGroupResult,
    AccessReadinessPlan,
    AccessReadinessRequirement,
    ContinuityGroupResult,
    ContinuityRequirement,
    GroupKey,
    ReadinessDependentResult,
    observed_continuity_result,
    observed_group_result,
    unobserved_continuity_result,
    unobserved_group_result,
    unplaced_group_result,
)
from ...domain.enterprise.services.trunk_continuity import (
    CONTINUITY_DEADLINE,
    TrunkContinuityObservation,
    TrunkContinuityRound,
    continuity_facts,
    joined_pairs,
    round_joins,
    trunk_continuity_verdicts,
)

#: Total wait and group ceilings of the legacy profile. The gate carries each
#: remaining allowance into the runtime and rechecks it after every read. A
#: plan with more groups derives its own ceilings from its group count; a
#: plan that fits these keeps exactly these.
READINESS_TOTAL_BUDGET_SECONDS = 120.0
READINESS_MAX_GROUPS = 4
READINESS_GROUP_DEADLINE_SECONDS = 30.0
READINESS_GROUP_MAX_SAMPLES = 31
READINESS_GROUP_INTERVAL_SECONDS = 1.0
#: Pages one readiness sample is sized for. Build 9.0.1.0858 prints `show
#: spanning-tree` of a 2950T-24 carrying VLANs 1 and 10 as two pages, with 7
#: and with 24 access rows (C31 attempt `e0a7dfe1`); one page is headroom.
READINESS_PAGE_ALLOWANCE = 3
#: What ONE sample may spend: `registered_read_call_ceiling(3)` of the executor
#: that performs the read, pinned to it by a contract test. The former six
#: came from a stub that never paginates; a clean two-page table costs seven,
#: so every sample of that attempt spent its last call on the continuation key.
READINESS_SAMPLE_CALLS = 16
#: What one episode's samples may spend TOGETHER, auxiliary read included.
#: This is the approved allowance every cost model was computed with (30
#: samples at six calls, plus one), and it is unchanged: the defect was how it
#: was split, not its size. A sample borrows up to `READINESS_SAMPLE_CALLS`
#: from it; a sample that finds less left is bounded by what is left.
READINESS_SAMPLE_ALLOWANCE = 6
READINESS_EPISODE_CALLS = 30 * READINESS_SAMPLE_ALLOWANCE + 1
#: One continuity episode: rounds over every switch of its component.
#: An invocation that acquires DHCP leases gets this much PER SWITCH read, as
#: routed episodes have per router: a round reads every switch in turn, and
#: SP-2 E14 at a72ad36 spent 30.2 s without finishing the fourth switch of one
#: component, so a fixed window refused DHCP for a path nobody had finished
#: reading. Every other invocation keeps the fixed window, because the
#: scalable HTTP cost model and the C31 charter pin are computed with it.
CONTINUITY_GROUP_DEADLINE_SECONDS = 30.0
CONTINUITY_MAX_ROUNDS = 31
CONTINUITY_INTERVAL_SECONDS = 1.0
#: The approved per-reading share of a continuity episode: the episode may
#: spend `CONTINUITY_MAX_ROUNDS * switches * 6` calls, one reading at most
#: `READINESS_SAMPLE_CALLS` of them.
CONTINUITY_READING_ALLOWANCE = 6


#: One routed-forwarding episode: rounds over every router of the group.
#: The window is this much PER ROUTER read: a round reads every router of
#: the group in turn, and LIVE at 6e5e527 one round over three routers took
#: 32.4 s (about 11 s per router), so a fixed window refused a correct
#: three-router path.
ROUTED_GROUP_DEADLINE_SECONDS = 30.0
#: Windows per router for an invocation that acquires DHCP leases. SP-2 E12
#: admitted three routers in its second round at 87.6 s of 90 s: at up to
#: about 19 s per router read, one base window holds no reliable second round.
DHCP_ROUTED_WINDOWS = 2
ROUTED_MAX_ROUNDS = 31
ROUTED_INTERVAL_SECONDS = 1.0
#: One routed reading is two registered reads (interfaces and routes), each
#: with the per-reading share continuity uses.
ROUTED_READING_ALLOWANCE = 2 * CONTINUITY_READING_ALLOWANCE

#: Episodes one group may take: its own, and at most one narrowed episode.
EPISODES_PER_GROUP = 2


def _extension_within(available: float) -> float:
    """Return the extension one observation may take from what it may spend.

    It is that time less the group's own window and one poll interval of
    margin, so a converged extension returns inside it.
    """
    return max(
        0.0,
        available - READINESS_GROUP_DEADLINE_SECONDS - READINESS_GROUP_INTERVAL_SECONDS,
    )


def continuity_window(requirement: ContinuityRequirement, *, per_switch: bool) -> float:
    """Return one component's window: fixed, or the base window per switch."""
    if not per_switch:
        return CONTINUITY_GROUP_DEADLINE_SECONDS
    return CONTINUITY_GROUP_DEADLINE_SECONDS * max(
        1, len(requirement.component.switch_device_ids)
    )


def routed_window(
    requirement: RoutedRequirement, *, acquires_dhcp: bool = False
) -> float:
    """Return one routed group's window: the base window per router it reads.

    An invocation that acquires DHCP leases has `DHCP_ROUTED_WINDOWS` of them.
    """
    windows = DHCP_ROUTED_WINDOWS if acquires_dhcp else 1
    return windows * ROUTED_GROUP_DEADLINE_SECONDS * max(1, len(requirement.device_ids))


def readiness_limits(
    plan: AccessReadinessPlan, *, acquires_dhcp: bool = False
) -> tuple[int, float]:
    """Derive the episode ceiling and total wait one plan may use.

    Every group may take its own full window and one narrowed window, so the
    ceiling is twice the group count and the total is that many windows,
    never less than the legacy values. A plan that fits the legacy ceilings
    gets exactly the legacy ceilings.
    """
    groups = plan.group_count
    return (
        max(READINESS_MAX_GROUPS, EPISODES_PER_GROUP * groups),
        max(
            READINESS_TOTAL_BUDGET_SECONDS,
            EPISODES_PER_GROUP
            * (
                len(plan.requirements) * READINESS_GROUP_DEADLINE_SECONDS
                + sum(
                    continuity_window(item, per_switch=acquires_dhcp)
                    for item in plan.continuity
                )
                + sum(
                    routed_window(item, acquires_dhcp=acquires_dhcp)
                    for item in plan.routed
                )
            ),
        ),
    )


class ReadinessNotRequired:
    """An explicit declaration that this caller needs no readiness gate.

    It exists so that "no gate" can never be the shape a call happens to have.
    The diagnostic qualification stages take their own forwarding evidence,
    record it in their immutable results and are budgeted for exactly the
    operations they declare; running the product gate inside them would add
    unbudgeted queries and a second, differently scoped forwarding claim. Those
    callers say so here, with a reason, and any new caller has to decide rather
    than inherit a default.
    """

    def __init__(self, reason: str) -> None:
        """Record why this caller performs no gated readiness observation."""
        if not reason:
            raise ValueError("a readiness exemption must state its reason")
        self.reason = reason


class ReadinessGateConsumed(RuntimeError):
    """A readiness gate was offered to a second application."""


class AccessForwardingObserver(Protocol):
    """The port one bounded switch/VLAN forwarding observation needs."""

    def observe_access_forwarding(
        self,
        device_name: str,
        vlan_id: int,
        interfaces: Sequence[str],
        *,
        remaining_seconds: float,
        max_samples: int,
        deadline_seconds: float,
        interval_seconds: float,
        sample_calls: int,
        episode_calls: int,
        extension_seconds: float = 0.0,
    ) -> AccessForwardingObservation:
        """Observe one exact group with the caller's remaining time and policy.

        `extension_seconds` is the wall-clock allowance this gate offers for
        one simulation-time extension after the group window; zero offers none.
        """


class TrunkContinuityObserver(Protocol):
    """The port one bounded trunk continuity observation needs."""

    def observe_trunk_continuity(
        self,
        switches: Sequence[tuple[str, Sequence[str]]],
        vlan_id: int,
        *,
        settled: Callable[[TrunkContinuityRound], bool],
        remaining_seconds: float,
        max_rounds: int,
        deadline_seconds: float,
        interval_seconds: float,
        sample_calls: int,
        episode_calls: int,
    ) -> TrunkContinuityObservation:
        """Read every listed switch per round until `settled` or the window ends."""


class RoutedForwardingObserver(Protocol):
    """The port one bounded routed-forwarding observation needs."""

    def observe_routed_forwarding(
        self,
        devices: Sequence[str],
        *,
        settled: Callable[[RoutedForwardingRound], bool],
        remaining_seconds: float,
        max_rounds: int,
        deadline_seconds: float,
        interval_seconds: float,
        sample_calls: int,
        episode_calls: int,
    ) -> RoutedForwardingObservation:
        """Read every listed router per round until `settled` or the window ends."""


class _NarrowedResult:
    """A refused group and the fresh episode about its forwarding subset.

    Each dependent the narrowed episode covered takes that episode's verdict;
    every other dependent keeps the refusal of the first episode. Both
    observations are reported, the narrowed one marked as such.
    """

    def __init__(self, first, second) -> None:
        self.first = first
        self.second = second
        self._narrowed = {item.expectation_id for item in second.dependents}
        narrowed = {item.expectation_id: item for item in second.dependents}
        self.dependents = tuple(
            narrowed.get(item.expectation_id, item) for item in first.dependents
        )

    def source(self, expectation_id: str):
        """Return the observation whose verdict one dependent takes."""
        return self.second if expectation_id in self._narrowed else self.first


_ObservedResult = AccessReadinessGroupResult | ContinuityGroupResult | RoutedGroupResult
_GroupResult = _ObservedResult | _NarrowedResult


class ServiceAccessReadinessGate:
    """Decide, once per group, whether its dependent requests may run."""

    def __init__(
        self,
        plan: AccessReadinessPlan,
        observer: AccessForwardingObserver | None,
        *,
        clock: Callable[[], float],
        device_names: Mapping[str, str] | None = None,
        total_budget_seconds: float | None = None,
        max_groups: int | None = None,
        continuity_observer: TrunkContinuityObserver | None = None,
        routed_observer: RoutedForwardingObserver | None = None,
        acquires_dhcp: bool = False,
    ) -> None:
        """Bind the gate to one derived plan without observing anything yet."""
        derived_groups, derived_seconds = readiness_limits(
            plan, acquires_dhcp=acquires_dhcp
        )
        self._acquires_dhcp = acquires_dhcp
        self._plan = plan
        self._observer = observer
        self._continuity_observer = continuity_observer
        self._clock = clock
        self._device_names = dict(device_names or {})
        self._total_budget_seconds = float(
            derived_seconds if total_budget_seconds is None else total_budget_seconds
        )
        self._max_groups = int(derived_groups if max_groups is None else max_groups)
        self._started: float | None = None
        self._observed_groups = 0
        self._results: dict[GroupKey, _GroupResult] = {}
        self._superseded: list[_GroupResult] = []
        self._revisions: dict[GroupKey, int] = {}
        #: Observer calls per group identity; the n-th is episode `ordinal` n.
        self._episodes: dict[GroupKey, int] = {}
        #: Per observation, keyed by the identity of the result object the
        #: gate keeps for the rest of the invocation, the expectations it
        #: decided and the group revision each decision was taken at.
        self._decided: dict[int, dict[str, int]] = {}
        self._verdicts: dict[str, ReadinessDependentResult] = {}
        self._requirements = {item.key: item for item in plan.requirements}
        self._continuity = {item.key: item for item in plan.continuity}
        self._routed = {item.key: item for item in plan.routed}
        self._dhcp_by_client: dict[str, list] = {}
        self._dhcp_groups_by_client: dict[str, set[GroupKey]] = {}
        self._bound_leases: dict[str, str] = {}
        for group in plan.routed:
            for item in group.dependents:
                if item.client_network:
                    self._dhcp_by_client.setdefault(item.client_device_id, []).append(
                        item
                    )
                    self._dhcp_groups_by_client.setdefault(
                        item.client_device_id, set()
                    ).add(group.key)
        self._unbound = {
            item.expectation_id: item
            for group in plan.routed
            for item in group.dependents
            if item.client_network and not item.client_ipv4
        }
        self._routed_observer = routed_observer
        #: The newest AUTHORITATIVE reading of each router, by semantic id.
        self._latest_readings: dict[str, DeviceForwardingReading] = {}
        #: Admitted dependents a later reading refuted, with the refuting cause.
        self._revoked: dict[str, str] = {}
        #: Shared facts and references for the first contradiction per dependent.
        self._revocation_evidence: list[dict[str, object]] = []
        self._revocation_sources: dict[str, dict[str, object]] = {}
        self._unplaced_recorded = False
        self._consumed = False
        self.observations: list[tuple[str, int, tuple[str, ...]]] = []

    @property
    def limits(self) -> tuple[int, float]:
        """Return the group ceiling and total wait this gate enforces."""
        return self._max_groups, self._total_budget_seconds

    def bind_verified_lease(
        self, client_device_id: str, ipv4: str, netmask: str
    ) -> None:
        """Bind one verified DHCP client's address without rebuilding all groups."""
        candidates = self._dhcp_by_client.get(client_device_id, ())
        if not candidates:
            raise ValueError("client has no routed DHCP dependency")
        try:
            address = ipaddress.IPv4Address(ipv4)
            networks = {
                ipaddress.IPv4Network(item.client_network, strict=True)
                for item in candidates
            }
        except ValueError as exc:
            raise ValueError("lease address or network is invalid") from exc
        if any(
            netmask != str(network.netmask)
            or address not in network
            or address in (network.network_address, network.broadcast_address)
            for network in networks
        ):
            raise ValueError("lease is outside its selected routed network")
        prior = self._bound_leases.get(client_device_id)
        if prior is not None:
            if prior != ipv4:
                raise ValueError("routed lease identity changed within the invocation")
            return
        self._bound_leases[client_device_id] = ipv4
        for item in candidates:
            self._unbound.pop(item.expectation_id, None)
        for key in self._dhcp_groups_by_client[client_device_id]:
            if key not in self._results:
                continue
            self._superseded.append(self._results.pop(key))
            self._revisions[key] = self.revision(key) + 1
            for item in self._routed[key].dependents:
                self._verdicts.pop(item.expectation_id, None)

    def requires_lease_binding(self, client_device_id: str) -> bool:
        """Whether this invocation has a routed DHCP dependent for one client."""
        return client_device_id in self._dhcp_by_client

    def _bound_routed(self, requirement: RoutedRequirement) -> RoutedRequirement:
        """Materialize current exact-IP dependents once when a group is read."""
        if not any(
            item.client_device_id in self._bound_leases
            for item in requirement.dependents
        ):
            return requirement
        return replace(
            requirement,
            dependents=tuple(
                replace(item, client_ipv4=self._bound_leases[item.client_device_id])
                if item.client_network and item.client_device_id in self._bound_leases
                else item
                for item in requirement.dependents
            ),
        )

    def begin_invocation(self) -> None:
        """Claim this gate for one application, and refuse a second.

        The memo exists so one grouped query serves every client of a group
        inside ONE application. Across applications it would be a stale
        verdict about a moment whose identity and state may have changed, so a
        second claim is refused loudly instead of answered from the cache.
        """
        if self._consumed:
            raise ReadinessGateConsumed(
                "a readiness gate serves one application; build a fresh one"
            )
        self._consumed = True

    def decide(self, expectation_id: str) -> ReadinessDependentResult | None:
        """Return the readiness verdict for one expectation, observing if needed.

        Returns `None` when the expectation is not gated at all, which is the
        only way a caller proceeds without a verdict.
        """
        unbound = self._unbound.get(expectation_id)
        if unbound is not None:
            return ReadinessDependentResult(
                expectation_id=expectation_id,
                service_id=unbound.service_id,
                kind=str(getattr(unbound.kind, "value", unbound.kind)),
                client_device_id=unbound.client_device_id,
                host_device_id=unbound.host_device_id,
                interfaces=(),
                admitted=False,
                cause="dhcp_lease_not_bound",
            )
        if expectation_id in self._verdicts:
            return self._verdicts[expectation_id]
        if expectation_id in self._revoked:
            revoked = self._revoked_verdict(expectation_id)
            if revoked is not None:
                self._verdicts[expectation_id] = revoked
                return revoked
        keys = self._plan.groups_by_expectation.get(expectation_id)
        if not keys:
            unplaced = [
                item
                for item in self._plan.unplaced
                if item.expectation_id == expectation_id
            ]
            if not unplaced:
                return None
            if not self._unplaced_recorded:
                self._unplaced_recorded = True
                for dependent in unplaced_group_result(self._plan.unplaced).dependents:
                    self._verdicts[dependent.expectation_id] = dependent
            return self._verdicts.get(expectation_id)
        verdicts: list[tuple[GroupKey, ReadinessDependentResult]] = []
        for key in keys:
            result = self._group(key)
            if result is None:
                return None
            verdict = _verdict_of(result, expectation_id)
            if verdict is None:
                return None
            # The record names the one observation this decision used and the
            # revision it was taken at, so evidence can bind the permission
            # to that episode and nothing earlier or later.
            source = (
                result.source(expectation_id)
                if isinstance(result, _NarrowedResult)
                else result
            )
            self._decided.setdefault(id(source), {})[expectation_id] = self.revision(
                key
            )
            verdicts.append((key, verdict))
            if not verdict.admitted:
                # The first refusing group decides; groups after it are not
                # observed for this dependent, because nothing they say can
                # admit it. They stay available to other dependents.
                break
        combined = _combined(verdicts, self._label)
        if combined.admitted and expectation_id in self._revoked:
            # A later routed episode, taken while this dependent's other
            # groups were being observed, refuted its chain.
            revoked = self._revoked_verdict(expectation_id)
            if revoked is not None:
                combined = revoked
        self._verdicts[expectation_id] = combined
        return combined

    def invalidate_devices(self, device_ids: Iterable[str]) -> None:
        """Advance the revision of every group a changed device belongs to.

        The superseded result stays in the report; the next dependent of the
        group observes again, and a verdict already used is not rewritten.
        """
        changed = set(device_ids)
        if not changed:
            return
        for key, result in list(self._results.items()):
            if not changed & self._devices(key):
                continue
            self._superseded.append(result)
            del self._results[key]
            self._revisions[key] = self._revisions.get(key, 0) + 1
            for expectation_id, keys in self._plan.groups_by_expectation.items():
                if key in keys:
                    self._verdicts.pop(expectation_id, None)

    def revision(self, key: GroupKey) -> int:
        """Return how many times one group's memo was invalidated."""
        return self._revisions.get(key, 0)

    def rows(self) -> list[dict[str, object]]:
        """Return the public readiness rows, including groups never reached.

        A group whose dependents were all blocked upstream is reported as
        never observed rather than omitted, so the report says what the run did
        not ask as clearly as what it did. Superseded observations are kept
        ahead of the ones that replaced them.
        """
        recorded: list[_GroupResult] = [*self._superseded, *self._results.values()]
        for requirement in self._plan.requirements:
            if requirement.key not in self._results:
                recorded.append(
                    unobserved_group_result(
                        requirement, cause="dependent_never_became_admissible"
                    )
                )
        for continuity in self._plan.continuity:
            if continuity.key not in self._results:
                recorded.append(
                    unobserved_continuity_result(
                        continuity, cause="dependent_never_became_admissible"
                    )
                )
        for routed in self._routed.values():
            if routed.key not in self._results:
                recorded.append(
                    unobserved_routed_result(
                        self._bound_routed(routed),
                        cause="dependent_never_became_admissible",
                    )
                )
        if self._plan.unplaced:
            recorded.append(unplaced_group_result(self._plan.unplaced))
        rows: list[dict[str, object]] = []
        revocations = [
            {"expectation_id": key, "cause": cause, **self._revocation_sources[key]}
            for key, cause in sorted(self._revoked.items())
        ]
        for item in recorded:
            if isinstance(item, _NarrowedResult):
                rows.append(self._rendered(item.first))
                second = self._rendered(item.second)
                second["narrowed_from_group"] = True
                rows.append(second)
            else:
                rows.append(self._rendered(item))
        if revocations:
            rows.append(
                {
                    "kind": "routed_revocations",
                    "revoked": revocations,
                    "evidence": list(self._revocation_evidence),
                }
            )
        return rows

    def _rendered(self, result: _ObservedResult) -> dict[str, object]:
        """Render one observation, marking the dependents it decided."""
        row = result.as_row()
        decided = self._decided.get(id(result))
        if decided:
            for dependent in row["dependents"]:
                revision = decided.get(dependent["expectation_id"])
                if revision is not None:
                    dependent["decision"] = {"revision": revision}
        return row

    # -- internals ------------------------------------------------------------

    def _label(self, key: GroupKey) -> str:
        if key in self._routed:
            return f"routed_forwarding:{key[1]}>{key[2]}"
        if key in self._continuity:
            return f"trunk_continuity:{key[1]}"
        requirement = self._requirements.get(key)
        name = (
            self._device_names.get(
                requirement.switch_device_id, requirement.switch_device_name
            )
            if requirement is not None
            else ""
        )
        return f"access:{name}:{key[1]}"

    def _devices(self, key: GroupKey) -> set[str]:
        if key in self._routed:
            return set(self._routed[key].device_ids)
        if key in self._continuity:
            return set(self._continuity[key].component.switch_device_ids)
        requirement = self._requirements.get(key)
        if requirement is None:
            return set()
        devices = {requirement.switch_device_id}
        for dependent in requirement.dependents:
            devices.update(
                item
                for item in (dependent.client_device_id, dependent.host_device_id)
                if item
            )
        return devices

    def _group(self, key: GroupKey) -> _GroupResult | None:
        if key in self._results:
            return self._results[key]
        if key in self._requirements:
            result: _GroupResult = self._access_group(self._requirements[key])
        elif key in self._continuity:
            result = self._continuity_group(self._continuity[key])
        elif key in self._routed:
            result = self._routed_group(self._routed[key])
        else:
            return None
        self._results[key] = result
        return result

    def _access_group(self, requirement: AccessReadinessRequirement) -> _GroupResult:
        """Observe one access group, and narrow once if its subset forwarded."""
        first, observation = self._observe(requirement)
        if first.admitted or observation is None:
            return first
        subset = set(forwarding_subset(observation))
        covered = tuple(
            item
            for item in requirement.dependents
            if item.interfaces
            and not item.unresolved_endpoint_ids
            and set(item.interfaces) <= subset
        )
        if not covered or len(subset) >= len(requirement.interfaces):
            return first
        narrowed = replace(
            requirement,
            interfaces=tuple(item for item in requirement.interfaces if item in subset),
            dependents=covered,
        )
        second, _ = self._observe(narrowed, narrowed=True)
        return _NarrowedResult(first, second)

    def _continuity_group(self, requirement: ContinuityRequirement) -> _GroupResult:
        """Observe one component, and narrow once to the pairs it joined."""
        first, observation = self._observe_continuity(requirement)
        if first.status == "admitted" or observation is None:
            return first
        pairs = sorted(
            {
                (item.client_switch_id, item.host_switch_id)
                for item in requirement.dependents
            }
        )
        names = self._switch_names(requirement)
        joined = set(joined_pairs(requirement.component, names, observation, pairs))
        covered = tuple(
            item
            for item in requirement.dependents
            if (item.client_switch_id, item.host_switch_id) in joined
        )
        if not covered or len(joined) >= len(pairs):
            return first
        second, _ = self._observe_continuity(
            replace(requirement, dependents=covered), narrowed=True
        )
        return _NarrowedResult(first, second)

    def _switch_names(self, requirement: ContinuityRequirement) -> dict[str, str]:
        component = requirement.component
        return {
            switch_id: self._device_names.get(switch_id, name)
            for switch_id, name in zip(
                component.switch_device_ids, component.switch_device_names, strict=True
            )
        }

    def _episode(self, key: GroupKey, *, narrowed: bool) -> dict[str, object]:
        """Return the identity of one observer call about to be made for a group.

        The acceptance composition labels that call's dispatches with the same
        per-group ordinal, so a record row names the ledger positions it came
        from.
        """
        self._episodes[key] = self._episodes.get(key, 0) + 1
        return {
            "ordinal": self._episodes[key],
            "revision": self.revision(key),
            "narrowed": narrowed,
        }

    def _admit_group(self) -> tuple[float, str]:
        """Return the remaining total budget, or the reason no group may start."""
        if self._started is None:
            self._started = self._clock()
        if self._observed_groups >= self._max_groups:
            return 0.0, f"{CAUSE_BUDGET_EXHAUSTED}:groups={self._max_groups}"
        remaining = self._total_budget_seconds - (self._clock() - self._started)
        if remaining <= 0:
            return 0.0, (
                f"{CAUSE_BUDGET_EXHAUSTED}:seconds={self._total_budget_seconds:g}"
            )
        return remaining, ""

    def _continuity_window(self, requirement: ContinuityRequirement) -> float:
        """Return one component's window under this invocation's sizing."""
        return continuity_window(requirement, per_switch=self._acquires_dhcp)

    def _routed_window(self, requirement: RoutedRequirement) -> float:
        """Return one routed group's window under this invocation's sizing."""
        return routed_window(requirement, acquires_dhcp=self._acquires_dhcp)

    def _owed_seconds(self, key: GroupKey) -> float:
        """Return the first windows still owed to every other unobserved group."""
        return (
            sum(
                READINESS_GROUP_DEADLINE_SECONDS
                for other in self._requirements
                if other != key and other not in self._results
            )
            + sum(
                self._continuity_window(requirement)
                for other, requirement in self._continuity.items()
                if other != key and other not in self._results
            )
            + sum(
                self._routed_window(requirement)
                for other, requirement in self._routed.items()
                if other != key and other not in self._results
            )
        )

    def _available_seconds(
        self,
        key: GroupKey,
        remaining: float,
        *,
        first: bool,
        window: float = READINESS_GROUP_DEADLINE_SECONDS,
    ) -> float:
        """Return what one observation of this group may spend.

        A group's first observation always keeps its own window, as it did
        before any reservation existed. Anything beyond that -- an extension,
        or a narrowed episode after one -- may use only what is not owed to
        the first window of every other group not yet observed, so it can
        never take a later group's first window.
        """
        reserved = remaining - self._owed_seconds(key)
        return max(min(remaining, window), reserved) if first else reserved

    def _extension_allowance(self, key: GroupKey, remaining: float) -> float:
        """Return what a group's first observation may spend on an extension."""
        return _extension_within(self._available_seconds(key, remaining, first=True))

    def _observe(
        self, requirement: AccessReadinessRequirement, *, narrowed: bool = False
    ) -> tuple[AccessReadinessGroupResult, AccessForwardingObservation | None]:
        """Take one bounded observation episode, or name why it took none."""
        if self._observer is None:
            return (
                unobserved_group_result(requirement, cause=CAUSE_OBSERVER_UNAVAILABLE),
                None,
            )
        remaining, refused = self._admit_group()
        if refused:
            return unobserved_group_result(requirement, cause=refused), None
        available = self._available_seconds(
            requirement.key, remaining, first=not narrowed
        )
        if available <= 0:
            # Whatever is left is owed to other groups' first windows.
            return (
                unobserved_group_result(
                    requirement,
                    cause=f"{CAUSE_BUDGET_EXHAUSTED}:reserved_for_other_groups",
                ),
                None,
            )
        group_started = self._clock()
        switch_name = self._device_names.get(
            requirement.switch_device_id, requirement.switch_device_name
        )
        self._observed_groups += 1
        self.observations.append(
            (switch_name, requirement.vlan_id, requirement.interfaces)
        )
        episode = self._episode(requirement.key, narrowed=narrowed)
        result, observation = self._observed(
            requirement, switch_name, available, group_started
        )
        return replace(result, episode=episode), observation

    def _observed(
        self,
        requirement: AccessReadinessRequirement,
        switch_name: str,
        available: float,
        group_started: float,
    ) -> tuple[AccessReadinessGroupResult, AccessForwardingObservation | None]:
        """Call the observer once and judge what it returned.

        `available` is what this observation may spend; nothing here reaches
        past it, and a converged extension is timely only inside it.
        """
        allowance = _extension_within(available)
        try:
            observation = self._observer.observe_access_forwarding(
                switch_name,
                requirement.vlan_id,
                list(requirement.interfaces),
                remaining_seconds=available,
                max_samples=READINESS_GROUP_MAX_SAMPLES,
                deadline_seconds=READINESS_GROUP_DEADLINE_SECONDS,
                interval_seconds=READINESS_GROUP_INTERVAL_SECONDS,
                sample_calls=READINESS_SAMPLE_CALLS,
                episode_calls=READINESS_EPISODE_CALLS,
                extension_seconds=allowance,
            )
        except Exception as exc:
            # An observer that raised observed nothing. That is the absence of
            # a sample, not a negative one, and it authorizes nothing either.
            return (
                unobserved_group_result(
                    requirement,
                    cause=f"{CAUSE_OBSERVATION_FAILED}:{type(exc).__name__}",
                ),
                None,
            )
        # A result after the group window is timely only through a converged
        # extension that stayed within the allowance offered here, and never
        # past the time still owed to the other groups.
        extension = observation.extension
        extended = (
            extension.converged
            and allowance > 0
            and extension.allowance_seconds == allowance
            and 0 < extension.wall_cap_seconds <= allowance
        )
        window = (
            available if extended else min(available, READINESS_GROUP_DEADLINE_SECONDS)
        )
        if self._clock() - group_started >= window:
            # The rows remain available, but the product deadline is a closed
            # permission boundary even if an observer returned a late FWD.
            # This is the PARENT bound closing, which is not a claim that the
            # sample was late: a cause the observer already named is more
            # specific than this one, so it is kept.
            observation = replace(
                observation,
                deadline_reached=True,
                deadline_cause=(
                    observation.deadline_cause or CAUSE_GROUP_DEADLINE_REACHED
                ),
            )
        mismatch = _envelope_mismatch(observation, switch_name, requirement)
        if mismatch:
            # A sample was taken, but not of this group. Treating it as a
            # refusal would say something about these ports; it says nothing.
            return (
                unobserved_group_result(
                    requirement,
                    cause=f"{CAUSE_ANSWER_DOES_NOT_MATCH_REQUEST}:{mismatch}",
                ),
                None,
            )
        admission = access_forwarding_admission(observation)
        return (
            observed_group_result(
                requirement,
                admitted=admission.admitted,
                dimension=admission.dimension,
                causes=admission.causes,
                sample=access_forwarding_facts(observation, admission),
                forwarding_interfaces=admission.forwarding_interfaces,
            ),
            observation,
        )

    def _observe_continuity(
        self, requirement: ContinuityRequirement, *, narrowed: bool = False
    ) -> tuple[ContinuityGroupResult, TrunkContinuityObservation | None]:
        """Take one bounded continuity episode over one component."""
        if self._continuity_observer is None:
            return (
                unobserved_continuity_result(
                    requirement, cause=CAUSE_OBSERVER_UNAVAILABLE
                ),
                None,
            )
        remaining, refused = self._admit_group()
        if refused:
            return unobserved_continuity_result(requirement, cause=refused), None
        available = self._available_seconds(
            requirement.key,
            remaining,
            first=not narrowed,
            window=self._continuity_window(requirement),
        )
        if available <= 0:
            # Whatever is left is owed to other groups' first windows.
            return (
                unobserved_continuity_result(
                    requirement,
                    cause=f"{CAUSE_BUDGET_EXHAUSTED}:reserved_for_other_groups",
                ),
                None,
            )
        component = requirement.component
        names = self._switch_names(requirement)
        by_switch = component.interfaces_by_switch()
        switches = [
            (names[switch_id], by_switch.get(switch_id, ()))
            for switch_id in component.switch_device_ids
        ]
        pairs = sorted(
            {
                (item.client_switch_id, item.host_switch_id)
                for item in requirement.dependents
            }
        )
        group_started = self._clock()
        self._observed_groups += 1
        self.observations.append(
            (
                "trunk_continuity",
                component.vlan_id,
                tuple(name for name, _ in switches),
            )
        )
        episode = self._episode(requirement.key, narrowed=narrowed)
        result, observation = self._observed_continuity(
            requirement, names, switches, pairs, available, group_started
        )
        return replace(result, episode=episode), observation

    def _observed_continuity(
        self,
        requirement: ContinuityRequirement,
        names: Mapping[str, str],
        switches: Sequence[tuple[str, Sequence[str]]],
        pairs: Sequence[tuple[str, str]],
        remaining: float,
        group_started: float,
    ) -> tuple[ContinuityGroupResult, TrunkContinuityObservation | None]:
        """Call the continuity observer once and judge what it returned."""
        component = requirement.component
        try:
            observation = self._continuity_observer.observe_trunk_continuity(
                switches,
                component.vlan_id,
                settled=lambda round_: round_joins(component, names, round_, pairs),
                remaining_seconds=remaining,
                max_rounds=CONTINUITY_MAX_ROUNDS,
                deadline_seconds=self._continuity_window(requirement),
                interval_seconds=CONTINUITY_INTERVAL_SECONDS,
                sample_calls=READINESS_SAMPLE_CALLS,
                episode_calls=(
                    CONTINUITY_MAX_ROUNDS * len(switches) * CONTINUITY_READING_ALLOWANCE
                ),
            )
        except Exception as exc:
            return (
                unobserved_continuity_result(
                    requirement,
                    cause=f"{CAUSE_OBSERVATION_FAILED}:{type(exc).__name__}",
                ),
                None,
            )
        requested = tuple(name for name, _ in switches)
        if (
            observation.vlan_id != component.vlan_id
            or observation.switch_names != requested
        ):
            return (
                unobserved_continuity_result(
                    requirement,
                    cause=f"{CAUSE_ANSWER_DOES_NOT_MATCH_REQUEST}:continuity",
                ),
                None,
            )
        late = self._clock() - group_started >= min(
            remaining, self._continuity_window(requirement)
        ) and not (observation.rounds and _joined_before_window(observation))
        verdicts = {
            (item.client_switch_id, item.host_switch_id): (
                (False, CONTINUITY_DEADLINE, CAUSE_GROUP_DEADLINE_REACHED)
                if late
                else (item.admitted, item.dimension, item.cause)
            )
            for item in trunk_continuity_verdicts(component, names, observation, pairs)
        }
        return (
            observed_continuity_result(
                requirement,
                verdicts=verdicts,
                sample=continuity_facts(component, names, observation),
            ),
            observation,
        )

    # -- routed forwarding ------------------------------------------------

    def _revoked_verdict(self, expectation_id: str) -> ReadinessDependentResult | None:
        """Return the refusal of a dependent whose admitted chain was refuted."""
        for key in self._plan.groups_by_expectation.get(expectation_id, ()):
            requirement = self._routed.get(key)
            if requirement is None:
                continue
            dependent = next(
                (
                    item
                    for item in requirement.dependents
                    if item.expectation_id == expectation_id
                ),
                None,
            )
            if dependent is None:
                continue
            return ReadinessDependentResult(
                expectation_id=expectation_id,
                service_id=dependent.service_id,
                kind=str(getattr(dependent.kind, "value", dependent.kind)),
                client_device_id=dependent.client_device_id,
                host_device_id=dependent.host_device_id,
                interfaces=(),
                admitted=False,
                cause=(
                    f"{self._label(key)}:{ROUTED_DRIFT}:{self._revoked[expectation_id]}"
                ),
            )
        return None

    def _routed_names(self, requirement: RoutedRequirement) -> dict[str, str]:
        return {
            device_id: self._device_names.get(device_id, device_id)
            for device_id in requirement.device_ids
        }

    def _routed_group(self, requirement: RoutedRequirement) -> _GroupResult:
        """Observe one segment pair, excluding clients with no verified lease."""
        requirement = self._bound_routed(requirement)
        active = tuple(
            item
            for item in requirement.dependents
            if not item.client_network or item.client_ipv4
        )
        if not active:
            return unobserved_routed_result(requirement, cause="dhcp_lease_not_bound")
        if len(active) != len(requirement.dependents):
            requirement = replace(requirement, dependents=active)
        first, observation = self._observe_routed(requirement)
        if first.status == "admitted" or observation is None:
            return first
        names = self._routed_names(requirement)
        forwarding = set(admitted_in_last_round(requirement, observation, names))
        covered = tuple(
            item for item in requirement.dependents if item.expectation_id in forwarding
        )
        if not covered or len(covered) >= len(requirement.dependents):
            return first
        second, _ = self._observe_routed(
            replace(requirement, dependents=covered), narrowed=True, prior=first
        )
        return _NarrowedResult(first, second)

    def _observe_routed(
        self,
        requirement: RoutedRequirement,
        *,
        narrowed: bool = False,
        prior: RoutedGroupResult | None = None,
    ) -> tuple[RoutedGroupResult, RoutedForwardingObservation | None]:
        """Take one bounded routed episode over one group's routers."""
        if self._routed_observer is None:
            return (
                unobserved_routed_result(requirement, cause=CAUSE_OBSERVER_UNAVAILABLE),
                None,
            )
        remaining, refused = self._admit_group()
        if refused:
            return unobserved_routed_result(requirement, cause=refused), None
        available = self._available_seconds(
            requirement.key,
            remaining,
            first=not narrowed,
            window=self._routed_window(requirement),
        )
        if available <= 0:
            return (
                unobserved_routed_result(
                    requirement,
                    cause=f"{CAUSE_BUDGET_EXHAUSTED}:reserved_for_other_groups",
                ),
                None,
            )
        names = self._routed_names(requirement)
        devices = [names[item] for item in requirement.device_ids]
        group_started = self._clock()
        self._observed_groups += 1
        self.observations.append((requirement.purpose, 0, tuple(devices)))
        episode = self._episode(requirement.key, narrowed=narrowed)
        try:
            observation = self._routed_observer.observe_routed_forwarding(
                devices,
                settled=lambda round_: round_admits_all(requirement, round_, names),
                remaining_seconds=available,
                max_rounds=ROUTED_MAX_ROUNDS,
                deadline_seconds=self._routed_window(requirement),
                interval_seconds=ROUTED_INTERVAL_SECONDS,
                sample_calls=READINESS_SAMPLE_CALLS,
                episode_calls=ROUTED_MAX_ROUNDS
                * len(devices)
                * ROUTED_READING_ALLOWANCE,
            )
        except Exception as exc:
            return (
                replace(
                    unobserved_routed_result(
                        requirement,
                        cause=f"{CAUSE_OBSERVATION_FAILED}:{type(exc).__name__}",
                    ),
                    episode=episode,
                ),
                None,
            )
        if tuple(observation.device_names) != tuple(devices):
            return (
                replace(
                    unobserved_routed_result(
                        requirement,
                        cause=f"{CAUSE_ANSWER_DOES_NOT_MATCH_REQUEST}:routed",
                    ),
                    episode=episode,
                ),
                None,
            )
        late = self._clock() - group_started >= min(
            available, self._routed_window(requirement)
        ) and not (observation.rounds and _routed_before_window(observation))
        verdicts = routed_verdicts(requirement, observation, names)
        if late:
            verdicts = {
                key: RoutedVerdict(False, ROUTED_DEADLINE, CAUSE_GROUP_DEADLINE_REACHED)
                for key in verdicts
            }
        result = observed_routed_result(
            requirement,
            verdicts=verdicts,
            sample=routed_facts(requirement, observation, names),
        )
        self._record_routed_readings(requirement, observation, names, episode, prior)
        return replace(result, episode=episode), observation

    def _record_routed_readings(
        self,
        requirement: RoutedRequirement,
        observation: RoutedForwardingObservation,
        names: Mapping[str, str],
        episode: Mapping[str, object],
        prior: RoutedGroupResult | None,
    ) -> None:
        """Keep the newest authoritative readings and withdraw refuted permits.

        Every other routed group already observed in this invocation is asked
        again about the routers this episode re-read, for its dependents that
        have not received a verdict yet. A refutation is sticky.
        """
        ids = {name: device_id for device_id, name in names.items()}
        for round_ in observation.rounds:
            observed_names = [reading.device_name for reading in round_.readings]
            if (
                not round_.complete
                or len(observed_names) != len(names)
                or set(observed_names) != set(names.values())
            ):
                continue
            changed: set[str] = set()
            for reading in round_.readings:
                device_id = ids.get(reading.device_name)
                if device_id is not None and reading.authoritative:
                    self._latest_readings[device_id] = reading
                    changed.add(device_id)
            if not changed:
                continue
            earlier: list[tuple[GroupKey, _GroupResult]] = [
                (key, result)
                for key, result in self._results.items()
                if key != requirement.key and key in self._routed
            ]
            if prior is not None:
                earlier.append((requirement.key, prior))
            for _key, result in earlier:
                candidates = (
                    (result.first, result.second)
                    if isinstance(result, _NarrowedResult)
                    else (result,)
                )
                for candidate in candidates:
                    if not isinstance(candidate, RoutedGroupResult):
                        continue
                    pending = {
                        item.expectation_id
                        for item in candidate.dependents
                        if item.expectation_id not in self._verdicts
                        and item.expectation_id not in self._revoked
                    }
                    refuted = revoked_dependents(
                        candidate, self._latest_readings, changed, pending
                    )
                    if not refuted:
                        continue
                    affected = tuple(
                        item
                        for item in candidate.requirement.dependents
                        if item.expectation_id in refuted
                    )
                    evidence_ref = len(self._revocation_evidence)
                    self._revocation_evidence.append(
                        {
                            "source_group": list(requirement.key),
                            "admitted_group": list(candidate.key),
                            "episode": dict(episode),
                            "round": round_.index,
                            "elapsed_ms": round_.elapsed_ms,
                            "changed_devices": sorted(changed),
                            "devices": routed_round_facts(
                                affected, round_, names, device_ids=changed
                            ),
                        }
                    )
                    for expectation_id, cause in refuted.items():
                        self._revoked[expectation_id] = cause
                        self._revocation_sources[expectation_id] = {
                            "source_group": list(requirement.key),
                            "admitted_group": list(candidate.key),
                            "episode": dict(episode),
                            "round": round_.index,
                            "router": cause.split(":", 2)[1],
                            "order": len(self._revoked),
                            "evidence_ref": evidence_ref,
                        }


def _routed_before_window(observation: RoutedForwardingObservation) -> bool:
    """Whether the deciding round ended inside the observer's own window."""
    deciding = observation.rounds[-1]
    return deciding.complete and not any(
        item.after_deadline for item in deciding.readings
    )


def _joined_before_window(observation: TrunkContinuityObservation) -> bool:
    """Whether the deciding round ended inside the observer's own window."""
    deciding = observation.rounds[-1]
    return deciding.complete and not any(
        item.after_deadline for item in deciding.readings
    )


def _verdict_of(
    result: _GroupResult, expectation_id: str
) -> ReadinessDependentResult | None:
    """Return one dependent's verdict from one group, as an access verdict."""
    for dependent in result.dependents:
        if dependent.expectation_id != expectation_id:
            continue
        if isinstance(dependent, ReadinessDependentResult):
            return dependent
        return ReadinessDependentResult(
            expectation_id=dependent.expectation_id,
            service_id=dependent.service_id,
            kind=dependent.kind,
            client_device_id=dependent.client_device_id,
            host_device_id=dependent.host_device_id,
            interfaces=(),
            admitted=dependent.admitted,
            cause=dependent.cause,
        )
    return None


def _combined(
    verdicts: Sequence[tuple[GroupKey, ReadinessDependentResult]],
    label: Callable[[GroupKey], str],
) -> ReadinessDependentResult:
    """Combine one dependent's group verdicts; one group is itself unchanged."""
    if len(verdicts) == 1:
        return verdicts[0][1]
    first = verdicts[0][1]
    refused = next(((key, item) for key, item in verdicts if not item.admitted), None)
    return ReadinessDependentResult(
        expectation_id=first.expectation_id,
        service_id=first.service_id,
        kind=first.kind,
        client_device_id=first.client_device_id,
        host_device_id=first.host_device_id,
        interfaces=tuple(
            dict.fromkeys(
                interface for _, item in verdicts for interface in item.interfaces
            )
        ),
        admitted=refused is None,
        cause="" if refused is None else f"{label(refused[0])}:{refused[1].cause}",
    )


def _envelope_mismatch(
    observation: AccessForwardingObservation,
    switch_name: str,
    requirement: AccessReadinessRequirement,
) -> str:
    """Name how one observation fails to answer the question it was asked.

    The admission rule checks that a sample is internally consistent -- that the
    device it reports is the device it names. It cannot check that the sample is
    about the SWITCH AND VLAN THIS GROUP ASKED ABOUT, because it never sees the
    request. That binding is made here, so a self-consistent answer about
    another switch, another VLAN or a narrower interface set can never be read
    as permission for these ports.
    """
    if observation.switch_name != switch_name:
        return f"switch:{observation.switch_name or 'unnamed'}"
    if observation.vlan_id != requirement.vlan_id:
        return f"vlan:{observation.vlan_id}"
    missing = tuple(
        item
        for item in requirement.interfaces
        if item not in set(observation.requested_interfaces)
    )
    if missing:
        return "interfaces:" + ",".join(missing)
    return ""
