"""Pydantic models for the local initial-seating wire contract."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, StringConstraints, model_validator
from pydantic.alias_generators import to_camel

from backend.domain.seating import (
    Guest, PlanSource, SeatingInput, SeatingStatus, SolverStatus, Table, Zone,
)

Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
DRAFT_LIMIT = 192 * 1024
RUN_LIMIT = 128 * 1024


class WireModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid")


class WeddingCreate(WireModel):
    name: Label


class WeddingView(WireModel):
    wedding_id: UUID
    input_revision: int = 1
    accepted_plan_version: None = None


class WeddingSummaryView(WeddingView):
    name: str
    accepted_plan_version: int | None = None


class WeddingListView(WireModel):
    weddings: tuple[WeddingSummaryView, ...]
    next_cursor: UUID | None = None


class GuestInput(WireModel):
    guest_id: UUID
    name: Label
    status: Literal["active", "canceled"] = "active"
    group_id: UUID | None = None
    prefers_heat: StrictBool = False
    requires_access: StrictBool = False
    preferred_zone_id: UUID | None = None

    def to_domain(self) -> Guest:
        return Guest(
            id=str(self.guest_id), name=self.name, active=self.status == "active",
            group_id=str(self.group_id) if self.group_id is not None else None,
            prefers_heat=self.prefers_heat, requires_access=self.requires_access,
            preferred_zone_id=str(self.preferred_zone_id) if self.preferred_zone_id is not None else None,
        )


class CsvIssue(WireModel):
    row: int
    column: str
    message: str


class CsvPreview(WireModel):
    guests: list[GuestInput]
    issues: list[CsvIssue]


class TableInput(WireModel):
    table_id: UUID
    label: Label
    capacity: Annotated[StrictInt, Field(ge=1, le=20)]
    zone_id: UUID
    enabled: StrictBool = True
    heated: StrictBool = False
    accessible: StrictBool = False
    grid_x: StrictInt = 0
    grid_y: StrictInt = 0

    def to_domain(self) -> Table:
        return Table(
            id=str(self.table_id), label=self.label, capacity=self.capacity, zone_id=str(self.zone_id),
            enabled=self.enabled, heated=self.heated, accessible=self.accessible,
            grid_x=self.grid_x, grid_y=self.grid_y,
        )


class ZoneInput(WireModel):
    zone_id: UUID
    label: Label


class LockInput(WireModel):
    guest_id: UUID
    table_id: UUID


class DraftInput(WireModel):
    guests: list[GuestInput] = Field(max_length=500)
    tables: list[TableInput] = Field(max_length=40)
    zones: list[ZoneInput] = Field(max_length=12)
    separations: list[tuple[UUID, UUID]] = Field(default_factory=list, max_length=400)
    locks: list[LockInput] = Field(default_factory=list, max_length=500)

    @model_validator(mode="after")
    def check_draft(self) -> "DraftInput":
        guest_ids = {guest.guest_id for guest in self.guests}
        table_ids = {table.table_id for table in self.tables}
        zone_ids = {zone.zone_id for zone in self.zones}
        if len(guest_ids) != len(self.guests) or len(table_ids) != len(self.tables) or len(zone_ids) != len(self.zones):
            raise ValueError("Duplicate guest, table, or zone identifiers are prohibited.")
        if sum(guest.status == "active" for guest in self.guests) > 400:
            raise ValueError("At most 400 guests can be active.")
        if any(table.zone_id not in zone_ids for table in self.tables):
            raise ValueError("Each table must reference a defined zone.")
        if any(guest.preferred_zone_id is not None and guest.preferred_zone_id not in zone_ids for guest in self.guests):
            raise ValueError("Each preferred zone must reference a defined zone.")
        pairs = set()
        for left, right in self.separations:
            pair = frozenset((left, right))
            if left == right or pair in pairs or not pair <= guest_ids:
                raise ValueError("Separation pairs must contain two distinct, defined guests and be unique.")
            pairs.add(pair)
        locked_guests = set()
        for lock in self.locks:
            if lock.guest_id in locked_guests or lock.guest_id not in guest_ids or lock.table_id not in table_ids:
                raise ValueError("Each locked guest and table must exist, with at most one lock per guest.")
            locked_guests.add(lock.guest_id)
        return self

    def to_domain(self) -> SeatingInput:
        return SeatingInput(
            guests=tuple(guest.to_domain() for guest in self.guests),
            tables=tuple(table.to_domain() for table in self.tables),
            zones=tuple(Zone(str(zone.zone_id), zone.label) for zone in self.zones),
            separations=tuple((str(left), str(right)) for left, right in self.separations),
            locks=tuple((str(lock.guest_id), str(lock.table_id)) for lock in self.locks),
        )


class DraftView(DraftInput):
    input_revision: int
    accepted_plan_version: int | None = None


class RunInput(WireModel):
    mode: Literal["initial", "replan"]
    input_revision: Annotated[StrictInt, Field(ge=1)]
    base_plan_version: Annotated[StrictInt, Field(ge=1)] | None

    @model_validator(mode="after")
    def check_base(self) -> "RunInput":
        if (self.mode == "initial") != (self.base_plan_version is None):
            raise ValueError("Initial runs require a null base, and replans require a plan version.")
        return self


class AcceptInput(WireModel):
    run_id: UUID
    expected_input_revision: Annotated[StrictInt, Field(ge=1)]
    expected_accepted_plan_version: Annotated[StrictInt, Field(ge=1)] | None


class AssignmentView(WireModel):
    guest_id: UUID
    table_id: UUID


class MoveView(WireModel):
    guest_id: UUID
    from_table_id: UUID
    to_table_id: UUID


class ComparisonView(WireModel):
    relocation_count: int
    moved: tuple[MoveView, ...]
    added: tuple[AssignmentView, ...]
    cancelled: tuple[AssignmentView, ...]


class PreferenceView(WireModel):
    missed_heat: int
    family_fragments: int
    missed_zones: int
    total: int


class ProofView(WireModel):
    optimality_proven: bool


class ReplanProofView(ProofView):
    relocation_proven: bool


class TimingsView(WireModel):
    first_candidate_seconds: float | None
    total_seconds: float
    solver_seconds: float


class ResultView(WireModel):
    status: SeatingStatus
    solver_status: SolverStatus
    assignments: tuple[AssignmentView, ...] | None
    preference: PreferenceView | None
    source: PlanSource | None
    best_bound: float | None
    proof: ProofView
    diagnostic: str | None
    timings: TimingsView


class ReplanResultView(ResultView):
    proof: ReplanProofView
    comparison: ComparisonView | None
    relocation_solver_status: SolverStatus
    relocation_lower_bound: int | None


class RunView(WireModel):
    run_id: UUID
    mode: Literal["initial", "replan"] = "initial"
    input_revision: int
    base_plan_version: int | None = None
    state: Literal["running", "complete", "stale", "expired", "internal-error"]
    result: ReplanResultView | ResultView | None = None


class PlanSummaryView(WireModel):
    plan_version: int
    input_revision: int
    run_id: UUID
    base_plan_version: int | None


class PlanDetailView(ResultView, PlanSummaryView):
    input_snapshot: DraftView


class ReplanPlanDetailView(ReplanResultView, PlanSummaryView):
    input_snapshot: DraftView


class PlanListView(WireModel):
    plans: tuple[PlanSummaryView, ...]
    next_cursor: str | None
