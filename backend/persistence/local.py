"""Thread-safe, owner-scoped storage for the local initial-seating slice."""

from dataclasses import dataclass, field, replace
from threading import Lock
from time import monotonic
from typing import Callable, Literal
from uuid import UUID, uuid4

from backend.domain.seating import SeatingInput, SeatingResult

RunState = Literal["running", "complete", "stale", "expired", "internal-error"]
LEASE_SECONDS = 30


class RepositoryError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True, slots=True)
class Draft:
    revision: int
    seating: SeatingInput


@dataclass(frozen=True, slots=True)
class Run:
    id: UUID
    input_revision: int
    lease_deadline: float
    state: RunState = "running"
    result: SeatingResult | None = None


@dataclass(slots=True)
class _Wedding:
    draft: Draft = field(default_factory=lambda: Draft(1, SeatingInput((), (), ())))
    draft_receipts: dict[UUID, tuple[int, Draft]] = field(default_factory=dict)
    runs: dict[UUID, Run] = field(default_factory=dict)
    active_run: UUID | None = None


class MemoryRepository:
    """Only for local use. State is discarded when the app process exits."""

    def __init__(self, clock: Callable[[], float] = monotonic) -> None:
        self._clock = clock
        self._lock = Lock()
        self._weddings: dict[tuple[str, UUID], _Wedding] = {}
        self._create_receipts: dict[tuple[str, UUID], tuple[str, UUID]] = {}

    def create_wedding(self, owner: str, key: UUID, name: str) -> tuple[UUID, bool]:
        with self._lock:
            receipt = self._create_receipts.get((owner, key))
            if receipt is not None:
                if receipt[0] != name:
                    raise RepositoryError("idempotency_conflict")
                return receipt[1], False
            wedding_id = uuid4()
            self._weddings[owner, wedding_id] = _Wedding()
            self._create_receipts[owner, key] = (name, wedding_id)
            return wedding_id, True

    def get_draft(self, owner: str, wedding_id: UUID) -> Draft:
        with self._lock:
            return self._get_wedding(owner, wedding_id).draft

    def replace_draft(
        self, owner: str, wedding_id: UUID, key: UUID, expected: int, seating: SeatingInput,
    ) -> Draft:
        with self._lock:
            wedding = self._get_wedding(owner, wedding_id)
            receipt = wedding.draft_receipts.get(key)
            if receipt is not None:
                if receipt[0] != expected or receipt[1].seating != seating:
                    raise RepositoryError("idempotency_conflict")
                return receipt[1]
            if wedding.draft.revision != expected:
                raise RepositoryError("stale_revision")
            wedding.draft = Draft(expected + 1, seating)
            wedding.draft_receipts[key] = (expected, wedding.draft)
            return wedding.draft

    def claim_run(
        self, owner: str, wedding_id: UUID, run_id: UUID, input_revision: int,
    ) -> tuple[Run, SeatingInput | None]:
        with self._lock:
            wedding = self._get_wedding(owner, wedding_id)
            self._expire_active(wedding)
            existing = wedding.runs.get(run_id)
            if existing is not None:
                if existing.input_revision != input_revision:
                    raise RepositoryError("idempotency_conflict")
                return existing, None
            if wedding.draft.revision != input_revision:
                raise RepositoryError("stale_revision")
            if wedding.active_run is not None:
                raise RepositoryError("run_in_progress")
            run = Run(run_id, input_revision, self._clock() + LEASE_SECONDS)
            wedding.runs[run_id] = run
            wedding.active_run = run_id
            return run, wedding.draft.seating

    def finish_run(
        self, owner: str, wedding_id: UUID, run_id: UUID, result: SeatingResult | None,
    ) -> Run:
        with self._lock:
            wedding = self._get_wedding(owner, wedding_id)
            self._expire_active(wedding)
            run = self._get_run(wedding, run_id)
            if wedding.active_run != run_id:
                return run
            if wedding.draft.revision != run.input_revision:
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
            self._expire_active(wedding)
            return self._get_run(wedding, run_id)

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

    def _expire_active(self, wedding: _Wedding) -> None:
        if wedding.active_run is not None:
            run = wedding.runs[wedding.active_run]
            if run.lease_deadline <= self._clock():
                wedding.runs[run.id] = replace(run, state="expired")
                wedding.active_run = None
