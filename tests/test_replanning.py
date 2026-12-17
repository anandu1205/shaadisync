"""Verify minimum-disruption results against an exhaustive synthetic reference."""

from dataclasses import replace
from itertools import combinations, product
import json
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from backend.domain.replanning import Relocation, ReplanLimits
from backend.domain.seating import Assignment, Guest, SeatingInput, SeatingInvariantError, Table, Zone
from backend.optimization import replan
from backend.optimization.verification import compare_assignments, score_assignment, verify_assignment
from benchmarks.m4b_replan import fixture_problem


FIXTURES = Path(__file__).resolve().parents[1] / "benchmarks" / "fixtures" / "replan"


def enumerated_optimum(problem, previous):
    """Enumerate plain assignments with no optimizer state or lower bound."""
    active = tuple(guest.id for guest in problem.guests if guest.active)
    enabled = tuple(table.id for table in problem.tables if table.enabled)
    old = {seat.guest_id: seat.table_id for seat in previous}
    best = None
    for destinations in product(enabled, repeat=len(active)):
        assignments = tuple(Assignment(guest, table) for guest, table in zip(active, destinations, strict=True))
        if verify_assignment(problem, assignments):
            continue
        moves = sum(guest in old and old[guest] != table for guest, table in zip(active, destinations, strict=True))
        objective = (moves, score_assignment(problem, assignments).total)
        if best is None or objective < best:
            best = objective
    return best


