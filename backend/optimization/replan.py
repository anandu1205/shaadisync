"""Minimum-disruption replanning with independent lexicographic proofs."""

from dataclasses import dataclass
from math import floor, isclose, isfinite
from random import Random
from time import monotonic

from backend.domain.replanning import RelocationComparison, ReplanLimits, ReplanResult
from backend.domain.seating import Assignment, PlanSource, PreferenceScore, SeatingInput, SeatingInvariantError, SeatingResult

from ._construct import construct as _construct_candidate
from ._model import (
    _SearchResult, add_hints, build_model, preference_expression, solve_model as _solve, validated_score,
)
from ._problem import Prepared, prepare
from .verification import compare_assignments, verify_assignment


@dataclass(frozen=True, slots=True)
class _Candidate:
    assignments: tuple[Assignment, ...]
    preference: PreferenceScore
    comparison: RelocationComparison
    source: PlanSource

    @property
    def moves(self) -> int:
        return self.comparison.relocation_count


def _old_tables(previous: tuple[Assignment, ...]) -> dict[str, str]:
    tables = {seat.guest_id: seat.table_id for seat in previous}
    if len(tables) != len(previous):
        raise SeatingInvariantError("Accepted plan contains duplicate guest assignments")
    return tables


def _structural_bound(
    prepared: Prepared, old_tables: dict[str, str], compatible: dict[int, int]
) -> int:
    surviving = {index for index, guest in enumerate(prepared.guests) if guest.id in old_tables}
    # A survivor whose old table is absent from their current domain must move.
    charged = surviving - compatible.keys()
    minimum = len(charged)
    for guest, neighbors in enumerate(prepared.neighbors):
        if guest not in compatible or guest in charged:
            continue
        for peer in neighbors:
            if peer > guest and peer not in charged and compatible[guest] == compatible.get(peer):
                # One endpoint of this violated separation must move. Do not reuse
                # either endpoint in another pair or charge a move already forced.
                charged.update((guest, peer))
                minimum += 1
                break
    return minimum


def _compatible_positions(prepared: Prepared, old_tables: dict[str, str]) -> dict[int, int]:
    indices = {table.id: index for index, table in enumerate(prepared.tables)}
    compatible = {}
    for index, guest in enumerate(prepared.guests):
        old = indices.get(old_tables.get(guest.id))
        if old is not None and prepared.eligible[index] & (1 << old):
            compatible[index] = old
    return compatible


def relocation_lower_bound(problem: SeatingInput, previous: tuple[Assignment, ...]) -> int:
    """Count mandatory moves and vertex-disjoint separation conflicts among survivors."""
    prepared = prepare(problem)
    old = _old_tables(previous)
    return _structural_bound(prepared, old, _compatible_positions(prepared, old))


def _matches(value: float | None, score: int) -> bool:
    return value is not None and isclose(value, score, abs_tol=1e-6, rel_tol=0)


