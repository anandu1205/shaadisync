"""Compare bounded minimum-disruption replanning against unseeded preference-only solving."""

import argparse
from dataclasses import asdict
import hashlib
import json
import os
from pathlib import Path
import platform

import ortools

from backend.domain.replanning import ReplanLimits
from backend.domain.seating import Assignment, Guest, SeatingInput, SolveLimits, Table, Zone
from backend.optimization.initial import solve_initial
from backend.optimization.replan import solve_replan
from backend.optimization.verification import compare_assignments, score_assignment, verify_assignment


BENCHMARKS = Path(__file__).resolve().parent


def fixture_problem(case: dict, *, zone_preferences: bool = True) -> tuple[SeatingInput, tuple[Assignment, ...]]:
    """Adapt synthetic F4 changes and their actual accepted solver baseline."""
    families = {guest: f"group-{i}" for i, family in enumerate(case["families"]) for guest in family}
    accessible, heated = set(case["accessible"]), set(case["heated"])
    required, elderly = set(case["required"]), set(case["elderly"])
    zones = tuple(Zone(f"zone-{i}", f"Zone {i}") for i in range(4))
    closed_table = case["changes"].get("closed_table")
    guests = tuple(
        Guest(
            str(index), f"Guest {index}", group_id=families.get(index), prefers_heat=index in elderly,
            requires_access=index in required,
            preferred_zone_id=zones[(index // 3 + case["seed"]) % len(zones)].id
            if zone_preferences and index % 3 == 0 else None,
        )
        for index in case["guests"]
    )
    tables = tuple(
        Table(
            str(index), f"Table {index}", max(1, capacity), zones[index % len(zones)].id,
            enabled=capacity > 0 and index != closed_table, heated=index in heated, accessible=index in accessible,
        )
        for index, capacity in enumerate(case["capacities"])
    )
    problem = SeatingInput(
        guests, tables, zones, tuple((str(a), str(b)) for a, b in case["separation"]),
        tuple((str(guest), str(table)) for guest, table in case["locked"].items()),
    )
    previous = tuple(Assignment(str(guest), str(table)) for guest, table in case["previous"].items())
    return problem, previous


def source_fingerprint() -> str:
    root = BENCHMARKS.parent
    paths = [
        Path(__file__),
        *sorted((root / "backend" / "domain").glob("*.py")),
        *sorted((root / "backend" / "optimization").glob("*.py")),
    ]
    digest = hashlib.sha256()
    for path in paths:
        digest.update(path.relative_to(root).as_posix().encode())
        digest.update(b"\0")
        digest.update(path.read_bytes().replace(b"\r\n", b"\n"))
        digest.update(b"\0")
    return digest.hexdigest()


def measure(name, result, problem, previous):
    comparison = None
    preference = None
    violations = None
    if result.assignments is not None:
        violations = verify_assignment(problem, result.assignments)
        if violations:
            raise RuntimeError(f"{name}: invalid arrangement")
        independent = score_assignment(problem, result.assignments)
        if independent != result.preference:
            raise RuntimeError(f"{name}: preference mismatch")
        preference = {**asdict(independent), "total": independent.total}
        comparison = compare_assignments(previous, result.assignments)
    return {
        "status": result.status, "preference_solver_status": result.solver_status,
        "preference_best_bound": result.best_bound, "optimal": result.proven_optimal,
        "source": result.source, "preference": preference,
        "relocated_survivors": comparison.relocation_count if comparison else None,
        "added": len(comparison.added) if comparison else None,
        "cancelled": len(comparison.cancelled) if comparison else None,
        "time_to_first_validated_candidate_seconds": result.first_candidate_seconds,
        "total_computation_seconds": result.total_seconds,
        "solver_seconds": result.solver_seconds,
        "violations": violations,
    }, comparison


def run() -> dict:
    limits = ReplanLimits()
    comparator_limits = SolveLimits(
        total_seconds=limits.total_seconds, validation_reserve_seconds=limits.validation_reserve_seconds,
        construction_seconds=0, max_restarts=0,
    )
    rows = []
    for path in sorted((BENCHMARKS / "fixtures" / "replan").glob("f4-*.json")):
        contents = path.read_bytes()
        artifact = json.loads(contents)
        case = artifact["case"]
        problem, previous = fixture_problem(case)
        warm = solve_replan(problem, previous, limits=limits)
        cold = solve_initial(problem, limits=comparator_limits)
        result_replan, comparison = measure("replan", warm.seating, problem, previous)
        if comparison != warm.comparison:
            raise RuntimeError("Replan differs from independently computed relocation")
        if warm.relocation_proven and (
            comparison is None or comparison.relocation_count != warm.relocation_lower_bound
        ):
            raise RuntimeError("Relocation proof does not match the independent comparison")
        result_replan.update(
            relocation_solver_status=warm.relocation_solver_status,
            relocation_lower_bound=warm.relocation_lower_bound,
            relocation_proven=warm.relocation_proven,
        )
        result_full, _ = measure("full", cold, problem, previous)
        rows.append(
            {
                "fixture": path.name,
                "fixture_sha256": hashlib.sha256(contents.replace(b"\r\n", b"\n")).hexdigest(),
                "initial_guest_count": artifact["initial_guest_count"], "active_guests": len(problem.guests),
                "seed": case["seed"], "scenario": case["name"], "replan": result_replan, "full": result_full,
            }
        )
    return {
        "execution": "local in-process; excludes HTTP, cloud, and storage latency",
        "environment": {
            "os": platform.system(), "os_release": platform.release(), "machine": platform.machine(),
            "logical_cpus": os.cpu_count(), "python": platform.python_version(), "ortools": ortools.__version__,
        },
        "source_sha256": source_fingerprint(), "solver_workers": 1,
        "objective": "missed heat + 2 × extra affinity tables + missed requested zones",
        "replan_first_stage": "number of surviving guests moved versus the accepted solver plan",
        "comparator": "CP-SAT preference objective only, with no constructive seed or prior-assignment hint",
        "fixture_transformation": "Tables use zones index modulo four. Every third guest requests zone (index // 3 + seed) modulo four.",
        "replan_limits": asdict(limits), "comparator_limits": asdict(comparator_limits),
        "trials": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.write_text(json.dumps(run(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
