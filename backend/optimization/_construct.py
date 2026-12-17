"""Deterministic most-constrained-first construction and bounded local moves."""

from collections import Counter
from random import Random
from time import monotonic

from backend.domain.seating import Assignment

from ._problem import Prepared, members, seat_penalty


def construct(
    prepared: Prepared,
    randomizer: Random,
    deadline: float,
    old_positions: dict[int, int] | None = None,
) -> tuple[Assignment, ...] | None:
    guests, tables = prepared.guests, prepared.tables
    remaining = [table.capacity for table in tables]
    available = sum(1 << t for t, capacity in enumerate(remaining) if capacity)
    family_counts = [Counter() for _ in prepared.families]
    family_remaining = list(map(len, prepared.families))
    degrees = list(map(len, prepared.neighbors))
    positions = [-1] * len(guests)
    blocked = [0] * len(guests)
    unassigned = set(range(len(guests)))
    accessible_need = sum(guest.requires_access for guest in guests)
    accessible_left = sum(table.capacity for table in tables if table.accessible)
    guest_ties = [randomizer.random() for _ in guests]
    table_ties = [randomizer.random() for _ in tables]
    fit_weight = randomizer.choice((0.25, 0.3, 0.45, 0.6))

    def place(guest: int, table: int) -> None:
        nonlocal available, accessible_need, accessible_left
        bit = 1 << table
        positions[guest] = table
        unassigned.remove(guest)
        remaining[table] -= 1
        family = prepared.family_of[guest]
        family_counts[family][table] += 1
        family_remaining[family] -= 1
        if remaining[table] == 0:
            available &= ~bit
        accessible_need -= guests[guest].requires_access
        accessible_left -= tables[table].accessible
        for peer in prepared.neighbors[guest]:
            blocked[peer] |= bit

    for guest, table in prepared.locks.items():
        place(guest, table)
    if old_positions:
        for guest in sorted(
            old_positions, key=lambda index: (not guests[index].requires_access, -degrees[index], index)
        ):
            if monotonic() >= deadline:
                return None
            if guest not in unassigned:
                continue
            table = old_positions[guest]
            if not (prepared.eligible[guest] & available & ~blocked[guest] & (1 << table)):
                continue
            if tables[table].accessible and not guests[guest].requires_access and accessible_left <= accessible_need:
                continue
            place(guest, table)
    while unassigned:
        if monotonic() >= deadline or accessible_left < accessible_need:
            return None
        best_key = None
        best = mask = 0
        reserve_accessible = accessible_left == accessible_need
        for guest in unassigned:
            choices = prepared.eligible[guest] & available & ~blocked[guest]
            if reserve_accessible and not guests[guest].requires_access:
                choices &= ~prepared.accessible_tables
            if not choices:
                return None
            family = prepared.family_of[guest]
            key = (
                choices.bit_count(), -degrees[guest], -bool(family_counts[family]),
                -len(prepared.families[family]), guest_ties[guest],
            )
            if best_key is None or key < best_key:
                best, mask, best_key = guest, choices, key

        family = prepared.family_of[best]
        seated = family_counts[family]
        guest = guests[best]

        def rank(table: int) -> tuple[bool, float, float]:
            exact_cost = seat_penalty(guest, tables[table]) + 2 * bool(seated and table not in seated)
            shortfall = max(0, family_remaining[family] - remaining[table])
            scarce_access = (
                0.55 * accessible_need / accessible_left
                if accessible_left and tables[table].accessible and not guest.requires_access else 0
            )
            moves_guest = old_positions is not None and best in old_positions and table != old_positions[best]
            return moves_guest, exact_cost + fit_weight * shortfall + scarce_access - 0.1 * seated[table], table_ties[table]

        place(best, min(members(mask), key=rank))

    return prepared.assignments(positions)


def polish(
    prepared: Prepared,
    assignments: tuple[Assignment, ...],
    randomizer: Random,
    deadline: float,
) -> tuple[Assignment, ...]:
    """Try strictly improving legal moves/swaps before the construction deadline."""
    table_ids = {table.id: index for index, table in enumerate(prepared.tables)}
    by_guest = {assignment.guest_id: table_ids[assignment.table_id] for assignment in assignments}
    positions = [by_guest[guest.id] for guest in prepared.guests]
    occupants: list[set[int]] = [set() for _ in prepared.tables]
    family_counts = [Counter() for _ in prepared.families]
    for guest, table in enumerate(positions):
        occupants[table].add(guest)
        family_counts[prepared.family_of[guest]][table] += 1
    movable = [guest for guest in range(len(positions)) if guest not in prepared.locks]

    def eligible(guest: int, table: int, leaving: int | None = None) -> bool:
        return bool(prepared.eligible[guest] & (1 << table)) and all(
            peer == leaving or positions[peer] != table for peer in prepared.neighbors[guest]
        )

    def personal_delta(guest: int, before: int, after: int) -> int:
        person = prepared.guests[guest]
        return seat_penalty(person, prepared.tables[after]) - seat_penalty(person, prepared.tables[before])

    def family_delta(guest: int, before: int, after: int) -> int:
        count = family_counts[prepared.family_of[guest]]
        return 2 * (int(count[after] == 0) - int(count[before] == 1))

    def apply(guest: int, before: int, after: int) -> None:
        positions[guest] = after
        occupants[before].remove(guest)
        occupants[after].add(guest)
        count = family_counts[prepared.family_of[guest]]
        count[before] -= 1
        if not count[before]:
            del count[before]
        count[after] += 1

    for _ in range(5):
        changed = False
        randomizer.shuffle(movable)
        for guest in movable:
            if monotonic() >= deadline:
                return prepared.assignments(positions)
            before = positions[guest]
            family = prepared.family_of[guest]
            candidates = set(family_counts[family])
            candidates.update(
                table for table in members(prepared.eligible[guest])
                if personal_delta(guest, before, table) < 0
            )
            candidates.discard(before)
            best_delta, destination, swap_with = 0, before, None
            for after in sorted(candidates):
                delta = personal_delta(guest, before, after)
                if len(occupants[after]) < prepared.tables[after].capacity and eligible(guest, after):
                    move_delta = delta + family_delta(guest, before, after)
                    if move_delta < best_delta:
                        best_delta, destination, swap_with = move_delta, after, None
                for other in sorted(occupants[after] - prepared.locks.keys()):
                    if not eligible(guest, after, other) or not eligible(other, before, guest):
                        continue
                    swap_delta = delta + personal_delta(other, after, before)
                    if family != prepared.family_of[other]:
                        swap_delta += family_delta(guest, before, after) + family_delta(other, after, before)
                    if swap_delta < best_delta:
                        best_delta, destination, swap_with = swap_delta, after, other
            if best_delta < 0:
                apply(guest, before, destination)
                if swap_with is not None:
                    apply(swap_with, destination, before)
                changed = True
        if not changed:
            break
    return prepared.assignments(positions)
