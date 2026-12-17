"""DynamoDB protocol tests. Stubber intercepts every request before transport."""

from uuid import UUID

import boto3
from botocore import UNSIGNED
from botocore.config import Config
from botocore.exceptions import ReadTimeoutError
from botocore.stub import ANY, Stubber
import pytest

from backend.domain.replanning import ReplanResult, RelocationComparison
from backend.domain.seating import Assignment, Guest, PreferenceScore, SeatingInput, SeatingResult, Table, Zone
from backend.persistence._dynamo_codec import decode_plan, decode_run, encode_input, encode_plan, encode_run
from backend.persistence.dynamodb import DynamoRepository
from backend.persistence.local import Plan, RepositoryError, Run

OWNER = "synthetic-owner"
WEDDING = UUID(int=2)
RUN = UUID(int=3)
RECEIPT = UUID(int=4)
TABLE_NAME = "shaadisync-synthetic"
NOW = 10_000
HEAD = {"revNum": {"N": "2"}, "planNum": {"N": "0"}}
INPUT = SeatingInput((Guest("guest", "Synthetic Guest"),), (Table("table", "Synthetic Table", 1, "zone"),),
                     (Zone("zone", "Synthetic Zone"),))
RESULT = SeatingResult("OPTIMAL", assignments=(Assignment("guest", "table"),),
                       preference=PreferenceScore(), source="heuristic", best_bound=0.0, proven_optimal=True)
READY = Run(RUN, 2, NOW + 30, state="complete", result=RESULT, expires_at=NOW + 86400)
ACCEPTED = Plan(1, 2, RUN, None, RESULT)


@pytest.fixture
def stubbed():
    client = boto3.client("dynamodb", region_name="ap-southeast-2",
                          config=Config(signature_version=UNSIGNED),
                          endpoint_url="http://127.0.0.1:1")
    with Stubber(client) as stub:
        yield DynamoRepository(client, TABLE_NAME, clock=lambda: NOW), stub
        stub.assert_no_pending_responses()


def _get(stub, key, result=None):
    response = {"Item": result} if result is not None else {}
    stub.add_response("get_item", response, {"TableName": TABLE_NAME, "Key": key, "ConsistentRead": True})


def _owner_head():
    return {"PK": {"S": f"OWNER#{OWNER}"}, "SK": {"S": f"WEDDING#{WEDDING}"}}


def _wedding(sk):
    return {"PK": {"S": f"WEDDING#{WEDDING}"}, "SK": {"S": sk}}


def test_dynamo_ambiguous_write_prompts_same_key_retry(stubbed, monkeypatch):
    repository, stub = stubbed
    _get(stub, {"PK": {"S": f"OWNER#{OWNER}"}, "SK": {"S": f"CREATE#{RECEIPT}"}})

    def timed_out(**_):
        raise ReadTimeoutError(endpoint_url="http://127.0.0.1:1")

    monkeypatch.setattr(repository._client, "transact_write_items", timed_out)
    with pytest.raises(RepositoryError, match="storage_busy"):
        repository.create_wedding(OWNER, RECEIPT, "Synthetic wedding")


def test_dynamo_lists_weddings_in_owner_partition(stubbed):
    repository, stub = stubbed
    owner_key = _owner_head()
    item = {**owner_key, "title": {"S": "Synthetic wedding"},
            "revNum": {"N": "3"}, "planNum": {"N": "2"}}
    stub.add_response("query", {"Items": [item]}, {
        "TableName": TABLE_NAME, "ConsistentRead": True,
        "KeyConditionExpression": "PK = :owner AND begins_with(SK, :prefix)",
        "ExpressionAttributeValues": {":owner": owner_key["PK"], ":prefix": {"S": "WEDDING#"}},
        "Limit": 2,
    })
    rows = repository.list_weddings(OWNER, after=None, limit=2)
    assert [(row.id, row.name, row.input_revision, row.accepted_plan_version) for row in rows] == [
        (WEDDING, "Synthetic wedding", 3, 2),
    ]


