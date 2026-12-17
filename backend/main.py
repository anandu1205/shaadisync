"""Local FastAPI slice for creating drafts and generating initial seating."""

import math
import os
import re
from collections.abc import Callable
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, Header, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from backend.api.contracts import (
    DRAFT_LIMIT, RUN_LIMIT, AssignmentView, DraftInput, DraftView, GuestInput,
    LockInput, PreferenceView, ProofView, ResultView, RunInput, RunView,
    TableInput, TimingsView, WeddingCreate, WeddingView, ZoneInput,
)
from backend.domain.seating import SeatingInput, SeatingInvariantError, SeatingResult
from backend.persistence.local import Draft, MemoryRepository, RepositoryError, Run

MAX_REQUEST_BYTES = 256 * 1024
SAFE_ID = re.compile(r"^[a-zA-Z0-9_-]{1,80}$")
ETAG = re.compile(r'^"([1-9][0-9]{0,17})"$')
ERRORS = {
    "not_found": (404, "Resource not found."),
    "unauthenticated": (401, "Authentication is required."),
    "idempotency_conflict": (409, "This request key already represents different input."),
    "stale_revision": (409, "The draft revision has changed."),
    "run_in_progress": (409, "Another run is active for this wedding."),
    "run_expired": (409, "The run lease has expired."),
    "precondition_required": (428, "If-Match is required."),
    "invalid_precondition": (400, "If-Match must contain the quoted draft revision."),
    "payload_too_large": (413, "The request exceeds the allowed size."),
    "draft_too_large": (413, "The normalized draft exceeds 192 KiB."),
    "invalid_input": (422, "Request validation failed."),
    "internal_error": (500, "The seating service could not complete this request."),
}


class ApiError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _error(code: str, request_id: str, field_errors: list[dict] | None = None) -> JSONResponse:
    status, message = ERRORS[code]
    body = {"code": code, "message": message, "requestId": request_id}
    if field_errors:
        body["fieldErrors"] = field_errors
    headers = {"Cache-Control": "no-store", "X-Request-ID": request_id}
    if status == 401:
        headers["WWW-Authenticate"] = "Bearer"
    return JSONResponse(body, status_code=status, headers=headers)


