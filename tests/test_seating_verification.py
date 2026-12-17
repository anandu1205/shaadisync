"""Independent verification tests over small synthetic records."""

from dataclasses import replace
from unittest import TestCase

from backend.domain.seating import Assignment, Guest, PreferenceScore, SeatingInput, SeatingInvariantError, Table, Zone
from backend.optimization.verification import score_assignment, verify_assignment


class IndependentVerifierTest(TestCase):
    def setUp(self):
        self.problem = SeatingInput(
            (
                Guest("g1", "Guest 1", group_id="family", prefers_heat=True, requires_access=True, preferred_zone_id="z2"),
                Guest("g2", "Guest 2", group_id="family", preferred_zone_id="z2"),
                Guest("g3", "Cancelled", active=False, group_id="family", prefers_heat=True, requires_access=True),
            ),
            (
                Table("t1", "Table 1", 1, "z1", accessible=True),
                Table("t2", "Table 2", 1, "z2", heated=True),
                Table("t3", "Closed", 3, "z2", enabled=False, accessible=True, heated=True),
            ),
            (Zone("z1", "Entrance"), Zone("z2", "Window")),
            separations=(("g1", "g2"), ("g1", "g3")),
            locks=(("g1", "t1"), ("g3", "t3")),
        )
        self.first = Assignment("g1", "t1")
        self.second = Assignment("g2", "t2")

    def test_valid_complete_and_independent_weighted_penalty(self):
        assignments = (self.first, self.second)
        self.assertEqual(verify_assignment(self.problem, assignments), ())
        score = score_assignment(self.problem, assignments)
        self.assertEqual(score, PreferenceScore(missed_heat=1, family_fragments=1, missed_zones=1))
        self.assertEqual(score.total, 4)

    def test_missing_duplicate_and_unknown_identifiers(self):
        errors = verify_assignment(
            self.problem, (self.first, self.first, Assignment("absent", "missing"))
        )
        for diagnostic in ("duplicate_assignment:g1", "missing_guest:g2", "unknown_guest:absent", "unknown_table:missing"):
            self.assertIn(diagnostic, errors)
        with self.assertRaises(SeatingInvariantError):
            score_assignment(self.problem, (self.first,))

    def test_capacity_separation_and_closed_table(self):
        together = verify_assignment(self.problem, (self.first, Assignment("g2", "t1")))
        self.assertIn("capacity:t1", together)
        self.assertIn("separation:g1:g2", together)
        closed = verify_assignment(self.problem, (self.first, Assignment("g2", "t3")))
        self.assertIn("closed_table:t3", closed)

    def test_accessibility_locks_and_cancelled_guests(self):
        errors = verify_assignment(self.problem, (Assignment("g1", "t2"), self.second, Assignment("g3", "t1")))
        for diagnostic in ("accessibility:g1", "lock:g1", "cancelled_guest:g3"):
            self.assertIn(diagnostic, errors)

    def test_duplicate_and_invalid_source_ids(self):
        invalid = replace(
            self.problem, guests=(*self.problem.guests, self.problem.guests[0], Guest(" ", "Invalid")),
            zones=(*self.problem.zones, self.problem.zones[0]),
        )
        errors = verify_assignment(invalid, (self.first, self.second))
        self.assertIn("invalid_guest_id", errors)
        self.assertIn("duplicate_guest_id", errors)
        self.assertIn("duplicate_zone_id", errors)
