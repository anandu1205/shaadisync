"""DynamoDB adapter for the frozen, single-region versioned seating repository.

The caller supplies a low-level DynamoDB client. Importing this module does not
create a client, resolve AWS credentials, or contact AWS.
"""

from dataclasses import replace
import hashlib
import json
from time import time
from typing import Callable
from uuid import UUID, uuid4

from botocore.exceptions import BotoCoreError, ClientError, ConnectionError, HTTPClientError

from backend.domain.seating import Assignment, SeatingInput, SeatingResult
from backend.domain.replanning import ReplanResult

from ._dynamo_codec import decode_input, decode_plan, decode_run, encode_input, encode_plan, encode_run
from .local import Draft, Plan, RepositoryError, Run, WeddingSummary

LEASE_SECONDS = 30
RECORD_TTL_SECONDS = 86400


def _s(value) -> dict:
    return {"S": str(value)}


def _n(value) -> dict:
    return {"N": str(value)}


def _key(pk: str, sk: str) -> dict:
    return {"PK": _s(pk), "SK": _s(sk)}


def _value(row, name, kind, default=None):
    return row.get(name, {}).get(kind, default)


def _num(row, name, default=0) -> int:
    return int(_value(row, name, "N", default))


def _hash(*parts) -> str:
    value = json.dumps(parts, separators=(",", ":"), ensure_ascii=False, default=str)
    return hashlib.sha256(value.encode()).hexdigest()


def _plan_key(version: int) -> str:
    return f"PLAN#{version:012d}"


def _input_key(revision: int) -> str:
    return f"INPUT#{revision:012d}"