def solve_replan(
    problem: SeatingInput,
    previous: tuple[Assignment, ...],
    *,
    limits: ReplanLimits = ReplanLimits(),
) -> ReplanResult:
    """Minimize relocation first, then improve preferences at the proven minimum."""
    if any(not isfinite(value) or value < 0 for value in (
        limits.total_seconds, limits.validation_reserve_seconds, limits.first_search_seconds,
    )):
        raise ValueError("Replan limits must be finite and nonnegative")

    started = monotonic()
    deadline = started + limits.total_seconds - limits.validation_reserve_seconds
    prepared = prepare(problem)
    if prepared.contradiction is not None:
        return ReplanResult(SeatingResult(
            status="INFEASIBLE", diagnostic=prepared.contradiction, total_seconds=monotonic() - started,
        ))
    old = _old_tables(previous)
    compatible = _compatible_positions(prepared, old)
    lower_bound = _structural_bound(prepared, old, compatible)
    best: _Candidate | None = None
    first_candidate_seconds = None
    relocation = _SearchResult("NOT_RUN")
    preference = _SearchResult("NOT_RUN")
    solver_seconds = 0.0

    def consider(
        assignments: tuple[Assignment, ...], source: PlanSource, first_elapsed: float | None = None
    ) -> _Candidate:
        nonlocal best, first_candidate_seconds
        candidate = _Candidate(
            assignments, validated_score(problem, assignments), compare_assignments(previous, assignments), source
        )
        if first_candidate_seconds is None:
            first_candidate_seconds = monotonic() - started if first_elapsed is None else first_elapsed
        if candidate.moves < lower_bound:
            raise SeatingInvariantError("Verified move count contradicts the relocation lower bound")
        if best is None or (candidate.moves, candidate.preference.total) < (best.moves, best.preference.total):
            best = candidate
        return candidate

    def result(*, infeasible: bool = False, preference_proven: bool = False) -> ReplanResult:
        return ReplanResult(
            seating=SeatingResult(
                status="INFEASIBLE" if infeasible else "OPTIMAL" if preference_proven else "FEASIBLE" if best else "UNKNOWN",
                solver_status=preference.solver_status,
                assignments=best.assignments if best else None,
                preference=best.preference if best else None,
                source=best.source if best else None,
                best_bound=preference.best_bound,
                proven_optimal=preference_proven,
                first_candidate_seconds=first_candidate_seconds,
                total_seconds=monotonic() - started,
                solver_seconds=solver_seconds,
            ),
            relocation_solver_status=relocation.solver_status,
            relocation_lower_bound=None if infeasible else lower_bound,
            relocation_proven=best is not None and best.moves == lower_bound,
            comparison=best.comparison if best else None,
        )

    # Remove departed guests before checking whether the predecessor still constitutes
    # a complete plan. A previous valid plan can become incomplete or invalid here.
    survivors = {guest.id for guest in prepared.guests}
    retained = tuple(seat for seat in previous if seat.guest_id in survivors)
    if not verify_assignment(problem, retained):
        consider(retained, "heuristic")
    elif monotonic() < deadline:
        candidate = _construct_candidate(prepared, Random(0), min(deadline, monotonic() + 0.20), compatible)
        if candidate is not None:
            consider(candidate, "heuristic")

    if monotonic() >= deadline:
        return result()
    built = build_model(prepared, deadline)
    if built is None:
        return result()
    model, rows = built
    moves = sum(guest.id in old for guest in prepared.guests) - sum(
        rows[guest][table] for guest, table in compatible.items()
    )

    if best is None or best.moves > lower_bound:
        model.minimize(moves)
        add_hints(model, prepared, rows, best.assignments if best else previous, [], require_complete=best is not None)
        first_deadline = min(deadline, monotonic() + limits.first_search_seconds)
        relocation = _solve(model, prepared, rows, first_deadline, started)
        solver_seconds += relocation.solver_seconds
        if relocation.solver_status in ("UNKNOWN", "NOT_RUN") and monotonic() < deadline:
            raw_bound = relocation.best_bound
            if raw_bound is not None and isfinite(raw_bound):
                lower_bound = max(lower_bound, floor(raw_bound))
            if best is not None and lower_bound > best.moves:
                raise SeatingInvariantError("Relocation bound contradicts a verified plan")
            if best is None or best.moves > lower_bound:
                retry = _solve(model, prepared, rows, deadline, started)
                solver_seconds += retry.solver_seconds
                if retry.solver_status != "NOT_RUN":
                    relocation = retry

        if relocation.solver_status == "MODEL_INVALID":
            raise SeatingInvariantError("Relocation model is invalid")
        if relocation.solver_status == "INFEASIBLE":
            if best is not None:
                raise SeatingInvariantError("Relocation infeasibility contradicts a verified plan")
            return result(infeasible=True)
        if relocation.solver_status in ("FEASIBLE", "OPTIMAL"):
            if relocation.assignments is None:
                raise SeatingInvariantError("Relocation solver did not return a plan")
            candidate = consider(relocation.assignments, "solver", relocation.first_candidate_seconds)
            if not _matches(relocation.objective, candidate.moves):
                raise SeatingInvariantError("Relocation objective disagrees with independent move count")
            if relocation.solver_status == "OPTIMAL":
                if not _matches(relocation.best_bound, candidate.moves):
                    raise SeatingInvariantError("Relocation proof has no matching bound")
                lower_bound = max(lower_bound, candidate.moves)
        raw_bound = relocation.best_bound
        if raw_bound is not None and isfinite(raw_bound):
            lower_bound = max(lower_bound, floor(raw_bound))
        if best is not None and lower_bound > best.moves:
            raise SeatingInvariantError("Relocation bound contradicts a verified plan")

    if best is None or best.moves != lower_bound or monotonic() >= deadline:
        return result()

    model.add(moves == best.moves)
    expression = preference_expression(model, prepared, rows, deadline)
    if expression is None:
        return result()
    objective, group_flags = expression
    model.minimize(objective)
    add_hints(model, prepared, rows, best.assignments, group_flags, require_complete=True)
    preference = _solve(model, prepared, rows, deadline, started)
    solver_seconds += preference.solver_seconds
    if preference.solver_status in ("INFEASIBLE", "MODEL_INVALID"):
        raise SeatingInvariantError("Preference stage contradicts a verified minimum-move plan")
    if preference.solver_status in ("FEASIBLE", "OPTIMAL"):
        if preference.assignments is None:
            raise SeatingInvariantError("Preference solver did not return a plan")
        candidate = consider(preference.assignments, "solver", preference.first_candidate_seconds)
        if candidate.moves != lower_bound or not _matches(preference.objective, candidate.preference.total):
            raise SeatingInvariantError("Preference solver result disagrees with independent verification")
        if preference.solver_status == "OPTIMAL" and (
            not _matches(preference.best_bound, candidate.preference.total) or candidate.preference.total != best.preference.total
        ):
            raise SeatingInvariantError("Preference proof disagrees with the verified optimum")
    if preference.best_bound is not None and preference.best_bound > best.preference.total + 1e-6:
        raise SeatingInvariantError("Preference bound contradicts a verified plan")
    return result(preference_proven=preference.solver_status == "OPTIMAL")
