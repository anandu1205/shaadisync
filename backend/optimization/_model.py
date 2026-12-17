"""Shared exact seating model, hints and single-worker CP-SAT execution."""

from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from time import monotonic

from ortools.sat.python import cp_model

from backend.domain.seating import Assignment, PreferenceScore, SeatingInput, SeatingInvariantError, SolverStatus

from ._problem import Prepared, members, seat_penalty
from .verification import score_assignment

Row = dict[int, cp_model.IntVar]
GroupFlags = list[tuple[cp_model.IntVar, list[cp_model.IntVar]]]


@dataclass(frozen=True, slots=True)
class _SearchResult:
    solver_status: SolverStatus
    assignments: tuple[Assignment, ...] | None = None
    objective: float | None = None
    best_bound: float | None = None
    first_candidate_seconds: float | None = None
    solver_seconds: float = 0.0


def build_model(prepared: Prepared, deadline: float) -> tuple[cp_model.CpModel, list[Row]] | None:
    model = cp_model.CpModel()
    rows: list[Row] = []
    occupancy: list[list[cp_model.IntVar]] = [[] for _ in prepared.tables]
    for guest in range(len(prepared.guests)):
        if monotonic() >= deadline:
            return None
        row = {table: model.new_bool_var("") for table in members(prepared.eligible[guest])}
        for table, variable in row.items():
            occupancy[table].append(variable)
        model.add_exactly_one(row.values())
        rows.append(row)
    for table, assigned in zip(prepared.tables, occupancy, strict=True):
        model.add(sum(assigned) <= table.capacity)
    for guest, neighbors in enumerate(prepared.neighbors):
        if monotonic() >= deadline:
            return None
        for peer in neighbors:
            if peer > guest:
                for table in rows[guest].keys() & rows[peer].keys():
                    model.add_at_most_one(rows[guest][table], rows[peer][table])
    return model, rows


def preference_expression(
    model: cp_model.CpModel, prepared: Prepared, rows: list[Row], deadline: float
) -> tuple[cp_model.LinearExpr | int, GroupFlags] | None:
    terms = []
    family_at: dict[tuple[int, int], list[cp_model.IntVar]] = defaultdict(list)
    for guest, row in enumerate(rows):
        if monotonic() >= deadline:
            return None
        family = prepared.family_of[guest]
        for table, variable in row.items():
            if len(prepared.families[family]) > 1:
                family_at[family, table].append(variable)
            personal = seat_penalty(prepared.guests[guest], prepared.tables[table])
            if personal:
                terms.append(personal * variable)

    flags: GroupFlags = []
    family_offset = 2 * sum(len(family) > 1 for family in prepared.families)
    for group_terms in family_at.values():
        if monotonic() >= deadline:
            return None
        if len(group_terms) == 1:
            terms.append(2 * group_terms[0])
            continue
        used = model.new_bool_var("")
        for term in group_terms:
            model.add_implication(term, used)
        model.add_bool_or(group_terms).only_enforce_if(used)
        terms.append(2 * used)
        flags.append((used, group_terms))
    return sum(terms) - family_offset, flags


def add_hints(
    model: cp_model.CpModel,
    prepared: Prepared,
    rows: list[Row],
    assignments: tuple[Assignment, ...],
    group_flags: GroupFlags,
    *,
    require_complete: bool = False,
) -> None:
    """Leave unsupported rows unhinted, or assert every variable in a verified hint."""
    model.clear_hints()
    by_guest = {assignment.guest_id: assignment.table_id for assignment in assignments}
    table_index = {table.id: index for index, table in enumerate(prepared.tables)}
    values = {}
    for guest, row in zip(prepared.guests, rows, strict=True):
        selected = table_index.get(by_guest.get(guest.id))
        if selected not in row:
            continue
        for table, variable in row.items():
            value = int(selected == table)
            values[variable.index] = value
            model.add_hint(variable, value)
    for used, members in group_flags:
        known = [values[member.index] for member in members if member.index in values]
        if any(known) or len(known) == len(members):
            value = int(any(known))
            values[used.index] = value
            model.add_hint(used, value)
    if require_complete and len(values) != len(model.proto.variables):
        raise SeatingInvariantError("Validated seating hint is incomplete")


def _extract(prepared: Prepared, rows: list[Row], read_value: Callable) -> tuple[Assignment, ...]:
    return tuple(
        Assignment(prepared.guests[guest].id, prepared.tables[table].id)
        for guest, row in enumerate(rows)
        for table, variable in row.items()
        if read_value(variable)
    )


def validated_score(problem: SeatingInput, assignments: tuple[Assignment, ...]) -> PreferenceScore:
    # The independent scorer validates the complete assignment before computing a penalty.
    return score_assignment(problem, assignments)


class _FirstCandidate(cp_model.CpSolverSolutionCallback):
    def __init__(self, prepared: Prepared, rows: list[Row], started: float) -> None:
        super().__init__()
        self.prepared = prepared
        self.rows = rows
        self.started = started
        self.seconds: float | None = None

    def on_solution_callback(self) -> None:
        if self.seconds is None:
            validated_score(self.prepared.problem, _extract(self.prepared, self.rows, self.boolean_value))
            self.seconds = monotonic() - self.started


def solve_model(
    model: cp_model.CpModel,
    prepared: Prepared,
    rows: list[Row],
    deadline: float,
    started: float,
    *,
    cap_seconds: float | None = None,
) -> _SearchResult:
    solver = cp_model.CpSolver()
    solver.parameters.num_workers = 1
    solver.parameters.random_seed = 0
    callback = _FirstCandidate(prepared, rows, started)
    solve_started = monotonic()
    remaining = deadline - solve_started
    if cap_seconds is not None:
        remaining = min(remaining, cap_seconds)
    if remaining <= 0:
        return _SearchResult("NOT_RUN")
    solver.parameters.max_time_in_seconds = remaining
    status = solver.solve(model, callback)
    duration = monotonic() - solve_started
    if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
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
