"""Immutable seating inputs and the optimizer port shared by API and verifier."""

from dataclasses import dataclass
from typing import Literal

SolverStatus = Literal["NOT_RUN", "UNKNOWN", "FEASIBLE", "OPTIMAL", "INFEASIBLE", "MODEL_INVALID"]
SeatingStatus = Literal["UNKNOWN", "FEASIBLE", "OPTIMAL", "INFEASIBLE"]
PlanSource = Literal["heuristic", "solver"]


@dataclass(frozen=True, slots=True)
class Guest:
    id: str
    name: str
    active: bool = True
    group_id: str | None = None
    prefers_heat: bool = False
    requires_access: bool = False
    preferred_zone_id: str | None = None


@dataclass(frozen=True, slots=True)
class Table:
    id: str
    label: str
    capacity: int
    zone_id: str
    enabled: bool = True
    heated: bool = False
    accessible: bool = False
    grid_x: int = 0
    grid_y: int = 0


@dataclass(frozen=True, slots=True)
class Zone:
    id: str
    label: str


@dataclass(frozen=True, slots=True)
class SeatingInput:
    guests: tuple[Guest, ...]
    tables: tuple[Table, ...]
    zones: tuple[Zone, ...]
    separations: tuple[tuple[str, str], ...] = ()
    locks: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True, slots=True)
class Assignment:
    guest_id: str
    table_id: str


@dataclass(frozen=True, slots=True)
class PreferenceScore:
    missed_heat: int = 0
    family_fragments: int = 0
    missed_zones: int = 0

    @property
    def total(self) -> int:
        return self.missed_heat + 2 * self.family_fragments + self.missed_zones


@dataclass(frozen=True, slots=True)
class SolveLimits:
    total_seconds: float = 9.5
    validation_reserve_seconds: float = 0.35
    seeded_solver_seconds: float = 2.0
    construction_seconds: float = 1.15
    max_restarts: int = 8


@dataclass(frozen=True, slots=True)
class SeatingResult:
    status: SeatingStatus
    solver_status: SolverStatus = "NOT_RUN"
    assignments: tuple[Assignment, ...] | None = None
    preference: PreferenceScore | None = None
    source: PlanSource | None = None
    best_bound: float | None = None
    proven_optimal: bool = False
    diagnostic: str | None = None
    first_candidate_seconds: float | None = None
    total_seconds: float = 0.0
    solver_seconds: float = 0.0


class SeatingInvariantError(RuntimeError):
    """A solver result or proof disagrees with independent validation."""
