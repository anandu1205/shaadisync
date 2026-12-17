"""Tests for solver status, the independent small oracle, and deadline fallback."""

from itertools import product
from unittest import TestCase
from unittest.mock import patch

from backend.domain.seating import Assignment, Guest, SeatingInput, SolveLimits, Table, Zone
from backend.optimization import initial
from backend.optimization.verification import score_assignment, verify_assignment


def exhaustive_scores(problem: SeatingInput) -> list[int]:
    active_ids = [guest.id for guest in problem.guests if guest.active]
    candidates = []
    for tables in product(problem.tables, repeat=len(active_ids)):
        assignments = tuple(Assignment(guest, table.id) for guest, table in zip(active_ids, tables, strict=True))
        if not verify_assignment(problem, assignments):
            candidates.append(score_assignment(problem, assignments).total)
    return candidates


class InitialSeatingTest(TestCase):
    def setUp(self):
        self.zones = (Zone("z1", "Entrance"), Zone("z2", "Window"))
        self.positive_penalty = SeatingInput(
            (Guest("g1", "Guest 1", prefers_heat=True),),
            (Table("t1", "Table 1", 1, "z1"),),
            self.zones,
        )

    def test_small_optimum_with_all_soft_terms_matches_exhaustive_oracle(self):
        problem = SeatingInput(
            (
                Guest("g1", "Guest 1", group_id="family", prefers_heat=True, requires_access=True, preferred_zone_id="z2"),
                Guest("g2", "Guest 2", group_id="family", prefers_heat=True, preferred_zone_id="z2"),
                Guest("g3", "Guest 3"),
                Guest("g4", "Cancelled", active=False, requires_access=True),
            ),
            (
                Table("t1", "Table 1", 2, "z1", accessible=True),
                Table("t2", "Table 2", 2, "z2", heated=True),
                Table("t3", "Closed", 4, "z2", enabled=False, heated=True, accessible=True),
            ),
            self.zones,
            separations=(("g1", "g2"), ("g1", "g4")),
            locks=(("g3", "t2"), ("g4", "t3")),
        )
        scores = exhaustive_scores(problem)
        self.assertTrue(scores)
        result = initial.solve_initial(problem)
        self.assertEqual(result.status, "OPTIMAL")
        self.assertTrue(result.proven_optimal)
        self.assertEqual(result.solver_status, "OPTIMAL")
        self.assertIsNotNone(result.assignments)
        self.assertFalse(verify_assignment(problem, result.assignments))
        self.assertEqual(result.preference.total, min(scores))
        self.assertEqual(result.best_bound, min(scores))

    def test_proven_contradiction_does_not_invoke_solver(self):
        problem = SeatingInput(
            (Guest("g1", "Guest 1"), Guest("g2", "Guest 2")),
            (Table("t1", "Table 1", 2, "z1"),),
            self.zones,
            separations=(("g1", "g2"),),
            locks=(("g1", "t1"), ("g2", "t1")),
        )
        self.assertEqual(exhaustive_scores(problem), [])
        with patch.object(initial, "_search") as search:
            result = initial.solve_initial(problem)
        search.assert_not_called()
        self.assertEqual((result.status, result.solver_status), ("INFEASIBLE", "NOT_RUN"))
        self.assertIsNone(result.assignments)

    def test_heuristic_failure_then_real_solver_can_find_valid_candidate(self):
        with patch.object(initial, "_construct_candidate", return_value=None) as construct:
            result = initial.solve_initial(self.positive_penalty)
        construct.assert_called()
        self.assertEqual(result.status, "OPTIMAL")
        self.assertEqual(result.source, "solver")
        self.assertFalse(verify_assignment(self.positive_penalty, result.assignments))
        self.assertEqual(result.preference.total, 1)

    def test_heuristic_failure_with_solver_unknown_is_not_infeasibility(self):
        with (
            patch.object(initial, "_construct_candidate", return_value=None),
            patch.object(initial, "_search", return_value=initial._SearchResult("UNKNOWN")),
        ):
            result = initial.solve_initial(self.positive_penalty)
        self.assertEqual((result.status, result.solver_status), ("UNKNOWN", "UNKNOWN"))
        self.assertIsNone(result.assignments)
        self.assertFalse(result.proven_optimal)

    def test_forced_solver_timeout_keeps_validated_heuristic_incumbent(self):
        with patch.object(initial, "_search", return_value=initial._SearchResult("UNKNOWN")) as search:
            result = initial.solve_initial(self.positive_penalty)
        search.assert_called_once()
        self.assertEqual((result.status, result.solver_status, result.source), ("FEASIBLE", "UNKNOWN", "heuristic"))
        self.assertFalse(result.proven_optimal)
        self.assertFalse(verify_assignment(self.positive_penalty, result.assignments))
        self.assertEqual(result.preference.total, 1)
        self.assertLessEqual(result.first_candidate_seconds, result.total_seconds)
        self.assertLess(result.total_seconds, SolveLimits().total_seconds)

    def test_expired_budget_skips_solver(self):
        limits = SolveLimits(total_seconds=0.0, validation_reserve_seconds=0.0)
        with patch.object(initial, "_search") as search:
            result = initial.solve_initial(self.positive_penalty, limits=limits)
        search.assert_not_called()
        self.assertEqual((result.status, result.solver_status), ("UNKNOWN", "NOT_RUN"))
        self.assertIsNone(result.assignments)

    def test_actual_solver_tiny_budget_returns_the_validated_fallback(self):
        guest_count = 60
        problem = SeatingInput(
            tuple(
                Guest(f"g{i}", f"Guest {i}", group_id=f"group-{i % 8}", prefers_heat=True, preferred_zone_id="z2")
                for i in range(guest_count)
            ),
            tuple(Table(f"t{i}", f"Table {i}", 10, "z2" if i == 0 else "z1", heated=i == 0) for i in range(6)),
            self.zones,
        )
        limits = SolveLimits(seeded_solver_seconds=1e-6)
        result = initial.solve_initial(problem, limits=limits)
        self.assertGreater(result.solver_seconds, 0.0)
        self.assertEqual((result.status, result.solver_status, result.source), ("FEASIBLE", "UNKNOWN", "heuristic"))
        self.assertFalse(result.proven_optimal)
        self.assertFalse(verify_assignment(problem, result.assignments))
        self.assertEqual(score_assignment(problem, result.assignments), result.preference)
        self.assertLess(result.total_seconds, limits.total_seconds)