class ReplanTest(TestCase):
    def test_change_categories_exclude_added_cancelled_and_unchanged_from_moves(self):
        comparison = compare_assignments(
            (Assignment("b", "1"), Assignment("a", "1"), Assignment("c", "2")),
            (Assignment("d", "2"), Assignment("a", "3"), Assignment("b", "1")),
        )
        self.assertEqual(comparison.moved, (Relocation("a", "1", "3"),))
        self.assertEqual(comparison.added, (Assignment("d", "2"),))
        self.assertEqual(comparison.cancelled, (Assignment("c", "2"),))
        self.assertEqual(comparison.relocation_count, 1)
        with self.assertRaises(SeatingInvariantError):
            compare_assignments((), (Assignment("a", "1"), Assignment("a", "1")))

    def test_historical_small_cases_match_exhaustive_minima_and_prove_both_stages(self):
        for path in sorted(FIXTURES.glob("small*.json")):
            fixture = json.loads(path.read_text(encoding="utf-8"))
            problem, previous = fixture_problem(fixture["case"], zone_preferences=False)
            optimum = enumerated_optimum(problem, previous)
            expected = fixture["expected_lexicographic_objective"]
            with self.subTest(case=path.stem):
                self.assertEqual(optimum, None if expected is None else tuple(expected))
                result = replan.solve_replan(problem, previous)
                if optimum is None:
                    self.assertEqual(result.seating.status, "INFEASIBLE")
                    self.assertIsNone(result.seating.assignments)
                    continue
                self.assertLessEqual(replan.relocation_lower_bound(problem, previous), optimum[0])
                self.assertTrue(result.relocation_proven)
                self.assertTrue(result.seating.proven_optimal)
                self.assertFalse(verify_assignment(problem, result.seating.assignments))
                self.assertEqual(
                    (result.comparison.relocation_count, result.seating.preference.total), optimum
                )

    def test_structural_bound_is_sound_with_overlapping_forces_pairs_locks_and_turnover(self):
        previous = tuple(Assignment(guest, "t1") for guest in ("a", "b", "c", "d"))
        guests = tuple(Guest(guest, f"Guest {guest}") for guest in ("a", "b", "c", "d", "new"))
        tables = (
            Table("t1", "Table 1", 4, "z"),
            Table("t2", "Table 2", 4, "z", accessible=True),
            Table("t3", "Table 3", 3, "z", accessible=True),
        )
        candidate_pairs = list(combinations(("a", "b", "c", "d"), 2))
        case_count = 0
        for edge_pattern in ((), tuple(candidate_pairs[:3]), tuple(candidate_pairs[1:]), tuple(candidate_pairs)):
            for access in ((), ("a",), ("a", "d")):
                for close_old in (False, True):
                    for cancelled in (False, True):
                        for locked in (False, True):
                            case_guests = tuple(
                                replace(guest, requires_access=guest.id in access, active=guest.id != "d" or not cancelled)
                                for guest in guests
                            )
                            case_tables = (replace(tables[0], enabled=not close_old), *tables[1:])
                            problem = SeatingInput(
                                case_guests, case_tables, (Zone("z", "Zone"),), separations=edge_pattern,
                                locks=(("b", "t2"),) if locked else (),
                            )
                            optimum = enumerated_optimum(problem, previous)
                            if optimum is not None:
                                case_count += 1
                                bound = replan.relocation_lower_bound(problem, previous)
                                self.assertGreaterEqual(bound, 0)
                                self.assertLessEqual(bound, optimum[0], (access, edge_pattern, close_old, cancelled, locked))
        self.assertGreaterEqual(case_count, 90)

    def test_prior_preferred_zone_does_not_override_zero_relocations(self):
        problem = SeatingInput(
            (Guest("a", "Guest A", preferred_zone_id="z2"),),
            (Table("t1", "Table 1", 1, "z1"), Table("t2", "Table 2", 1, "z2")),
            (Zone("z1", "Zone One"), Zone("z2", "Zone Two")),
        )
        previous = (Assignment("a", "t1"),)
        result = replan.solve_replan(problem, previous)
        self.assertEqual(enumerated_optimum(problem, previous), (0, 1))
        self.assertTrue(result.relocation_proven)
        self.assertEqual(result.comparison.relocation_count, 0)
        self.assertEqual(result.seating.preference.missed_zones, 1)
        self.assertEqual(result.seating.assignments, previous)

    def test_unknown_relocation_retains_validated_nonminimal_fallback_without_proof(self):
        guests = tuple(Guest(name, f"Guest {name}") for name in ("a", "b", "c"))
        problem = SeatingInput(
            guests, (Table("t1", "Table One", 1, "z"), Table("t2", "Table Two", 3, "z")),
            (Zone("z", "Zone"),),
        )
        previous = (Assignment("a", "t1"), Assignment("b", "t1"), Assignment("c", "t2"))
        fallback = tuple(Assignment(guest.id, "t2") for guest in guests)
        self.assertEqual(enumerated_optimum(problem, previous), (1, 0))
        with (
            patch.object(replan, "_construct_candidate", return_value=fallback),
            patch.object(replan, "_solve", return_value=replan._SearchResult("UNKNOWN")) as solve,
        ):
            result = replan.solve_replan(problem, previous)
        self.assertGreaterEqual(solve.call_count, 1)
        self.assertEqual(result.seating.status, "FEASIBLE")
        self.assertEqual(result.seating.solver_status, "NOT_RUN")
        self.assertEqual(result.relocation_solver_status, "UNKNOWN")
        self.assertFalse(result.relocation_proven)
        self.assertFalse(result.seating.proven_optimal)
        self.assertFalse(verify_assignment(problem, result.seating.assignments))
        self.assertEqual(result.comparison.relocation_count, 2)

    def test_unknown_preferences_preserve_independent_relocation_proof(self):
        problem = SeatingInput(
            (Guest("a", "Guest A", prefers_heat=True),),
            (Table("t", "Table", 1, "z"),), (Zone("z", "Zone"),),
        )
        previous = (Assignment("a", "t"),)
        with patch.object(replan, "_solve", return_value=replan._SearchResult("UNKNOWN")) as solve:
            result = replan.solve_replan(problem, previous)
        self.assertEqual(solve.call_count, 1)
        self.assertEqual(result.seating.solver_status, "UNKNOWN")
        self.assertEqual(result.relocation_solver_status, "NOT_RUN")
        self.assertTrue(result.relocation_proven)
        self.assertFalse(result.seating.proven_optimal)
        self.assertEqual(result.comparison.relocation_count, 0)

    def test_expired_time_budget_returns_unknown_when_prior_plan_is_incomplete(self):
        problem = SeatingInput(
            (Guest("a", "Guest A"), Guest("new", "New Guest")),
            (Table("t", "Table", 2, "z"),), (Zone("z", "Zone"),),
        )
        with patch.object(replan, "_solve") as solve:
            result = replan.solve_replan(problem, (Assignment("a", "t"),), limits=ReplanLimits(0, 0, 0))
        solve.assert_not_called()
        self.assertEqual(result.seating.status, "UNKNOWN")
        self.assertEqual(result.relocation_solver_status, "NOT_RUN")
        self.assertIsNone(result.seating.assignments)
