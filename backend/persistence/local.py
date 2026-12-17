"""Owner-scoped in-memory adapter for the versioned seating repository."""

from dataclasses import dataclass, field, replace
from threading import Lock
from time import monotonic
from typing import Callable, Literal, Protocol, TYPE_CHECKING
from uuid import UUID, uuid4

from backend.domain.seating import Assignment, SeatingInput, SeatingResult

if TYPE_CHECKING:
    from backend.domain.replanning import ReplanResult

RunMode = Literal["initial", "replan"]
RunState = Literal["running", "complete", "stale", "expired", "internal-error"]
LEASE_SECONDS = 30
RECORD_TTL_SECONDS = 86_400


class RepositoryError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True, slots=True)
class Draft:
    revision: int
    seating: SeatingInput
    accepted_plan_version: int | None = None


@dataclass(frozen=True, slots=True)
class Run:
    id: UUID
    input_revision: int
    lease_deadline: float
    state: RunState = "running"
    result: "SeatingResult | ReplanResult | None" = None
    mode: RunMode = "initial"
    base_plan_version: int | None = None
    expires_at: float | None = None


@dataclass(frozen=True, slots=True)
class Plan:
    version: int
    input_revision: int
    run_id: UUID
    base_plan_version: int | None
    result: "SeatingResult | ReplanResult"


AcceptanceCheck = Callable[[SeatingInput, Run, tuple[Assignment, ...] | None], None]


def plan_assignments(plan: Plan) -> tuple[Assignment, ...]:
    result = plan.result
    seating = result if isinstance(result, SeatingResult) else result.seating
    if seating.assignments is None:
        raise RepositoryError("internal_error")
    return seating.assignments


@dataclass(frozen=True, slots=True)
class WeddingSummary:
    id: UUID
    name: str
    input_revision: int
    accepted_plan_version: int | None


class Repository(Protocol):
    def list_weddings(self, owner: str, *, after: UUID | None, limit: int) -> tuple[WeddingSummary, ...]: ...
    def create_wedding(self, owner: str, key: UUID, name: str) -> tuple[UUID, bool]: ...
    def get_draft(self, owner: str, wedding_id: UUID) -> Draft: ...
    def get_input(self, owner: str, wedding_id: UUID, revision: int) -> SeatingInput: ...
    def replace_draft(self, owner: str, wedding_id: UUID, key: UUID, expected: int, seating: SeatingInput) -> Draft: ...
    def claim_run(
        self, owner: str, wedding_id: UUID, run_id: UUID, input_revision: int,
        mode: RunMode = "initial", base_plan_version: int | None = None,
    ) -> tuple[Run, SeatingInput | None]: ...
    def finish_run(
        self, owner: str, wedding_id: UUID, run_id: UUID, result: "SeatingResult | ReplanResult | None",
    ) -> Run: ...
    def get_run(self, owner: str, wedding_id: UUID, run_id: UUID) -> Run: ...
    def accept_plan(
        self, owner: str, wedding_id: UUID, key: UUID, run_id: UUID, expected_input_revision: int,
        expected_accepted_plan_version: int | None, validate: AcceptanceCheck,
    ) -> tuple[Plan, bool]: ...
    def get_plan(self, owner: str, wedding_id: UUID, version: int) -> Plan: ...
    def list_plans(
        self, owner: str, wedding_id: UUID, *, after: int = 0, limit: int = 25,
    ) -> tuple[Plan, ...]: ...


@dataclass(slots=True)
class _Wedding:
    name: str
    inputs: dict[int, SeatingInput] = field(default_factory=lambda: {1: SeatingInput((), (), ())})
    draft_revision: int = 1
    draft_receipts: dict[UUID, tuple[float, int, Draft]] = field(default_factory=dict)
    runs: dict[UUID, Run] = field(default_factory=dict)
    active_run: UUID | None = None
    accepted_plan_version: int | None = None
    plans: dict[int, Plan] = field(default_factory=dict)
    accept_receipts: dict[UUID, tuple[float, UUID, int, int | None, Plan]] = field(default_factory=dict)

    @property
    def draft(self) -> Draft:
        return Draft(self.draft_revision, self.inputs[self.draft_revision], self.accepted_plan_version)


