"""Repeat the fixed 400-guest M4A workloads without supplying any solver hints."""

import argparse
from dataclasses import asdict
import hashlib
import json
import os
from pathlib import Path
import platform

import ortools

from backend.domain.seating import Guest, SeatingInput, SolveLimits, Table, Zone
from backend.optimization.initial import solve_initial
from backend.optimization.verification import score_assignment, verify_assignment


BENCHMARKS = Path(__file__).resolve().parent
INITIAL_FIXTURES = (
    "f3-400-1712-known_feasible.json",
    "f3-400-1812-known_feasible.json",
    "f3-400-1912-known_feasible.json",
    "f6a-tight-2012.json",
)


def fixture_problem(artifact: dict) -> SeatingInput:
    """Adapt only the recorded constraint input, then add reproducible zone terms."""
    inputs = artifact["input"]
    seed = artifact["seed"]
    guest_count = artifact["guest_count"]
    group_by_guest = {
        guest: f"group-{family}"
        for family, members in enumerate(inputs["families"])
        for guest in members
    }
    accessible_tables = set(inputs["accessible_tables"])
    heated_tables = set(inputs["heated_tables"])
    elderly = set(inputs["elderly"])
    access_required = set(inputs["access_required"])
    zones = tuple(Zone(f"zone-{i}", f"Zone {i}") for i in range(4))
    guests = tuple(
        Guest(
            str(index),
            f"Guest {index}",
            group_id=group_by_guest.get(index),
            prefers_heat=index in elderly,
            requires_access=index in access_required,
            preferred_zone_id=zones[(index // 3 + seed) % len(zones)].id if index % 3 == 0 else None,
        )
        for index in range(guest_count)
    )
    tables = tuple(
        Table(
            str(index),
            f"Table {index}",
            capacity,
            zones[index % len(zones)].id,
            heated=index in heated_tables,
            accessible=index in accessible_tables,
        )
        for index, capacity in enumerate(inputs["capacities"])
    )
    return SeatingInput(
        guests,
        tables,
        zones,
        tuple((str(left), str(right)) for left, right in inputs["separate"]),
        tuple((str(guest), str(table)) for guest, table in inputs["locked"].items()),
    )


def source_fingerprint() -> str:
    root = BENCHMARKS.parent
    paths = [
        Path(__file__),
        root / "backend" / "domain" / "seating.py",
        *sorted((root / "backend" / "optimization").glob("*.py")),
    ]
    digester = hashlib.sha256()
    for path in paths:
        digester.update(path.relative_to(root).as_posix().encode())
        digester.update(b"\0")
        digester.update(path.read_bytes().replace(b"\r\n", b"\n"))
        digester.update(b"\0")
    return digester.hexdigest()


def run(repeats: int) -> dict:
    rows = []
    limits = SolveLimits()
    for fixture in INITIAL_FIXTURES:
        contents = (BENCHMARKS / "fixtures" / "initial" / fixture).read_bytes()
        artifact = json.loads(contents)
        problem = fixture_problem(artifact)
        for repeat in range(1, repeats + 1):
            result = solve_initial(problem, limits=limits)
            violations = None
            independent_score = None
            if result.assignments is not None:
                violations = verify_assignment(problem, result.assignments)
                if violations:
                    raise RuntimeError("Benchmark received an invalid arrangement")
                calculated = score_assignment(problem, result.assignments)
                if calculated != result.preference:
                    raise RuntimeError("Benchmark independently recomputed a different preference score")
                independent_score = {**asdict(calculated), "total": calculated.total}
            rows.append(
                {
                    "fixture": fixture,
                    "fixture_sha256": hashlib.sha256(contents.replace(b"\r\n", b"\n")).hexdigest(),
                    "seed": artifact["seed"],
                    "repeat": repeat,
                    "guests": len(problem.guests),
                    "tables": len(problem.tables),
                    "zone_preferences": sum(guest.preferred_zone_id is not None for guest in problem.guests),
                    "status": result.status,
                    "solver_status": result.solver_status,
                    "source": result.source,
                    "proven_optimal": result.proven_optimal,
                    "first_validated_candidate_seconds": result.first_candidate_seconds,
                    "total_computation_seconds": result.total_seconds,
                    "solver_seconds": result.solver_seconds,
                    "preference": independent_score,
                    "best_bound": result.best_bound,
                    "violations": violations,
                    "initial_target_met": result.assignments is not None and result.total_seconds < 10,
                }
            )
    return {
        "execution": "local in-process optimizer; excludes HTTP, AWS, and persistence latency",
        "environment": {
            "os": platform.system(),
            "os_release": platform.release(),
            "machine": platform.machine(),
            "logical_cpus": os.cpu_count(),
            "python": platform.python_version(),
            "ortools": ortools.__version__,
        },
        "implementation_sha256": source_fingerprint(),
        "solver_workers": 1,
        "objective": "missed heat + 2 × extra affinity tables + missed requested zones",
        "fixture_transformation": "Tables use zones index modulo four. Every third guest requests zone (index // 3 + seed) modulo four.",
        "limits_seconds": asdict(limits),
        "initial_target_seconds": 10,
        "trials": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("--repeats must be positive")
    args.output.write_text(json.dumps(run(args.repeats), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
