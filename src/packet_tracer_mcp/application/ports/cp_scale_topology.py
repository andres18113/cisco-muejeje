"""Stage identities, authorized transitions and planned forwarding endpoints."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, StrEnum

from ...domain.enterprise.models.configuration import ConfigurationPlan
from ...domain.enterprise.models.control_plane import ControlPlanePlan
from ...domain.enterprise.models.forwarding import ForwardingEndpointSelection
from ...domain.enterprise.models.voice_plan import VoicePlan
from ...domain.models.plans import TopologyPlan


class CPScaleCanonicalStage(StrEnum):
    """Ordered cumulative stages of the governed 314/219 physical design."""

    __str__ = Enum.__str__
    __format__ = Enum.__format__

    ROUTING_CORE = "routing-core"
    ROUTER4_SWITCH10 = "router4-switch10"
    FLOOR1 = "floor1"
    FLOOR2 = "floor2"
    FLOOR3 = "floor3"
    ROUTER0_BRANCH = "router0-branch"
    ROUTER3_BRANCH = "router3-branch"
    REMAINING = "remaining"


class CPScaleCanonicalTarget(StrEnum):
    """Terminal boundary selected for one governed canonical LIVE run."""

    __str__ = Enum.__str__
    __format__ = Enum.__format__

    FULL_QUALIFICATION = "full-qualification"
    ROUTER0_BRANCH = CPScaleCanonicalStage.ROUTER0_BRANCH.value
    ROUTER3_BRANCH = CPScaleCanonicalStage.ROUTER3_BRANCH.value


@dataclass(frozen=True)
class CPScaleCanonicalTargetContract:
    """Exact stages and terminal claims authorized by a LIVE target."""

    target: CPScaleCanonicalTarget
    build_stages: tuple[CPScaleCanonicalStage, ...]
    terminal_stage: CPScaleCanonicalStage
    run_remaining_reconciliation: bool
    run_full_qualification: bool
    allow_retention: bool
    require_cleanup: bool
    precleanup_closure: str
    cleaned_closure: str
    # The target plans governed calls. Whether their observations are required
    # also depends on the backend qualification policy: see
    # ``call_observations_required`` in ``cp_scale_live.contracts``.
    requires_call_observability: bool = False
    call_expectation_results: tuple[str, ...] = ()
    call_provider_id: str = ""
    call_control_models: tuple[str, ...] = ()
    phone_models: tuple[str, ...] = ()

    @property
    def execution_stages(self) -> tuple[CPScaleCanonicalStage, ...]:
        """Every stage one run executes, in order.

        The remaining reconciliation is not a separate pipeline: REMAINING runs
        as the terminal stage of the same sequence, after the build stages.
        """
        if self.run_remaining_reconciliation:
            return (*self.build_stages, CPScaleCanonicalStage.REMAINING)
        return self.build_stages


@dataclass(frozen=True)
class CPScaleCanonicalStageTransition:
    """Typed mutation boundary between two cumulative canonical stages."""

    previous_stage: CPScaleCanonicalStage
    current_stage: CPScaleCanonicalStage
    #: E4 physical identities of both projections. Equal hashes cover every
    #: device, module and link attribute, so they prove a zero physical delta.
    previous_physical_topology_hash: str
    current_physical_topology_hash: str
    new_device_ids: tuple[str, ...]
    anchor_device_ids: tuple[str, ...]
    new_link_ids: tuple[str, ...]
    configuration_mutation_ids: tuple[str, ...]
    configuration_retained_ids: tuple[str, ...]
    control_plane_mutation_ids: tuple[str, ...]
    control_plane_retained_ids: tuple[str, ...]
    voice_mutation_ids: tuple[str, ...]
    voice_retained_ids: tuple[str, ...]
    replayed_configuration_ids: tuple[str, ...]
    replayed_control_plane_ids: tuple[str, ...]
    replayed_voice_ids: tuple[str, ...]

    @property
    def mutation_scope_disjoint(self) -> bool:
        """The planned mutation scope shares no identity with the retained one.

        This is an offline property of two projections. It proves the delta
        this stage is ALLOWED to mutate does not name an action a previous
        stage already applied. It does not observe a runtime, so it cannot
        say what was executed: `NO_MUTATION_REPLAY` is a claim about dispatch
        and journals, and only
        `canonical_stage_mutation_replay_audit` may emit it.
        """
        return not (
            self.replayed_configuration_ids
            or self.replayed_control_plane_ids
            or self.replayed_voice_ids
        )

    @property
    def physical_delta_empty(self) -> bool:
        """The current stage adds no device, anchor, link or module.

        REMAINING must satisfy this: it re-verifies the complete topology and
        may never extend it.
        """
        return bool(
            self.previous_physical_topology_hash
            and self.previous_physical_topology_hash
            == self.current_physical_topology_hash
            and not (self.new_device_ids or self.anchor_device_ids or self.new_link_ids)
        )

    @property
    def claim(self) -> str:
        """Describe whether the transition leaves retained mutations untouched."""
        return (
            "MUTATION_SCOPE_DISJOINT"
            if self.mutation_scope_disjoint
            else "MUTATION_SCOPE_OVERLAPS_RETAINED"
        )


class CPScaleForwardingAuthority(StrEnum):
    """What E4 actually says about one direction of an inter-site probe.

    E4 declares a `TrafficFlowIntent` with a source and a destination site.
    That intent authorizes THAT direction and no other. The opposite direction
    is still worth observing -- a branch that only forwards one way is not
    reachable -- but nothing in E4 declares it, and attributing it to the
    forward intent would attribute an observation to an authority that never
    made the claim. The reverse direction names the flow it returns, and says
    so in its own field.
    """

    __str__ = Enum.__str__
    __format__ = Enum.__format__

    #: E4 declares a traffic flow from this direction's source to its
    #: destination. `declared_traffic_flow_id` names it.
    DECLARED_TRAFFIC_FLOW = "declared-traffic-flow"
    #: No E4 flow declares this direction. It is the return path of a flow
    #: declared in the opposite direction, named by
    #: `reverse_of_traffic_flow_id`.
    REVERSE_PATH_OF_DECLARED_FLOW = "reverse-path-of-declared-flow"


@dataclass(frozen=True)
class CPScaleSiteForwardingCheck:
    """One E4-related and E5-addressed inter-site forwarding observation."""

    id: str
    direction: str
    authority: CPScaleForwardingAuthority
    #: The E4 flow that declares THIS direction, empty when none does.
    declared_traffic_flow_id: str
    #: The E4 flow this direction returns, empty when this direction is itself
    #: declared. Exactly one of the two identifiers is populated.
    reverse_of_traffic_flow_id: str
    source_site_id: str
    destination_site_id: str
    source_device_id: str
    source_device_name: str
    destination_device_id: str
    destination_device_name: str
    destination_router_id: str
    destination_action_id: str
    destination_segment_id: str
    # Selected DHCP destinations have no address until runtime binding.
    destination_ipv4: str | None
    source_topology_hash: str
    source_configuration_hash: str


@dataclass(frozen=True)
class CPScaleSelectedSiteForwardingCheck(CPScaleSiteForwardingCheck):
    """Bind a planned destination to a freshly observed DHCP address."""

    destination_selection: ForwardingEndpointSelection


@dataclass(frozen=True)
class CPScaleUserCommunicationCheck:
    """One representative PC-origin direction, distinct from E9 router probes."""

    id: str
    direction: str
    authority: str
    scope: str
    source_site_id: str
    destination_site_id: str
    source_endpoint: ForwardingEndpointSelection
    destination_endpoint: ForwardingEndpointSelection
    target_policy_id: str
    target_policy_version: str
    source_topology_hash: str
    source_configuration_hash: str


@dataclass(frozen=True)
class CPScaleCanonicalStageProjection:
    """Exact typed plans for one cumulative LIVE construction boundary."""

    stage: CPScaleCanonicalStage
    topology: TopologyPlan
    configuration: ConfigurationPlan
    control_plane: ControlPlanePlan
    forwarding_checks: dict[str, str]
    #: Compiled per stage, never projected from the full plan: E7 binds the
    #: exact E4/E5 hashes it will be applied against, and a stage's hashes are
    #: not the full topology's. None where the stage carries no phone yet.
    voice: VoicePlan | None = None
    branch_forwarding_checks: tuple[CPScaleSiteForwardingCheck, ...] = ()
    branch_user_forwarding_checks: tuple[CPScaleUserCommunicationCheck, ...] = ()
