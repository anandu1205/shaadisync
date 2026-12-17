"""Index immutable inputs for the two search strategies."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Iterator

from backend.domain.seating import Assignment, Guest, SeatingInput, Table


@dataclass(slots=True)
class Prepared:
    problem: SeatingInput
    guests: tuple[Guest, ...]
    tables: tuple[Table, ...]
    eligible: tuple[int, ...]
    accessible_tables: int
    locks: dict[int, int]
    neighbors: tuple[tuple[int, ...], ...]
    family_of: tuple[int, ...]
    families: tuple[tuple[int, ...], ...]
    contradiction: str | None

    def assignments(self, positions: list[int]) -> tuple[Assignment, ...]:
        return tuple(
            Assignment(guest.id, self.tables[table].id)
            for guest, table in zip(self.guests, positions, strict=True)
        )


def members(mask: int) -> Iterator[int]:
    """Yield set indices in ascending order."""
    while mask:
        bit = mask & -mask
        yield bit.bit_length() - 1
        mask ^= bit


def seat_penalty(guest: Guest, table: Table) -> int:
    """Personal portion E + Z of the objective."""
    return int(guest.prefers_heat and not table.heated) + int(
        guest.preferred_zone_id is not None
        and guest.preferred_zone_id != table.zone_id
    )


def prepare(problem: SeatingInput) -> Prepared:
    guests = tuple(sorted((g for g in problem.guests if g.active), key=lambda g: g.id))
    tables = tuple(sorted((t for t in problem.tables if t.enabled), key=lambda t: t.id))
    guests_by_id = {guest.id: index for index, guest in enumerate(guests)}
    tables_by_id = {table.id: index for index, table in enumerate(tables)}
    all_tables = (1 << len(tables)) - 1
    accessible_tables = sum(1 << index for index, table in enumerate(tables) if table.accessible)
    eligible = [accessible_tables if guest.requires_access else all_tables for guest in guests]
    locks: dict[int, int] = {}
    contradiction = None

    for guest_id, table_id in problem.locks:
        if guest_id not in guests_by_id:
            continue
        guest = guests_by_id[guest_id]
        table = tables_by_id.get(table_id)
        if table is None:
            contradiction = "locked_table_unavailable"
        elif not eligible[guest] & (1 << table):
            contradiction = "locked_table_inaccessible"
        elif guest in locks and locks[guest] != table:
            contradiction = "conflicting_locks"
        else:
            locks[guest] = table

    neighbors: list[set[int]] = [set() for _ in guests]
    for guest_id, peer_id in problem.separations:
        if guest_id in guests_by_id and peer_id in guests_by_id:
            guest, peer = guests_by_id[guest_id], guests_by_id[peer_id]
            neighbors[guest].add(peer)
            neighbors[peer].add(guest)
            if guest == peer or (guest in locks and locks[guest] == locks.get(peer)):
                contradiction = "locked_separation_conflict"

    for guest, table in locks.items():
        eligible[guest] = 1 << table

    locked_counts = Counter(locks.values())
    accessible_seats = sum(
        table.capacity - locked_counts[index]
        for index, table in enumerate(tables)
        if table.accessible
    )
    unlocked_accessible_guests = sum(
        g.requires_access for index, g in enumerate(guests) if index not in locks
    )
    if contradiction is None:
        if len(guests) > sum(table.capacity for table in tables):
            contradiction = "insufficient_capacity"
        elif any(count > tables[index].capacity for index, count in locked_counts.items()):
            contradiction = "locked_capacity_exceeded"
        elif unlocked_accessible_guests > accessible_seats:
            contradiction = "insufficient_accessible_capacity"

    grouped: dict[tuple[bool, str], list[int]] = defaultdict(list)
    for index, guest in enumerate(guests):
        key = (guest.group_id is not None, guest.group_id if guest.group_id is not None else guest.id)
        grouped[key].append(index)
    families = tuple(tuple(group) for group in grouped.values())
    family_of = [0] * len(guests)
    for family, group in enumerate(families):
        for guest in group:
            family_of[guest] = family

    return Prepared(
        problem, guests, tables, tuple(eligible), accessible_tables, locks,
        tuple(tuple(sorted(peers)) for peers in neighbors), tuple(family_of), families,
        contradiction,
    )