class RequestBoundary:
    """Bound request body reads before Starlette materializes JSON."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request_id = str(uuid4())
        scope.setdefault("state", {})["request_id"] = request_id
        if scope["method"] in {"POST", "PUT"}:
            body = bytearray()
            while True:
                message = await receive()
                if message["type"] == "http.disconnect":
                    return
                chunk = message.get("body", b"")
                if len(body) + len(chunk) > MAX_REQUEST_BYTES:
                    await _error("payload_too_large", request_id)(scope, receive, send)
                    return
                body.extend(chunk)
                if not message.get("more_body", False):
                    break
            delivered = False

            async def replay():
                nonlocal delivered
                if delivered:
                    return await receive()
                delivered = True
                return {"type": "http.request", "body": bytes(body), "more_body": False}
        else:
            replay = receive

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                keys = {key.lower() for key, _ in message["headers"]}
                headers = list(message["headers"])
                if b"cache-control" not in keys:
                    headers.append((b"cache-control", b"no-store"))
                if b"x-request-id" not in keys:
                    headers.append((b"x-request-id", request_id.encode("ascii")))
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, replay, send_with_headers)


def _cloud_environment() -> bool:
    return (
        os.getenv("SHAADISYNC_ENV", "").casefold() in {"cloud", "production"}
        or bool(os.getenv("AWS_LAMBDA_FUNCTION_NAME") or os.getenv("LAMBDA_TASK_ROOT"))
        or os.getenv("AWS_EXECUTION_ENV", "").startswith("AWS_Lambda")
    )


def _production_optimizer(problem: SeatingInput) -> SeatingResult:
    from backend.optimization.initial import solve_initial

    return solve_initial(problem)


def _check_result(problem: SeatingInput, result: SeatingResult) -> None:
    from backend.optimization.verification import score_assignment, verify_assignment

    if result.diagnostic is not None and not re.fullmatch(r"[a-z][a-z0-9_]{0,79}", result.diagnostic):
        raise SeatingInvariantError("Result diagnostic is not a stable code.")
    if result.solver_status == "MODEL_INVALID":
        raise SeatingInvariantError("Invalid solver model.")
    has_plan = result.assignments is not None
    if has_plan != (result.status in {"FEASIBLE", "OPTIMAL"}):
        raise SeatingInvariantError("Result status and plan presence disagree.")
    if result.proven_optimal != (result.status == "OPTIMAL"):
        raise SeatingInvariantError("Result status and optimality proof disagree.")
    if result.best_bound is not None and not math.isfinite(result.best_bound):
        raise SeatingInvariantError("Solver bound is not finite.")
    if not has_plan:
        if result.preference is not None or result.source is not None:
            raise SeatingInvariantError("Result has candidate metadata without a plan.")
        if result.status == "INFEASIBLE" and not (
            result.solver_status == "INFEASIBLE"
            or (result.solver_status == "NOT_RUN" and result.diagnostic)
        ):
            raise SeatingInvariantError("Infeasibility proof is missing.")
        if result.status == "UNKNOWN" and result.solver_status not in {"UNKNOWN", "NOT_RUN"}:
            raise SeatingInvariantError("A candidate or proof was discarded.")
        return
    if result.source is None or result.solver_status == "INFEASIBLE":
        raise SeatingInvariantError("A returned candidate lacks valid provenance.")
    assignments = result.assignments
    assert assignments is not None
    if verify_assignment(problem, assignments):
        raise SeatingInvariantError("Returned plan failed independent verification.")
    score = score_assignment(problem, assignments)
    if result.preference != score:
        raise SeatingInvariantError("Returned plan score differs from independent score.")
    if result.proven_optimal and score.total != 0 and result.solver_status != "OPTIMAL":
        raise SeatingInvariantError("A positive optimum requires a solver optimality proof.")
    if result.best_bound is not None and result.best_bound > score.total + 1e-6:
        raise SeatingInvariantError("Solver bound exceeds the independently scored incumbent.")
    if result.proven_optimal and not (
        result.best_bound is not None and math.isclose(result.best_bound, score.total, rel_tol=0, abs_tol=1e-6)
    ):
        raise SeatingInvariantError("Optimality proof does not match the incumbent score.")


def _view_draft(draft: Draft) -> DraftView:
    data = draft.seating
    return DraftView(
        input_revision=draft.revision,
        guests=[
            GuestInput(guest_id=UUID(g.id), name=g.name, status="active" if g.active else "canceled",
                       group_id=UUID(g.group_id) if g.group_id is not None else None,
                       prefers_heat=g.prefers_heat, requires_access=g.requires_access,
                       preferred_zone_id=UUID(g.preferred_zone_id) if g.preferred_zone_id is not None else None)
            for g in data.guests
        ],
        tables=[
            TableInput(table_id=UUID(t.id), label=t.label, capacity=t.capacity, zone_id=UUID(t.zone_id),
                       enabled=t.enabled, heated=t.heated, accessible=t.accessible, grid_x=t.grid_x, grid_y=t.grid_y)
            for t in data.tables
        ],
        zones=[ZoneInput(zone_id=UUID(z.id), label=z.label) for z in data.zones],
        separations=[(UUID(left), UUID(right)) for left, right in data.separations],
        locks=[LockInput(guest_id=UUID(guest), table_id=UUID(table)) for guest, table in data.locks],
    )


def _view_result(result: SeatingResult) -> ResultView:
    score = result.preference
    return ResultView(
        status=result.status,
        solver_status=result.solver_status,
        assignments=None if result.assignments is None else tuple(
            AssignmentView(guest_id=UUID(item.guest_id), table_id=UUID(item.table_id)) for item in result.assignments
        ),
        preference=None if score is None else PreferenceView(
            missed_heat=score.missed_heat, family_fragments=score.family_fragments,
            missed_zones=score.missed_zones, total=score.total,
        ),
        source=result.source,
        best_bound=result.best_bound,
        proof=ProofView(optimality_proven=result.proven_optimal),
        diagnostic=result.diagnostic,
        timings=TimingsView(
            first_candidate_seconds=result.first_candidate_seconds,
            total_seconds=result.total_seconds, solver_seconds=result.solver_seconds,
        ),
    )


def _view_run(run: Run) -> RunView:
    return RunView(
        run_id=run.id, input_revision=run.input_revision, state=run.state,
        result=_view_result(run.result) if run.result is not None else None,
    )


def create_app(
    *,
    local_auth: bool = False,
    cloud_mode: bool | None = None,
    owner_resolver: Callable[[Request], str | None] | None = None,
    optimizer: Callable[[SeatingInput], SeatingResult] | None = None,
    repository: MemoryRepository | None = None,
) -> FastAPI:
    """Build a local app. Cloud signals always override local authentication."""
    cloud = bool(cloud_mode) or _cloud_environment()
    local = local_auth and not cloud
    solve = optimizer if optimizer is not None else _production_optimizer
    store = repository if repository is not None else MemoryRepository()
    app = FastAPI(
        title="ShaadiSync", version="0.1.0",
        docs_url="/docs" if local else None, redoc_url=None,
        openapi_url="/openapi.json" if local else None,
    )
    app.add_middleware(RequestBoundary)

    def resolve_owner(request: Request) -> str:
        if not local:
            raise ApiError("unauthenticated")
        if owner_resolver is not None:
            subject = owner_resolver(request)
        else:
            host = request.client.host if request.client else ""
            subject = "local-planner" if host in {"127.0.0.1", "::1", "testclient"} else None
        if subject is None or not SAFE_ID.fullmatch(subject):
            raise ApiError("unauthenticated")
        return subject

    Owner = Annotated[str, Depends(resolve_owner)]
    IdempotencyKey = Annotated[UUID, Header(alias="Idempotency-Key")]

    @app.exception_handler(ApiError)
    @app.exception_handler(RepositoryError)
    async def expected_error(request: Request, exc: ApiError | RepositoryError):
        return _error(exc.code, request.state.request_id)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        field_errors = []
        for issue in exc.errors()[:20]:
            loc = issue["loc"]
            if issue["type"] == "extra_forbidden":
                loc = loc[:-1]
            field_errors.append({"path": list(loc), "code": issue["type"]})
        return _error("invalid_input", request.state.request_id, field_errors)

    @app.exception_handler(HTTPException)
    async def framework_error(request: Request, exc: HTTPException):
        if exc.status_code == 404:
            return _error("not_found", request.state.request_id)
        return JSONResponse(
            {"code": "http_error", "message": "The request could not be served.", "requestId": request.state.request_id},
            status_code=exc.status_code,
        )

    @app.post("/v1/weddings", status_code=201, response_model=WeddingView)
    def create_wedding(body: WeddingCreate, response: Response, owner: Owner, key: IdempotencyKey):
        wedding_id, created = store.create_wedding(owner, key, body.name)
        response.status_code = 201 if created else 200
        return WeddingView(wedding_id=wedding_id)

    @app.get("/v1/weddings/{wedding_id}/draft", response_model=DraftView)
    def get_draft(wedding_id: UUID, response: Response, owner: Owner):
        draft = store.get_draft(owner, wedding_id)
        response.headers["ETag"] = f'"{draft.revision}"'
        return _view_draft(draft)

    @app.put("/v1/weddings/{wedding_id}/draft", response_model=DraftView)
    def replace_draft(
        wedding_id: UUID, body: DraftInput, response: Response, owner: Owner,
        key: IdempotencyKey, if_match: Annotated[str | None, Header(alias="If-Match")] = None,
    ):
        if if_match is None:
            raise ApiError("precondition_required")
        match = ETAG.fullmatch(if_match)
        if match is None:
            raise ApiError("invalid_precondition")
        if len(body.model_dump_json(by_alias=True).encode("utf-8")) > DRAFT_LIMIT:
            raise ApiError("draft_too_large")
        draft = store.replace_draft(owner, wedding_id, key, int(match[1]), body.to_domain())
        response.headers["ETag"] = f'"{draft.revision}"'
        return _view_draft(draft)

    @app.put("/v1/weddings/{wedding_id}/runs/{run_id}", status_code=201, response_model=RunView)
    def start_run(wedding_id: UUID, run_id: UUID, body: RunInput, response: Response, owner: Owner):
        run, seating = store.claim_run(owner, wedding_id, run_id, body.input_revision)
        if seating is None:
            if run.state == "running":
                response.status_code = 202
                response.headers["Location"] = f"/v1/weddings/{wedding_id}/runs/{run_id}"
            elif run.state == "complete":
                response.status_code = 200
            else:
                _check_run_state(run)
            return _view_run(run)
        try:
            result = solve(seating)
            _check_result(seating, result)
            completed = Run(run.id, run.input_revision, run.lease_deadline, "complete", result)
            if len(_view_run(completed).model_dump_json(by_alias=True).encode("utf-8")) > RUN_LIMIT:
                raise SeatingInvariantError("Run record size exceeded.")
        except Exception:
            store.finish_run(owner, wedding_id, run_id, None)
            raise ApiError("internal_error") from None
        finalized = store.finish_run(owner, wedding_id, run_id, result)
        _check_run_state(finalized)
        return _view_run(finalized)

    @app.get("/v1/weddings/{wedding_id}/runs/{run_id}", response_model=RunView)
    def get_run(wedding_id: UUID, run_id: UUID, owner: Owner):
        return _view_run(store.get_run(owner, wedding_id, run_id))

    return app


def _check_run_state(run: Run) -> None:
    if run.state == "stale":
        raise ApiError("stale_revision")
    if run.state == "expired":
        raise ApiError("run_expired")
    if run.state == "internal-error":
        raise ApiError("internal_error")


app = create_app(local_auth=os.getenv("SHAADISYNC_LOCAL_AUTH") == "1")