def test_snapshot_and_replan_record_round_trip():
    replan = ReplanResult(RESULT, "OPTIMAL", 0, True, RelocationComparison())
    run = Run(RUN, 3, NOW + 30, state="complete", result=replan, mode="replan",
              base_plan_version=1, expires_at=NOW + 86400)
    plan = Plan(2, 3, RUN, 1, replan)
    assert decode_run(encode_run(run)) == run
    assert decode_plan(encode_plan(plan)) == plan


def test_dynamo_accept_uses_four_atomic_actions_and_pinned_input(stubbed):
    repository, stub = stubbed
    receipt_key = _wedding(f"REQ#ACCEPT#{RECEIPT}")
    run_key = _wedding(f"RUN#{RUN}")
    plan_key = _wedding("PLAN#000000000001")
    _get(stub, _owner_head(), HEAD)
    _get(stub, receipt_key)
    _get(stub, run_key, {"payloadText": {"S": encode_run(READY)}})
    _get(stub, _wedding("INPUT#000000000002"), {"payloadText": {"S": encode_input(INPUT)}})
    expected = [
        {"Update": {"TableName": TABLE_NAME, "Key": _owner_head(), "UpdateExpression": "SET planNum = :next",
                    "ConditionExpression": "revNum = :revision AND planNum = :base",
                    "ExpressionAttributeValues": {":revision": {"N": "2"}, ":base": {"N": "0"}, ":next": {"N": "1"}}}},
        {"ConditionCheck": {"TableName": TABLE_NAME, "Key": run_key,
                            "ConditionExpression": "runState = :complete AND revNum = :revision AND planNum = :base AND expiresAt > :now",
                            "ExpressionAttributeValues": {":complete": {"S": "complete"}, ":revision": {"N": "2"},
                                                          ":base": {"N": "0"}, ":now": {"N": str(NOW)}}}},
        {"Put": {"TableName": TABLE_NAME, "Item": {**plan_key, "payloadText": {"S": encode_plan(ACCEPTED)}},
                 "ConditionExpression": "attribute_not_exists(PK)"}},
        {"Put": {"TableName": TABLE_NAME, "Item": {**receipt_key, "requestHash": ANY, "expiresAt": {"N": "96400"},
                                                   "planNum": {"N": "1"}},
                 "ConditionExpression": "attribute_not_exists(PK)"}},
    ]
    stub.add_response("transact_write_items", {}, {"TransactItems": expected})
    captured = []
    plan, created = repository.accept_plan(OWNER, WEDDING, RECEIPT, RUN, 2, None,
                                           lambda *args: captured.append(args))
    assert (plan, created) == (ACCEPTED, True)
    assert captured == [(INPUT, READY, None)]


def test_dynamo_foreign_owner_cannot_fetch_run(stubbed):
    repository, stub = stubbed
    _get(stub, {"PK": {"S": "OWNER#different-owner"}, "SK": {"S": f"WEDDING#{WEDDING}"}})
    with pytest.raises(RepositoryError, match="not_found"):
        repository.get_run("different-owner", WEDDING, RUN)


def test_dynamo_never_treats_throttling_as_version_conflict(stubbed):
    repository, stub = stubbed
    stub.add_client_error("transact_write_items", "ThrottlingException", "synthetic", expected_params={
        "TransactItems": [{"Put": {"TableName": TABLE_NAME, "Item": {"PK": {"S": "synthetic"}}}}]
    })
    with pytest.raises(RepositoryError, match="internal_error"):
        repository._transact({"Put": {"TableName": TABLE_NAME, "Item": {"PK": {"S": "synthetic"}}}})



