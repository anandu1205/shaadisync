"""FastAPI routes for seating drafts, optimization runs, and accepted plans."""

import math
import os
import re
import json
from collections.abc import Callable
from dataclasses import replace
from hashlib import sha256
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, Header, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException

from backend.api.contracts import (
    DRAFT_LIMIT, RUN_LIMIT, AcceptInput, AssignmentView, ComparisonView, DraftInput,
    CsvPreview, DraftView, GuestInput, LockInput, MoveView, PlanDetailView, PlanListView,
    PlanSummaryView, PreferenceView, ProofView, ReplanPlanDetailView, ReplanProofView,
    ReplanResultView, ResultView, RunInput, RunView, TableInput, TimingsView, WeddingCreate,
    WeddingListView, WeddingSummaryView, WeddingView, ZoneInput,
)
from backend.api.csv_preview import CSV_BYTES, CsvError, preview_csv
from backend.domain.replanning import ReplanLimits, ReplanResult
from backend.domain.seating import Assignment, SeatingInput, SeatingInvariantError, SeatingResult, SolveLimits, SolverStatus
from backend.persistence.local import Draft, MemoryRepository, Plan, Repository, RepositoryError, Run, plan_assignments

MAX_REQUEST_BYTES = 256 * 1024
FINALIZATION_RESERVE_SECONDS = 5.0
SAFE_ID = re.compile(r"^[a-zA-Z0-9_-]{1,80}$")
ETAG = re.compile(r'^"([1-9][0-9]{0,17})"$')
ERRORS = {
    "not_found": (404, "Resource not found."),
    "unauthenticated": (401, "Authentication is required."),
    "idempotency_conflict": (409, "This request key already represents different input."),
    "stale_revision": (409, "The draft revision has changed."),
    "run_in_progress": (409, "Another run is active for this wedding."),
    "storage_busy": (503, "Storage is temporarily busy. Retry with the same request key."),
    "run_expired": (409, "The run lease has expired."),
    "precondition_required": (428, "If-Match is required."),
    "invalid_precondition": (400, "If-Match must contain the quoted draft revision."),
    "payload_too_large": (413, "The request exceeds the allowed size."),
    "draft_too_large": (413, "The normalized draft exceeds 192 KiB."),
    "invalid_input": (422, "Request validation failed."),
    "invalid_candidate": (422, "Only a complete valid seating candidate can be accepted."),
    "invalid_cursor": (400, "The cursor is not valid for this request."),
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


def _available_compute_seconds(request: Request, ceiling: float) -> float:
    context = request.scope.get("aws.context")
    if context is None:
        return ceiling
    remaining = context.get_remaining_time_in_millis() / 1000
    return min(ceiling, max(0.0, remaining - FINALIZATION_RESERVE_SECONDS))


def _production_optimizer(problem: SeatingInput, request: Request) -> SeatingResult:
    from backend.optimization.initial import solve_initial

    limits = SolveLimits()
    return solve_initial(problem, limits=replace(limits, total_seconds=_available_compute_seconds(request, limits.total_seconds)))


def _production_replanner(
    problem: SeatingInput, previous: tuple[Assignment, ...], request: Request,
) -> ReplanResult:
    from backend.optimization.replan import solve_replan

    limits = ReplanLimits()
    return solve_replan(problem, previous, limits=replace(limits, total_seconds=_available_compute_seconds(request, limits.total_seconds)))


def _check_result(
    problem: SeatingInput, result: SeatingResult, *, infeasibility_status: SolverStatus | None = None,
) -> None:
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
        proof_status = infeasibility_status or result.solver_status
        if result.preference is not None or result.source is not None:
            raise SeatingInvariantError("Result has candidate metadata without a plan.")
        if result.status == "INFEASIBLE" and not (
            proof_status == "INFEASIBLE"
            or (proof_status == "NOT_RUN" and result.diagnostic)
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


def _check_candidate(
    problem: SeatingInput,
    result: SeatingResult | ReplanResult,
    previous: tuple[Assignment, ...] | None,
) -> None:
    if isinstance(result, SeatingResult):
        if previous is not None:
            raise SeatingInvariantError("Replan response omitted relocation metadata.")
        _check_result(problem, result)
        return
    if previous is None or result.relocation_solver_status == "MODEL_INVALID":
        raise SeatingInvariantError("Invalid relocation model or missing accepted plan.")
    _check_result(problem, result.seating, infeasibility_status=result.relocation_solver_status)
    bound = result.relocation_lower_bound
    if bound is not None and (type(bound) is not int or bound < 0):
        raise SeatingInvariantError("Invalid relocation lower bound.")
    assignments = result.seating.assignments
    if assignments is None:
        if result.comparison is not None or result.relocation_proven or result.relocation_solver_status in {"FEASIBLE", "OPTIMAL"}:
            raise SeatingInvariantError("Relocation candidate or proof without assignments.")
        return

    from backend.optimization.verification import compare_assignments

    comparison = compare_assignments(previous, assignments)
    if comparison != result.comparison:
        raise SeatingInvariantError("Relocation details differ from independent verification.")
    if result.relocation_solver_status == "INFEASIBLE" or (bound is not None and bound > comparison.relocation_count):
        raise SeatingInvariantError("Relocation proof contradicts a validated plan.")
    if result.relocation_proven:
        if bound != comparison.relocation_count:
            raise SeatingInvariantError("Relocation proof does not match the independently counted moves.")
        if result.relocation_solver_status == "NOT_RUN" and bound != 0:
            from backend.optimization.replan import relocation_lower_bound

            if relocation_lower_bound(problem, previous) != bound:
                raise SeatingInvariantError("Unsupported positive relocation proof.")
    elif (
        result.relocation_solver_status == "OPTIMAL"
        or result.seating.proven_optimal
        or result.seating.solver_status != "NOT_RUN"
    ):
        raise SeatingInvariantError("Preference optimization requires a proven relocation minimum.")


def _view_draft(draft: Draft) -> DraftView:
    data = draft.seating
    return DraftView(
        input_revision=draft.revision,
        accepted_plan_version=draft.accepted_plan_version,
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


def _view_seating(result: SeatingResult) -> ResultView:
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


def _view_result(result: SeatingResult | ReplanResult) -> ResultView | ReplanResultView:
    if isinstance(result, SeatingResult):
        return _view_seating(result)
    body = _view_seating(result.seating).model_dump(exclude={"proof"})
    comparison = result.comparison
    return ReplanResultView(
        **body,
        proof=ReplanProofView(
            optimality_proven=result.seating.proven_optimal, relocation_proven=result.relocation_proven,
        ),
        comparison=None if comparison is None else ComparisonView(
            relocation_count=comparison.relocation_count,
            moved=tuple(
                MoveView(guest_id=UUID(item.guest_id), from_table_id=UUID(item.from_table_id), to_table_id=UUID(item.to_table_id))
                for item in comparison.moved
            ),
            added=tuple(
                AssignmentView(guest_id=UUID(item.guest_id), table_id=UUID(item.table_id)) for item in comparison.added
            ),
            cancelled=tuple(
                AssignmentView(guest_id=UUID(item.guest_id), table_id=UUID(item.table_id)) for item in comparison.cancelled
            ),
        ),
        relocation_solver_status=result.relocation_solver_status,
        relocation_lower_bound=result.relocation_lower_bound,
    )


def _view_run(run: Run) -> RunView:
    return RunView(
        run_id=run.id, mode=run.mode, input_revision=run.input_revision,
        base_plan_version=run.base_plan_version, state=run.state,
        result=_view_result(run.result) if run.result is not None else None,
    )


def _view_plan(plan: Plan) -> PlanSummaryView:
    return PlanSummaryView(
        plan_version=plan.version, input_revision=plan.input_revision,
        base_plan_version=plan.base_plan_version, run_id=plan.run_id,
    )


def _cursor_tag(owner: str, wedding_id: UUID) -> str:
    return sha256(f"{owner}:{wedding_id}".encode("utf-8")).hexdigest()[:16]


def _verify_acceptance(
    problem: SeatingInput, run: Run, previous: tuple[Assignment, ...] | None,
) -> None:
    if run.result is None:
        raise ApiError("invalid_candidate")
    seating = run.result if isinstance(run.result, SeatingResult) else run.result.seating
    if seating.assignments is None:
        raise ApiError("invalid_candidate")
    _check_candidate(problem, run.result, previous)
    plan = Plan((run.base_plan_version or 0) + 1, run.input_revision, run.id, run.base_plan_version, run.result)
    record = json.dumps({
        **_view_plan(plan).model_dump(mode="json", by_alias=True),
        **_view_result(plan.result).model_dump(mode="json", by_alias=True),
    }, ensure_ascii=False, separators=(",", ":"))
    if len(record.encode("utf-8")) > RUN_LIMIT:
        raise SeatingInvariantError("Accepted plan record size exceeded.")


def create_app(
    *,
    local_auth: bool = False,
    cloud_mode: bool | None = None,
    gateway_client_id: str | None = None,
    owner_resolver: Callable[[Request], str | None] | None = None,
    optimizer: Callable[[SeatingInput], SeatingResult] | None = None,
    repository: Repository | None = None,
    replanner: Callable[[SeatingInput, tuple[Assignment, ...]], ReplanResult] | None = None,
) -> FastAPI:
    """Build a local app. Cloud signals always override local authentication."""
    cloud = bool(cloud_mode) or _cloud_environment()
    local = local_auth and not cloud
    store = repository if repository is not None else MemoryRepository()
    app = FastAPI(
        title="ShaadiSync", version="0.1.0",
        docs_url="/docs" if local else None, redoc_url=None,
        openapi_url="/openapi.json" if local else None,
    )
    app.add_middleware(RequestBoundary)

    def resolve_owner(request: Request) -> str:
        if cloud and gateway_client_id:
            event = request.scope.get("aws.event") or {}
            context = event.get("requestContext") or {}
            authorizer = context.get("authorizer") or {}
            claims = (authorizer.get("jwt") or {}).get("claims") or {}
            subject = claims.get("sub")
            if (event.get("version") == "2.0" and context.get("apiId")
                    and claims.get("token_use") == "access"
                    and claims.get("client_id") == gateway_client_id
                    and isinstance(subject, str) and SAFE_ID.fullmatch(subject)):
                return subject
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

    @app.get("/v1/weddings", response_model=WeddingListView)
    def list_weddings(owner: Owner, limit: Annotated[int, Query(ge=1, le=100)] = 25,
                      cursor: Annotated[str | None, Query(max_length=40)] = None):
        try:
            rows = store.list_weddings(owner, after=UUID(cursor) if cursor is not None else None, limit=limit + 1)
        except ValueError:
            raise ApiError("invalid_cursor") from None
        except RepositoryError as exc:
            if exc.code == "not_found":
                raise ApiError("invalid_cursor") from None
            raise
        return WeddingListView(weddings=tuple(WeddingSummaryView(
            wedding_id=row.id, name=row.name, input_revision=row.input_revision,
            accepted_plan_version=row.accepted_plan_version) for row in rows[:limit]),
            next_cursor=rows[limit - 1].id if len(rows) > limit else None)

    @app.post("/v1/weddings/{wedding_id}/imports/csv/preview", response_model=CsvPreview)
    async def import_preview(wedding_id: UUID, request: Request, owner: Owner):
        if request.headers.get("content-type", "").split(";", 1)[0].lower() != "text/csv":
            raise ApiError("invalid_input")
        raw = await request.body()
        if len(raw) > CSV_BYTES:
            raise ApiError("payload_too_large")
        draft = await run_in_threadpool(store.get_draft, owner, wedding_id)
        try:
            return preview_csv(raw, draft.seating)
        except CsvError as exc:
            if str(exc) == "CSV exceeds 500 rows.":
                raise ApiError("payload_too_large") from None
            return _error("invalid_input", request.state.request_id,
                          [{"path": ["csv"], "code": "invalid_csv", "message": str(exc)}])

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
    def start_run(wedding_id: UUID, run_id: UUID, body: RunInput, request: Request, response: Response, owner: Owner):
        run, seating = store.claim_run(
            owner, wedding_id, run_id, body.input_revision, body.mode, body.base_plan_version,
        )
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
            previous = None
            if run.base_plan_version is not None:
                previous = plan_assignments(store.get_plan(owner, wedding_id, run.base_plan_version))
            if previous is None:
                result = optimizer(seating) if optimizer else _production_optimizer(seating, request)
            else:
                result = replanner(seating, previous) if replanner else _production_replanner(seating, previous, request)
            _check_candidate(seating, result, previous)
            completed = Run(
                run.id, run.input_revision, run.lease_deadline, "complete", result,
                run.mode, run.base_plan_version, run.expires_at,
            )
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

    @app.post("/v1/weddings/{wedding_id}/plans", status_code=201, response_model=PlanSummaryView)
    def accept_plan(
        wedding_id: UUID, body: AcceptInput, response: Response, owner: Owner, key: IdempotencyKey,
    ):
        try:
            plan, created = store.accept_plan(
                owner, wedding_id, key, body.run_id, body.expected_input_revision,
                body.expected_accepted_plan_version, _verify_acceptance,
            )
        except SeatingInvariantError:
            raise ApiError("internal_error") from None
        response.status_code = 201 if created else 200
        return _view_plan(plan)

    @app.get("/v1/weddings/{wedding_id}/plans", response_model=PlanListView)
    def list_plans(
        wedding_id: UUID, owner: Owner,
        limit: Annotated[int, Query(ge=1, le=100)] = 25,
        cursor: Annotated[str | None, Query(max_length=40)] = None,
    ):
        tag = _cursor_tag(owner, wedding_id)
        after = 0
        if cursor is not None:
            match = re.fullmatch(r"([1-9][0-9]{0,17})\.([a-f0-9]{16})", cursor)
            if match is None or match[2] != tag:
                raise ApiError("invalid_cursor")
            after = int(match[1])
        result = store.list_plans(owner, wedding_id, after=after, limit=limit + 1)
        items = tuple(_view_plan(plan) for plan in result[:limit])
        upcoming = f"{items[-1].plan_version}.{tag}" if len(result) > limit else None
        return PlanListView(plans=items, next_cursor=upcoming)

    @app.get(
        "/v1/weddings/{wedding_id}/plans/{version}",
        response_model=ReplanPlanDetailView | PlanDetailView,
    )
    def get_plan(wedding_id: UUID, version: int, owner: Owner):
        plan = store.get_plan(owner, wedding_id, version)
        snapshot = store.get_input(owner, wedding_id, plan.input_revision)
        view_type = ReplanPlanDetailView if isinstance(plan.result, ReplanResult) else PlanDetailView
        return view_type(
            **_view_plan(plan).model_dump(), **_view_result(plan.result).model_dump(),
            input_snapshot=_view_draft(Draft(plan.input_revision, snapshot, plan.base_plan_version)),
        )

    return app


def _check_run_state(run: Run) -> None:
    if run.state == "stale":
        raise ApiError("stale_revision")
    if run.state == "expired":
        raise ApiError("run_expired")
    if run.state == "internal-error":
        raise ApiError("internal_error")


app = create_app(local_auth=os.getenv("SHAADISYNC_LOCAL_AUTH") == "1")
