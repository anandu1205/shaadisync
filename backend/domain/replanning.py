"""Shared immutable inputs and results for minimum-disruption replanning."""

from dataclasses import dataclass

from .seating import Assignment, SeatingResult, SolverStatus


@dataclass(frozen=True, slots=True)
class Relocation:
    guest_id: str
    from_table_id: str
    to_table_id: str


@dataclass(frozen=True, slots=True)
class RelocationComparison:
    moved: tuple[Relocation, ...] = ()
    added: tuple[Assignment, ...] = ()
    cancelled: tuple[Assignment, ...] = ()

    @property
    def relocation_count(self) -> int:
        return len(self.moved)


@dataclass(frozen=True, slots=True)
class ReplanLimits:
    total_seconds: float = 4.6
    validation_reserve_seconds: float = 0.35
    first_search_seconds: float = 2.8


@dataclass(frozen=True, slots=True)
class ReplanResult:
    seating: SeatingResult
    relocation_solver_status: SolverStatus = "NOT_RUN"
    relocation_lower_bound: int | None = None
    relocation_proven: bool = False
    comparison: RelocationComparison | None = None
