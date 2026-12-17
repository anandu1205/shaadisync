"""Initial solve orchestration and the bounded single-worker CP-SAT model."""

from collections import defaultdict
from dataclasses import dataclass
from math import isclose, isfinite
from random import Random
from time import monotonic

from ortools.sat.python import cp_model

from backend.domain.seating import (
    Assignment,
    PreferenceScore,
    SeatingInput,
    SeatingInvariantError,
    SeatingResult,
    SolveLimits,
    SolverStatus,
)

from ._construct import construct as _construct_candidate, polish
from ._problem import Prepared, members, prepare, seat_penalty
from .verification import score_assignment, verify_assignment


@dataclass(frozen=True, slots=True)
class _SearchResult:
    solver_status: SolverStatus
    assignments: tuple[Assignment, ...] | None = None
    objective: float | None = None
    best_bound: float | None = None
    first_candidate_seconds: float | None = None
    solver_seconds: float = 0.0


def _extract(prepared: Prepared, rows, read_value) -> tuple[Assignment, ...]:
    return tuple(
        Assignment(prepared.guests[guest].id, prepared.tables[table].id)
        for guest, row in enumerate(rows)
        for table, variable in row.items()
        if read_value(variable)
    )


def _validated_score(problem: SeatingInput, assignments: tuple[Assignment, ...]) -> PreferenceScore:
    if verify_assignment(problem, assignments):
        raise SeatingInvariantError("Independent assignment validation failed")
    return score_assignment(problem, assignments)


class _FirstCandidate(cp_model.CpSolverSolutionCallback):
    def __init__(self, prepared: Prepared, rows, started: float) -> None:
        super().__init__()
        self.prepared = prepared
        self.rows = rows
        self.started = started
        self.seconds: float | None = None

    def on_solution_callback(self) -> None:
        if self.seconds is None:
            candidate = _extract(self.prepared, self.rows, self.boolean_value)
            _validated_score(self.prepared.problem, candidate)
            self.seconds = monotonic() - self.started


def _search(
    prepared: Prepared,
    incumbent: tuple[Assignment, ...] | None,
    deadline: float,
    seeded_solver_seconds: float,
) -> _SearchResult:
    started = monotonic()
    if started >= deadline:
        return _SearchResult("NOT_RUN")

    model = cp_model.CpModel()
    rows = []
    occupancy = [[] for _ in prepared.tables]
    family_at: dict[tuple[int, int], list[cp_model.IntVar]] = defaultdict(list)
    hint = {assignment.guest_id: assignment.table_id for assignment in incumbent or ()}
    variable_hints: dict[int, int] = {}
    terms = []
    for guest, person in enumerate(prepared.guests):
        if monotonic() >= deadline:
            return _SearchResult("NOT_RUN")
        row = {}
        family = prepared.family_of[guest]
        multi_member_group = len(prepared.families[family]) > 1
        for table in members(prepared.eligible[guest]):
            variable = model.new_bool_var("")
            row[table] = variable
            occupancy[table].append(variable)
            if multi_member_group:
                family_at[family, table].append(variable)
            personal = seat_penalty(person, prepared.tables[table])
            if personal:
                terms.append(personal * variable)
            if incumbent is not None:
                value = int(hint[person.id] == prepared.tables[table].id)
                variable_hints[variable.index] = value
                model.add_hint(variable, value)
        model.add_exactly_one(row.values())
        rows.append(row)

    for table, assigned in zip(prepared.tables, occupancy, strict=True):
        model.add(sum(assigned) <= table.capacity)
    for guest, neighbors in enumerate(prepared.neighbors):
        if monotonic() >= deadline:
            return _SearchResult("NOT_RUN")
        for peer in neighbors:
            if peer > guest:
                for table in rows[guest].keys() & rows[peer].keys():
                    model.add_at_most_one(rows[guest][table], rows[peer][table])

    family_offset = 2 * sum(len(family) > 1 for family in prepared.families)
    for group_terms in family_at.values():
        if monotonic() >= deadline:
            return _SearchResult("NOT_RUN")
        if len(group_terms) == 1:
            terms.append(2 * group_terms[0])
        else:
            used = model.new_bool_var("")
            for term in group_terms:
                model.add_implication(term, used)
            model.add_bool_or(group_terms).only_enforce_if(used)
            terms.append(2 * used)
            if incumbent is not None:
                value = int(any(variable_hints[term.index] for term in group_terms))
                variable_hints[used.index] = value
                model.add_hint(used, value)
    if incumbent is not None and len(variable_hints) != len(model.proto.variables):
        raise SeatingInvariantError("Initial seating hint is incomplete")
    model.minimize(sum(terms) - family_offset)

    solver = cp_model.CpSolver()
    solver.parameters.num_workers = 1
    solver.parameters.random_seed = 0
    callback = _FirstCandidate(prepared, rows, started)
    solve_started = monotonic()
    remaining = deadline - solve_started
    if incumbent is not None:
        remaining = min(remaining, seeded_solver_seconds)
    if remaining <= 0:
        return _SearchResult("NOT_RUN")
    solver.parameters.max_time_in_seconds = remaining
    status = solver.solve(model, callback)
    duration = monotonic() - solve_started
    if status == cp_model.OPTIMAL or status == cp_model.FEASIBLE:
        return _SearchResult(
            "OPTIMAL" if status == cp_model.OPTIMAL else "FEASIBLE",
            _extract(prepared, rows, solver.boolean_value),
            solver.objective_value,
            solver.best_objective_bound,
            callback.seconds,
            duration,
        )
    if status == cp_model.UNKNOWN:
        return _SearchResult("UNKNOWN", best_bound=solver.best_objective_bound, solver_seconds=duration)
    if status == cp_model.INFEASIBLE:
        return _SearchResult("INFEASIBLE", solver_seconds=duration)
    return _SearchResult("MODEL_INVALID", solver_seconds=duration)


