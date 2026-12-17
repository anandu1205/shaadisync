"""Bounded initial seating with independently verified fallbacks."""

from math import isclose, isfinite
from random import Random
from time import monotonic

from backend.domain.seating import (
    Assignment, PreferenceScore, SeatingInput, SeatingInvariantError, SeatingResult, SolveLimits,
)

from ._construct import construct as _construct_candidate, polish
from ._model import _SearchResult, add_hints, build_model, preference_expression, solve_model, validated_score
from ._problem import Prepared, prepare


def _search(
    prepared: Prepared,
    incumbent: tuple[Assignment, ...] | None,
    deadline: float,
    seeded_solver_seconds: float,
) -> _SearchResult:
    started = monotonic()
    built = build_model(prepared, deadline)
    if built is None:
        return _SearchResult("NOT_RUN")
    model, rows = built
    preference = preference_expression(model, prepared, rows, deadline)
    if preference is None:
        return _SearchResult("NOT_RUN")
    objective, flags = preference
    model.minimize(objective)
    if incumbent is not None:
        add_hints(model, prepared, rows, incumbent, flags, require_complete=True)
    return solve_model(
        model, prepared, rows, deadline, started,
        cap_seconds=seeded_solver_seconds if incumbent is not None else None,
    )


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
        verified = validated_score(problem, candidate)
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
        verified = validated_score(problem, search.assignments)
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