def test_dynamo_run_claim_pins_revision_base_and_lease(stubbed):
    repository, stub = stubbed
    run_key = _wedding(f"RUN#{RUN}")
    _get(stub, _owner_head(), HEAD)
    _get(stub, run_key)
    _get(stub, _wedding("INPUT#000000000002"), {"payloadText": {"S": encode_input(INPUT)}})
    expected = Run(RUN, 2, NOW + 30, expires_at=NOW + 86400)
    stub.add_response("transact_write_items", {}, {"TransactItems": [
        {"Update": {"TableName": TABLE_NAME, "Key": _owner_head(),
                    "UpdateExpression": "SET leaseId = :lease, leaseUntil = :until",
                    "ConditionExpression": "revNum = :revision AND planNum = :plan AND (attribute_not_exists(leaseUntil) OR leaseUntil <= :now)",
                    "ExpressionAttributeValues": {":lease": {"S": str(RUN)}, ":until": {"N": "10030"},
                                                  ":revision": {"N": "2"}, ":plan": {"N": "0"}, ":now": {"N": "10000"}}}},
        {"Put": {"TableName": TABLE_NAME,
                 "Item": {**run_key, "payloadText": {"S": encode_run(expected)}, "runState": {"S": "running"},
                          "expiresAt": {"N": "96400"}, "revNum": {"N": "2"}, "planNum": {"N": "0"}},
                 "ConditionExpression": "attribute_not_exists(PK)"}},
    ]})
    assert repository.claim_run(OWNER, WEDDING, RUN, 2) == (expected, INPUT)


@pytest.mark.parametrize("observed_revision, error", [(2, "storage_busy"), (3, "stale_revision")])
def test_dynamo_draft_conflict_distinguishes_busy_from_stale(stubbed, observed_revision, error):
    repository, stub = stubbed
    receipt = _wedding(f"REQ#DRAFT#{RECEIPT}")
    _get(stub, _owner_head(), HEAD)
    _get(stub, receipt)
    stub.add_client_error("transact_write_items", "TransactionConflictException", "synthetic",
                          expected_params={"TransactItems": ANY})
    _get(stub, _owner_head(), {**HEAD, "revNum": {"N": str(observed_revision)}})
    _get(stub, receipt)
    with pytest.raises(RepositoryError, match=error):
        repository.replace_draft(OWNER, WEDDING, RECEIPT, 2, INPUT)


def test_dynamo_accept_inflight_conflict_is_retryable(stubbed):
    repository, stub = stubbed
    receipt = _wedding(f"REQ#ACCEPT#{RECEIPT}")
    run = _wedding(f"RUN#{RUN}")
    ready_item = {"payloadText": {"S": encode_run(READY)}}
    _get(stub, _owner_head(), HEAD)
    _get(stub, receipt)
    _get(stub, run, ready_item)
    _get(stub, _wedding("INPUT#000000000002"), {"payloadText": {"S": encode_input(INPUT)}})
    stub.add_client_error("transact_write_items", "TransactionConflictException", "synthetic",
                          expected_params={"TransactItems": ANY})
    _get(stub, _owner_head(), HEAD)
    _get(stub, receipt)
    _get(stub, run, ready_item)
    with pytest.raises(RepositoryError, match="storage_busy"):
        repository.accept_plan(OWNER, WEDDING, RECEIPT, RUN, 2, None, lambda *_: None)


def test_fastapi_injected_dynamo_adapter_reads_pinned_draft(stubbed):
    from fastapi.testclient import TestClient
    from backend.main import create_app

    repository, stub = stubbed
    _get(stub, _owner_head(), HEAD)
    _get(stub, _wedding("INPUT#000000000002"), {"payloadText": {"S": encode_input(SeatingInput((), (), ()))}})
    with TestClient(create_app(local_auth=True, owner_resolver=lambda _: OWNER, repository=repository)) as client:
        response = client.get(f"/v1/weddings/{WEDDING}/draft")
    assert response.status_code == 200
    assert response.json()["inputRevision"] == 2
    assert response.headers["etag"] == '"2"'