class DynamoRepository:
    """Strong owner-scoped reads and atomic conditional writes on one table."""

    def __init__(self, client, table_name: str, *, clock: Callable[[], float] = time) -> None:
        if not table_name:
            raise ValueError("DynamoDB table name is required")
        self._client = client
        self._table = table_name
        self._clock = clock

    @staticmethod
    def _head_key(owner: str, wedding_id: UUID) -> dict:
        return _key(f"OWNER#{owner}", f"WEDDING#{wedding_id}")

    @staticmethod
    def _wedding_key(wedding_id: UUID, sort_key: str) -> dict:
        return _key(f"WEDDING#{wedding_id}", sort_key)

    def _item(self, key: dict) -> dict | None:
        try:
            return self._client.get_item(TableName=self._table, Key=key, ConsistentRead=True).get("Item")
        except (BotoCoreError, ClientError):
            raise RepositoryError("internal_error") from None

    def _head(self, owner: str, wedding_id: UUID) -> dict:
        item = self._item(self._head_key(owner, wedding_id))
        if item is None:
            raise RepositoryError("not_found")
        return item

    def _put(self, item: dict) -> dict:
        return {"Put": {"TableName": self._table, "Item": item, "ConditionExpression": "attribute_not_exists(PK)"}}

    def _update(self, key: dict, expression: str, condition: str, values: dict) -> dict:
        return {"Update": {"TableName": self._table, "Key": key, "UpdateExpression": expression,
                           "ConditionExpression": condition, "ExpressionAttributeValues": values}}

    def _transact(self, *operations: dict) -> bool:
        try:
            self._client.transact_write_items(TransactItems=list(operations))
        except (ConnectionError, HTTPClientError):
            # The server may have committed before the connection failed. A retry
            # must reuse the original request key and check its durable receipt.
            raise RepositoryError("storage_busy") from None
        except (BotoCoreError, ClientError) as exc:
            detail = getattr(exc, "response", {})
            code = detail.get("Error", {}).get("Code")
            reasons = {reason.get("Code") for reason in detail.get("CancellationReasons", [])}
            if code == "TransactionConflictException" or (
                code == "TransactionCanceledException"
                and reasons.intersection({"ConditionalCheckFailed", "TransactionConflict"})
                and reasons <= {None, "None", "ConditionalCheckFailed", "TransactionConflict"}
            ):
                return False
            raise RepositoryError("internal_error") from None
        return True

    def _receipt(self, key: dict, digest: str) -> dict | None:
        item = self._item(key)
        if item is not None:
            if _value(item, "requestHash", "S") != digest:
                raise RepositoryError("idempotency_conflict")
            if _num(item, "expiresAt") <= self._clock():
                raise RepositoryError("idempotency_conflict")
        return item

    def _receipt_item(self, key: dict, digest: str, **attributes) -> dict:
        return {**key, "requestHash": _s(digest), "expiresAt": _n(int(self._clock() + RECORD_TTL_SECONDS)),
                **attributes}

    def _input(self, wedding_id: UUID, revision: int) -> SeatingInput:
        item = self._item(self._wedding_key(wedding_id, _input_key(revision)))
        if item is None:
            raise RepositoryError("not_found")
        return decode_input(item["payloadText"]["S"])

    def create_wedding(self, owner: str, key: UUID, name: str) -> tuple[UUID, bool]:
        receipt_key = _key(f"OWNER#{owner}", f"CREATE#{key}")
        digest = _hash(name)
        receipt = self._receipt(receipt_key, digest)
        if receipt:
            return UUID(receipt["weddingId"]["S"]), False
        wedding_id = uuid4()
        head = {**self._head_key(owner, wedding_id), "revNum": _n(1), "planNum": _n(0), "title": _s(name)}
        item = {**self._wedding_key(wedding_id, _input_key(1)),
                "payloadText": _s(encode_input(SeatingInput((), (), ())))}
        if self._transact(self._put(head), self._put(item),
                          self._put(self._receipt_item(receipt_key, digest, weddingId=_s(wedding_id)))):
            return wedding_id, True
        receipt = self._receipt(receipt_key, digest)
        if receipt:
            return UUID(receipt["weddingId"]["S"]), False
        raise RepositoryError("storage_busy")

    def list_weddings(self, owner: str, *, after: UUID | None, limit: int) -> tuple[WeddingSummary, ...]:
        query = {"TableName": self._table, "ConsistentRead": True,
                 "KeyConditionExpression": "PK = :owner AND begins_with(SK, :prefix)",
                 "ExpressionAttributeValues": {":owner": _s(f"OWNER#{owner}"), ":prefix": _s("WEDDING#")}}
        if after is not None:
            self._head(owner, after)
            query["ExclusiveStartKey"] = self._head_key(owner, after)
        rows = []
        try:
            while len(rows) < limit:
                page = self._client.query(**query, Limit=limit - len(rows))
                rows.extend(page["Items"])
                if not (cursor := page.get("LastEvaluatedKey")):
                    break
                query["ExclusiveStartKey"] = cursor
        except (BotoCoreError, ClientError):
            raise RepositoryError("internal_error") from None
        return tuple(WeddingSummary(UUID(item["SK"]["S"].split("#", 1)[1]), item["title"]["S"],
                                    _num(item, "revNum"), _num(item, "planNum") or None) for item in rows)

    def get_draft(self, owner: str, wedding_id: UUID) -> Draft:
        head = self._head(owner, wedding_id)
        revision = _num(head, "revNum")
        return Draft(revision, self._input(wedding_id, revision), _num(head, "planNum") or None)

    def get_input(self, owner: str, wedding_id: UUID, revision: int) -> SeatingInput:
        self._head(owner, wedding_id)
        return self._input(wedding_id, revision)

    def replace_draft(self, owner: str, wedding_id: UUID, key: UUID, expected: int, seating: SeatingInput) -> Draft:
        head = self._head(owner, wedding_id)
        payload = encode_input(seating)
        receipt_key = self._wedding_key(wedding_id, f"REQ#DRAFT#{key}")
        digest = _hash(expected, payload)
        receipt = self._receipt(receipt_key, digest)
        if receipt:
            return Draft(_num(receipt, "revNum"), seating, _num(receipt, "planNum") or None)
        if _num(head, "revNum") != expected:
            raise RepositoryError("stale_revision")
        next_rev, plan = expected + 1, _num(head, "planNum")
        item = {**self._wedding_key(wedding_id, _input_key(next_rev)), "payloadText": _s(payload)}
        update = self._update(self._head_key(owner, wedding_id), "SET revNum = :next",
                              "revNum = :old AND planNum = :plan",
                              {":next": _n(next_rev), ":old": _n(expected), ":plan": _n(plan)})
        receipt_item = self._receipt_item(receipt_key, digest, revNum=_n(next_rev), planNum=_n(plan))
        if self._transact(update, self._put(item), self._put(receipt_item)):
            return Draft(next_rev, seating, plan or None)
        current = self._head(owner, wedding_id)
        receipt = self._receipt(receipt_key, digest)
        if receipt:
            return Draft(_num(receipt, "revNum"), seating, _num(receipt, "planNum") or None)
        if _num(current, "revNum") != expected:
            raise RepositoryError("stale_revision")
        raise RepositoryError("storage_busy")

    def _run_item(self, wedding_id: UUID, run: Run) -> dict:
        return {
            **self._wedding_key(wedding_id, f"RUN#{run.id}"),
            "payloadText": _s(encode_run(run)), "runState": _s(run.state),
            "expiresAt": _n(int(run.expires_at)), "revNum": _n(run.input_revision),
            "planNum": _n(run.base_plan_version or 0),
        }

    def _find_run(self, wedding_id: UUID, run_id: UUID) -> Run | None:
        item = self._item(self._wedding_key(wedding_id, f"RUN#{run_id}"))
        return decode_run(item["payloadText"]["S"]) if item else None

    def _visible(self, run: Run) -> Run:
        now = self._clock()
        if (run.expires_at is not None and run.expires_at <= now) or (
            run.state == "running" and run.lease_deadline <= now
        ):
            return replace(run, state="expired", result=None)
        return run

    def _replay_run(self, existing: Run, revision: int, mode: str, base_plan_version: int | None):
        if (existing.input_revision, existing.mode, existing.base_plan_version) != (revision, mode, base_plan_version):
            raise RepositoryError("idempotency_conflict")
        return self._visible(existing), None

    def claim_run(
        self, owner: str, wedding_id: UUID, run_id: UUID, input_revision: int,
        mode: str = "initial", base_plan_version: int | None = None,
    ) -> tuple[Run, SeatingInput | None]:
        head = self._head(owner, wedding_id)
        existing = self._find_run(wedding_id, run_id)
        if existing:
            return self._replay_run(existing, input_revision, mode, base_plan_version)
        base = base_plan_version or 0
        if _num(head, "revNum") != input_revision or _num(head, "planNum") != base or (
            (mode == "initial") != (base == 0)
        ):
            raise RepositoryError("stale_revision")
        now = self._clock()
        if float(_value(head, "leaseUntil", "N", 0)) > now:
            raise RepositoryError("run_in_progress")
        seating = self._input(wedding_id, input_revision)
        run = Run(run_id, input_revision, now + LEASE_SECONDS, mode=mode, base_plan_version=base_plan_version,
                  expires_at=now + RECORD_TTL_SECONDS)
        update = self._update(
            self._head_key(owner, wedding_id), "SET leaseId = :lease, leaseUntil = :until",
            "revNum = :revision AND planNum = :plan AND (attribute_not_exists(leaseUntil) OR leaseUntil <= :now)",
            {":lease": _s(run_id), ":until": _n(run.lease_deadline), ":revision": _n(input_revision),
             ":plan": _n(base), ":now": _n(now)},
        )
        if self._transact(update, self._put(self._run_item(wedding_id, run))):
            return run, seating
        head = self._head(owner, wedding_id)
        existing = self._find_run(wedding_id, run_id)
        if existing:
            return self._replay_run(existing, input_revision, mode, base_plan_version)
        if _num(head, "revNum") != input_revision or _num(head, "planNum") != base:
            raise RepositoryError("stale_revision")
        if float(_value(head, "leaseUntil", "N", 0)) > self._clock():
            raise RepositoryError("run_in_progress")
        raise RepositoryError("storage_busy")


    def _get_run(self, wedding_id: UUID, run_id: UUID) -> Run:
        run = self._find_run(wedding_id, run_id)
        if not run:
            raise RepositoryError("not_found")
        return self._visible(run)

    def get_run(self, owner: str, wedding_id: UUID, run_id: UUID) -> Run:
        self._head(owner, wedding_id)
        return self._get_run(wedding_id, run_id)

    def finish_run(
        self, owner: str, wedding_id: UUID, run_id: UUID, result: SeatingResult | ReplanResult | None,
    ) -> Run:
        for _ in range(3):
            head = self._head(owner, wedding_id)
            run = self._get_run(wedding_id, run_id)
            if run.state != "running" or _value(head, "leaseId", "S") != str(run_id):
                return run
            revision, plan = _num(head, "revNum"), _num(head, "planNum")
            stale = revision != run.input_revision or plan != (run.base_plan_version or 0)
            final = replace(run, state="stale" if stale else "internal-error" if result is None else "complete",
                            result=None if stale else result)
            release = self._update(
                self._head_key(owner, wedding_id), "REMOVE leaseId, leaseUntil",
                "leaseId = :lease AND leaseUntil > :now AND revNum = :revision AND planNum = :plan",
                {":lease": _s(run_id), ":now": _n(self._clock()), ":revision": _n(revision), ":plan": _n(plan)},
            )
            store = {"Put": {"TableName": self._table, "Item": self._run_item(wedding_id, final),
                             "ConditionExpression": "runState = :running",
                             "ExpressionAttributeValues": {":running": _s("running")}}}
            if self._transact(release, store):
                return final
        raise RepositoryError("storage_busy")

    def _plan(self, wedding_id: UUID, version: int) -> Plan:
        row = self._item(self._wedding_key(wedding_id, _plan_key(version)))
        if row is None:
            raise RepositoryError("not_found")
        return decode_plan(row["payloadText"]["S"])

    def get_plan(self, owner: str, wedding_id: UUID, version: int) -> Plan:
        self._head(owner, wedding_id)
        return self._plan(wedding_id, version)

    def list_plans(self, owner: str, wedding_id: UUID, *, after: int = 0, limit: int = 25) -> tuple[Plan, ...]:
        self._head(owner, wedding_id)
        # Query pages can end at DynamoDB's byte limit before the requested count.
        parameters = {
            "TableName": self._table, "ConsistentRead": True,
            "KeyConditionExpression": "PK = :id AND SK BETWEEN :start AND :end",
            "ExpressionAttributeValues": {
                ":id": _s(f"WEDDING#{wedding_id}"), ":start": _s(_plan_key(after + 1)),
                ":end": _s(_plan_key(999_999_999_999)),
            },
        }
        plans = []
        while len(plans) < limit:
            try:
                page = self._client.query(**parameters, Limit=limit - len(plans))
            except (BotoCoreError, ClientError):
                raise RepositoryError("internal_error") from None
            plans.extend(decode_plan(row["payloadText"]["S"]) for row in page["Items"])
            next_key = page.get("LastEvaluatedKey")
            if not next_key:
                break
            parameters["ExclusiveStartKey"] = next_key
        return tuple(plans)

    def accept_plan(
        self, owner: str, wedding_id: UUID, key: UUID, run_id: UUID, expected_input_revision: int,
        expected_accepted_plan_version: int | None,
        validate: Callable[[SeatingInput, Run, tuple[Assignment, ...] | None], None],
    ) -> tuple[Plan, bool]:
        head = self._head(owner, wedding_id)
        expected_base = expected_accepted_plan_version or 0
        receipt_key = self._wedding_key(wedding_id, f"REQ#ACCEPT#{key}")
        digest = _hash(run_id, expected_input_revision, expected_base)
        receipt = self._receipt(receipt_key, digest)
        if receipt:
            return self._plan(wedding_id, _num(receipt, "planNum")), False
        if _num(head, "revNum") != expected_input_revision or _num(head, "planNum") != expected_base:
            raise RepositoryError("stale_revision")
        run = self._get_run(wedding_id, run_id)
        if run.input_revision != expected_input_revision or (run.base_plan_version or 0) != expected_base:
            raise RepositoryError("stale_revision")
        if run.state == "expired":
            raise RepositoryError("run_expired")
        if run.state == "stale":
            raise RepositoryError("stale_revision")
        seating_result = run.result.seating if isinstance(run.result, ReplanResult) else run.result
        if run.state != "complete" or run.result is None or seating_result.assignments is None:
            raise RepositoryError("invalid_candidate")
        previous = None
        if expected_base:
            prior_result = self._plan(wedding_id, expected_base).result
            prior_seating = prior_result.seating if isinstance(prior_result, ReplanResult) else prior_result
            previous = prior_seating.assignments
            if previous is None:
                raise RepositoryError("internal_error")
        validate(self._input(wedding_id, expected_input_revision), run, previous)
        version = expected_base + 1
        plan = Plan(version, expected_input_revision, run_id, expected_accepted_plan_version, run.result)
        now = self._clock()
        update = self._update(
            self._head_key(owner, wedding_id), "SET planNum = :next", "revNum = :revision AND planNum = :base",
            {":revision": _n(expected_input_revision), ":base": _n(expected_base), ":next": _n(version)},
        )
        check_run = {"ConditionCheck": {
            "TableName": self._table, "Key": self._wedding_key(wedding_id, f"RUN#{run_id}"),
            "ConditionExpression": "runState = :complete AND revNum = :revision AND planNum = :base AND expiresAt > :now",
            "ExpressionAttributeValues": {":complete": _s("complete"), ":revision": _n(expected_input_revision),
                                          ":base": _n(expected_base), ":now": _n(now)},
        }}
        snapshot = {**self._wedding_key(wedding_id, _plan_key(version)), "payloadText": _s(encode_plan(plan))}
        receipt_item = self._receipt_item(receipt_key, digest, planNum=_n(version))
        if self._transact(update, check_run, self._put(snapshot), self._put(receipt_item)):
            return plan, True
        current = self._head(owner, wedding_id)
        receipt = self._receipt(receipt_key, digest)
        if receipt:
            return self._plan(wedding_id, _num(receipt, "planNum")), False
        if _num(current, "revNum") != expected_input_revision or _num(current, "planNum") != expected_base:
            raise RepositoryError("stale_revision")
        if self._get_run(wedding_id, run_id).state == "expired":
            raise RepositoryError("run_expired")
        raise RepositoryError("storage_busy")