class MemoryRepository:
    """Local simulation. State is discarded when the app process exits."""

    def __init__(self, clock: Callable[[], float] = monotonic) -> None:
        self._clock = clock
        self._lock = Lock()
        self._weddings: dict[tuple[str, UUID], _Wedding] = {}
        self._create_receipts: dict[tuple[str, UUID], tuple[float, str, UUID]] = {}

    def create_wedding(self, owner: str, key: UUID, name: str) -> tuple[UUID, bool]:
        with self._lock:
            now = self._clock()
            receipt = self._create_receipts.get((owner, key))
            if receipt is not None and receipt[0] > now:
                if receipt[1] != name:
                    raise RepositoryError("idempotency_conflict")
                return receipt[2], False
            wedding_id = uuid4()
            self._weddings[owner, wedding_id] = _Wedding(name)
            self._create_receipts[owner, key] = (now + RECORD_TTL_SECONDS, name, wedding_id)
            return wedding_id, True

    def list_weddings(self, owner: str, *, after: UUID | None, limit: int) -> tuple[WeddingSummary, ...]:
        with self._lock:
            if after is not None:
                self._get_wedding(owner, after)
            rows = sorted((key, wedding) for (subject, key), wedding in self._weddings.items()
                          if subject == owner and (after is None or key > after))
            return tuple(WeddingSummary(key, item.name, item.draft_revision, item.accepted_plan_version)
                         for key, item in rows[:limit])

    def get_draft(self, owner: str, wedding_id: UUID) -> Draft:
        with self._lock:
            return self._get_wedding(owner, wedding_id).draft

    def get_input(self, owner: str, wedding_id: UUID, revision: int) -> SeatingInput:
        with self._lock:
            wedding = self._get_wedding(owner, wedding_id)
            try:
                return wedding.inputs[revision]
            except KeyError:
                raise RepositoryError("not_found") from None

    def replace_draft(
        self, owner: str, wedding_id: UUID, key: UUID, expected: int, seating: SeatingInput,
    ) -> Draft:
        with self._lock:
            wedding = self._get_wedding(owner, wedding_id)
            now = self._clock()
            receipt = wedding.draft_receipts.get(key)
            if receipt is not None and receipt[0] > now:
                if receipt[1] != expected or receipt[2].seating != seating:
                    raise RepositoryError("idempotency_conflict")
                return receipt[2]
            if wedding.draft_revision != expected:
                raise RepositoryError("stale_revision")
            wedding.draft_revision += 1
            wedding.inputs[wedding.draft_revision] = seating
            draft = wedding.draft
            wedding.draft_receipts[key] = (now + RECORD_TTL_SECONDS, expected, draft)
            return draft

    def claim_run(
        self, owner: str, wedding_id: UUID, run_id: UUID, input_revision: int,
        mode: RunMode = "initial", base_plan_version: int | None = None,
    ) -> tuple[Run, SeatingInput | None]:
        with self._lock:
            wedding = self._get_wedding(owner, wedding_id)
            now = self._clock()
            self._expire_active(wedding, now)
            existing = wedding.runs.get(run_id)
            if existing is not None:
                if (existing.input_revision, existing.mode, existing.base_plan_version) != (
                    input_revision, mode, base_plan_version,
                ):
                    raise RepositoryError("idempotency_conflict")
                return self._visible_run(existing, now), None
            if (
                wedding.draft_revision != input_revision
                or wedding.accepted_plan_version != base_plan_version
                or (mode == "initial" and base_plan_version is not None)
                or (mode == "replan" and base_plan_version is None)
            ):
                raise RepositoryError("stale_revision")
            if wedding.active_run is not None:
                raise RepositoryError("run_in_progress")
            run = Run(
                run_id, input_revision, now + LEASE_SECONDS, mode=mode,
                base_plan_version=base_plan_version, expires_at=now + RECORD_TTL_SECONDS,
            )
            wedding.runs[run_id] = run
            wedding.active_run = run_id
            return run, wedding.inputs[input_revision]

    def finish_run(
        self, owner: str, wedding_id: UUID, run_id: UUID, result: "SeatingResult | ReplanResult | None",
    ) -> Run:
        with self._lock:
            wedding = self._get_wedding(owner, wedding_id)
            now = self._clock()
            self._expire_active(wedding, now)
            run = self._get_run(wedding, run_id)
            if wedding.active_run != run_id:
                return self._visible_run(run, now)
            if (
                wedding.draft_revision != run.input_revision
                or wedding.accepted_plan_version != run.base_plan_version
            ):
                finished = replace(run, state="stale")
            elif result is None:
                finished = replace(run, state="internal-error")
            else:
                finished = replace(run, state="complete", result=result)
            wedding.runs[run_id] = finished
            wedding.active_run = None
            return finished

    def get_run(self, owner: str, wedding_id: UUID, run_id: UUID) -> Run:
        with self._lock:
            wedding = self._get_wedding(owner, wedding_id)
            now = self._clock()
            self._expire_active(wedding, now)
            return self._visible_run(self._get_run(wedding, run_id), now)

    def accept_plan(
        self, owner: str, wedding_id: UUID, key: UUID, run_id: UUID, expected_input_revision: int,
        expected_accepted_plan_version: int | None, validate: AcceptanceCheck,
    ) -> tuple[Plan, bool]:
        with self._lock:
            wedding = self._get_wedding(owner, wedding_id)
            now = self._clock()
            receipt = wedding.accept_receipts.get(key)
            fingerprint = (run_id, expected_input_revision, expected_accepted_plan_version)
            if receipt is not None and receipt[0] > now:
                if receipt[1:4] != fingerprint:
                    raise RepositoryError("idempotency_conflict")
                return receipt[4], False
            self._expire_active(wedding, now)
            run = self._visible_run(self._get_run(wedding, run_id), now)
            if run.state == "expired":
                raise RepositoryError("run_expired")
            if (
                run.state == "stale"
                or wedding.draft_revision != expected_input_revision
                or wedding.accepted_plan_version != expected_accepted_plan_version
                or run.input_revision != expected_input_revision
                or run.base_plan_version != expected_accepted_plan_version
            ):
                raise RepositoryError("stale_revision")
            if run.state != "complete" or run.result is None:
                raise RepositoryError("invalid_candidate")
            base = wedding.plans.get(expected_accepted_plan_version) if expected_accepted_plan_version is not None else None
            previous = None if base is None else plan_assignments(base)
            validate(wedding.inputs[run.input_revision], run, previous)
            version = (expected_accepted_plan_version or 0) + 1
            plan = Plan(version, run.input_revision, run.id, run.base_plan_version, run.result)
            wedding.plans[version] = plan
            wedding.accepted_plan_version = version
            wedding.accept_receipts[key] = (now + RECORD_TTL_SECONDS, *fingerprint, plan)
            return plan, True

    def get_plan(self, owner: str, wedding_id: UUID, version: int) -> Plan:
        with self._lock:
            wedding = self._get_wedding(owner, wedding_id)
            try:
                return wedding.plans[version]
            except KeyError:
                raise RepositoryError("not_found") from None

    def list_plans(
        self, owner: str, wedding_id: UUID, *, after: int = 0, limit: int = 25,
    ) -> tuple[Plan, ...]:
        with self._lock:
            wedding = self._get_wedding(owner, wedding_id)
            versions = sorted(version for version in wedding.plans if version > after)[:limit]
            return tuple(wedding.plans[version] for version in versions)

    def _get_wedding(self, owner: str, wedding_id: UUID) -> _Wedding:
        try:
            return self._weddings[owner, wedding_id]
        except KeyError:
            raise RepositoryError("not_found") from None

    @staticmethod
    def _get_run(wedding: _Wedding, run_id: UUID) -> Run:
        try:
            return wedding.runs[run_id]
        except KeyError:
            raise RepositoryError("not_found") from None

    @staticmethod
    def _visible_run(run: Run, now: float) -> Run:
        if run.expires_at is not None and run.expires_at <= now:
            return replace(run, state="expired", result=None)
        return run

    @staticmethod
    def _expire_active(wedding: _Wedding, now: float) -> None:
        if wedding.active_run is not None:
            run = wedding.runs[wedding.active_run]
            if run.lease_deadline <= now:
                wedding.runs[run.id] = replace(run, state="expired")
                wedding.active_run = None