def solve_initial(
    problem: SeatingInput,
    *,
    limits: SolveLimits = SolveLimits(),
) -> SeatingResult:
    """Return the independently validated incumbent, or a proof/search outcome."""
    if any(
        not isfinite(value) or value < 0
        for value in (
            limits.total_seconds, limits.validation_reserve_seconds,
            limits.seeded_solver_seconds, limits.construction_seconds,
        )
    ) or limits.max_restarts < 0:
        raise ValueError("Solve limits must be finite and nonnegative")

    started = monotonic()
    search_deadline = started + limits.total_seconds - limits.validation_reserve_seconds
    prepared = prepare(problem)
    if prepared.contradiction is not None:
        return SeatingResult(
            status="INFEASIBLE", diagnostic=prepared.contradiction,
            total_seconds=monotonic() - started,
        )

    best: tuple[Assignment, ...] | None = None
    preference: PreferenceScore | None = None
    first_candidate_seconds = None

    def consider(candidate: tuple[Assignment, ...]) -> None:
        nonlocal best, preference, first_candidate_seconds
        verified = _validated_score(problem, candidate)
        if first_candidate_seconds is None:
            first_candidate_seconds = monotonic() - started
        if preference is None or verified.total < preference.total:
            best, preference = candidate, verified

    randomizer = Random(0)
    constructor_deadline = min(started + limits.construction_seconds, search_deadline)
    restart_deadline = min(started + limits.construction_seconds * 0.70, constructor_deadline)
    if not prepared.guests:
        consider(())
    for _ in range(limits.max_restarts):
        if monotonic() >= restart_deadline or (preference is not None and preference.total == 0):
            break
        candidate = _construct_candidate(prepared, randomizer, restart_deadline)
        if candidate is not None:
            consider(candidate)
    if best is not None and preference is not None and preference.total and monotonic() < constructor_deadline:
        consider(polish(prepared, best, randomizer, constructor_deadline))
    if preference is not None and preference.total == 0:
        return SeatingResult(
            status="OPTIMAL", assignments=best, preference=preference,
            source="heuristic", best_bound=0.0, proven_optimal=True,
            first_candidate_seconds=first_candidate_seconds, total_seconds=monotonic() - started,
        )

    search_started = monotonic()
    search = (
        _search(prepared, best, search_deadline, limits.seeded_solver_seconds)
        if search_started < search_deadline else _SearchResult("NOT_RUN")
    )
    if search.solver_status == "MODEL_INVALID":
        raise SeatingInvariantError("Initial seating constraint model is invalid")
    if search.solver_status == "INFEASIBLE":
        if best is not None:
            raise SeatingInvariantError("Infeasible proof contradicts a validated plan")
        return SeatingResult(
            status="INFEASIBLE", solver_status=search.solver_status,
            total_seconds=monotonic() - started, solver_seconds=search.solver_seconds,
        )

    source = "heuristic" if best is not None else None
    if search.solver_status in ("FEASIBLE", "OPTIMAL"):
        if search.assignments is None:
            raise SeatingInvariantError("Feasible solver outcome did not include a plan")
        verified = _validated_score(problem, search.assignments)
        if search.objective is None or not isclose(search.objective, verified.total, abs_tol=1e-6, rel_tol=0):
            raise SeatingInvariantError("Solver penalty disagrees with the independently computed score")
        if search.solver_status == "OPTIMAL" and (
            search.best_bound is None or not isclose(search.best_bound, verified.total, abs_tol=1e-6, rel_tol=0)
        ):
            raise SeatingInvariantError("Optimal solver outcome did not include a matching bound")
        if first_candidate_seconds is None:
            first_candidate_seconds = (
                search_started - started + search.first_candidate_seconds
                if search.first_candidate_seconds is not None else monotonic() - started
            )
        if preference is None or verified.total < preference.total or search.solver_status == "OPTIMAL":
            if preference is not None and verified.total > preference.total:
                raise SeatingInvariantError("Optimal solver outcome is worse than a validated plan")
            best, preference, source = search.assignments, verified, "solver"

    if preference is not None and search.best_bound is not None and search.best_bound > preference.total + 1e-6:
        raise SeatingInvariantError("Solver bound contradicts the independently validated plan")

    proven = preference is not None and (search.solver_status == "OPTIMAL" or preference.total == 0)
    return SeatingResult(
        status="OPTIMAL" if proven else "FEASIBLE" if best is not None else "UNKNOWN",
        solver_status=search.solver_status, assignments=best, preference=preference,
        source=source, best_bound=0.0 if proven and preference is not None and preference.total == 0 else search.best_bound,
        proven_optimal=proven, first_candidate_seconds=first_candidate_seconds,
        total_seconds=monotonic() - started, solver_seconds=search.solver_seconds,
    )
