"""JSON encoding for immutable DynamoDB records."""

from dataclasses import asdict
import json
from uuid import UUID

from backend.domain.replanning import Relocation, RelocationComparison, ReplanResult
from backend.domain.seating import Assignment, Guest, PreferenceScore, SeatingInput, SeatingResult, Table, Zone

from .local import Plan, RepositoryError, Run

INPUT_BYTES = 192 * 1024
RECORD_BYTES = 128 * 1024


def encode(value, limit: int, error: str = "internal_error") -> str:
    """Check bytes before attempting a write; DynamoDB keys add limited metadata."""
    payload = json.dumps(value, default=str, ensure_ascii=False, sort_keys=True,
                         separators=(",", ":"), allow_nan=False)
    if len(payload.encode("utf-8")) > limit:
        raise RepositoryError(error)
    return payload


def encode_input(seating: SeatingInput) -> str:
    return encode(asdict(seating), INPUT_BYTES, "draft_too_large")


def decode_input(payload: str) -> SeatingInput:
    data = json.loads(payload)
    return SeatingInput(
        tuple(Guest(**row) for row in data["guests"]),
        tuple(Table(**row) for row in data["tables"]),
        tuple(Zone(**row) for row in data["zones"]),
        tuple(map(tuple, data["separations"])),
        tuple(map(tuple, data["locks"])),
    )


def _decode_seating(data: dict) -> SeatingResult:
    assignments = data["assignments"]
    score = data["preference"]
    return SeatingResult(**{
        **data,
        "assignments": None if assignments is None else tuple(Assignment(**row) for row in assignments),
        "preference": None if score is None else PreferenceScore(**score),
    })


def _decode_result(data, mode: str):
    if data is None:
        return None
    if mode == "initial":
        return _decode_seating(data)
    comparison = data["comparison"]
    return ReplanResult(**{
        **data,
        "seating": _decode_seating(data["seating"]),
        "comparison": None if comparison is None else RelocationComparison(
            tuple(Relocation(**row) for row in comparison["moved"]),
            tuple(Assignment(**row) for row in comparison["added"]),
            tuple(Assignment(**row) for row in comparison["cancelled"]),
        ),
    })


def encode_run(run: Run) -> str:
    return encode(asdict(run), RECORD_BYTES)


def decode_run(payload: str) -> Run:
    data = json.loads(payload)
    return Run(**{**data, "id": UUID(data["id"]), "result": _decode_result(data["result"], data["mode"])})


def encode_plan(plan: Plan) -> str:
    return encode(asdict(plan), RECORD_BYTES)


def decode_plan(payload: str) -> Plan:
    data = json.loads(payload)
    mode = "initial" if data["base_plan_version"] is None else "replan"
    return Plan(**{**data, "run_id": UUID(data["run_id"]), "result": _decode_result(data["result"], mode)})
