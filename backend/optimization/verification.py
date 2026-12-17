"""Check and score plain assignments independently of the optimizer model."""

from collections import Counter, defaultdict
from collections.abc import Iterable

from backend.domain.replanning import Relocation, RelocationComparison
from backend.domain.seating import Assignment, PreferenceScore, SeatingInput, SeatingInvariantError


def verify_assignment(problem: SeatingInput, assignments: Iterable[Assignment]) -> tuple[str, ...]:
    """Return deterministic diagnostics for incomplete or invalid assignments."""
    guests = {guest.id: guest for guest in problem.guests}
    tables = {table.id: table for table in problem.tables}
    errors = []
    for kind, ids in (
        ("guest", [guest.id for guest in problem.guests]),
        ("table", [table.id for table in problem.tables]),
        ("zone", [zone.id for zone in problem.zones]),
    ):
        if any(not value or not value.strip() for value in ids):
            errors.append(f"invalid_{kind}_id")
        if len(set(ids)) != len(ids):
            errors.append(f"duplicate_{kind}_id")

    by_guest: dict[str, list[str]] = defaultdict(list)
    occupancy: Counter[str] = Counter()
    for assignment in assignments:
        guest = guests.get(assignment.guest_id)
        table = tables.get(assignment.table_id)
        by_guest[assignment.guest_id].append(assignment.table_id)
        if guest is None:
            errors.append(f"unknown_guest:{assignment.guest_id}")
        elif not guest.active:
            errors.append(f"cancelled_guest:{assignment.guest_id}")
        if table is None:
            errors.append(f"unknown_table:{assignment.table_id}")
            continue
        occupancy[table.id] += 1
        if not table.enabled:
            errors.append(f"closed_table:{table.id}")
        if guest is not None and guest.requires_access and not table.accessible:
            errors.append(f"accessibility:{guest.id}")

    errors.extend(f"duplicate_assignment:{guest_id}" for guest_id, seats in by_guest.items() if len(seats) > 1)
    errors.extend(f"missing_guest:{guest.id}" for guest in problem.guests if guest.active and guest.id not in by_guest)
    errors.extend(f"capacity:{table_id}" for table_id, seats in occupancy.items() if seats > tables[table_id].capacity)

    active = {guest.id for guest in problem.guests if guest.active}
    for left, right in problem.separations:
        if left in active and right in active and set(by_guest[left]).intersection(by_guest[right]):
            errors.append(f"separation:{left}:{right}")
    for guest_id, table_id in problem.locks:
        if guest_id in active and by_guest[guest_id] != [table_id]:
            errors.append(f"lock:{guest_id}")
    return tuple(sorted(set(errors)))


def score_assignment(problem: SeatingInput, assignments: Iterable[Assignment]) -> PreferenceScore:
    """Recompute E, F and Z from a complete validated arrangement."""
    seats = tuple(assignments)
    if verify_assignment(problem, seats):
        raise SeatingInvariantError("Cannot score an invalid seating arrangement")
    by_guest = {seat.guest_id: seat.table_id for seat in seats}
    tables = {table.id: table for table in problem.tables}
    group_tables: dict[str, set[str]] = defaultdict(set)
    missed_heat = 0
    missed_zones = 0
    for guest in problem.guests:
        if not guest.active:
            continue
        table = tables[by_guest[guest.id]]
        missed_heat += int(guest.prefers_heat and not table.heated)
        missed_zones += int(guest.preferred_zone_id is not None and guest.preferred_zone_id != table.zone_id)
        if guest.group_id is not None:
            group_tables[guest.group_id].add(table.id)
    return PreferenceScore(missed_heat, sum(len(used) - 1 for used in group_tables.values()), missed_zones)



def compare_assignments(
    previous: Iterable[Assignment], candidate: Iterable[Assignment]
) -> RelocationComparison:
    """Compare stable guest identities without relying on solver or table state."""
    def indexed(assignments: Iterable[Assignment]) -> dict[str, Assignment]:
        by_guest: dict[str, Assignment] = {}
        for assignment in assignments:
            if assignment.guest_id in by_guest:
                raise SeatingInvariantError("Cannot compare seating with duplicate guest assignments")
            by_guest[assignment.guest_id] = assignment
        return by_guest

    before, after = indexed(previous), indexed(candidate)
    moved = tuple(
        Relocation(guest_id, before[guest_id].table_id, after[guest_id].table_id)
        for guest_id in sorted(before.keys() & after.keys())
        if before[guest_id].table_id != after[guest_id].table_id
    )
    added = tuple(after[guest_id] for guest_id in sorted(after.keys() - before.keys()))
    cancelled = tuple(before[guest_id] for guest_id in sorted(before.keys() - after.keys()))
    return RelocationComparison(moved, added, cancelled)