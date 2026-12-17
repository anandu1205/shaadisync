from uuid import uuid4

from fastapi.testclient import TestClient
from starlette.requests import Request

from backend.main import _production_optimizer, _production_replanner, create_app
from backend.domain.seating import SeatingInput


def create(client, title="Synthetic wedding", owner="alice"):
    response = client.post("/v1/weddings", json={"name": title},
                           headers={"Idempotency-Key": str(uuid4()), "X-Test-Owner": owner})
    assert response.status_code == 201
    return response.json()["weddingId"]


def test_wedding_pages_are_owner_scoped():
    api = create_app(local_auth=True, owner_resolver=lambda request: request.headers.get("X-Test-Owner"))
    with TestClient(api) as client:
        first = create(client, "Synthetic garden")
        second = create(client, "Synthetic terrace")
        foreign = create(client, "Synthetic ballroom", owner="bob")
        headers = {"X-Test-Owner": "alice"}
        page = client.get("/v1/weddings", params={"limit": 1}, headers=headers).json()
        cursor = page["nextCursor"]
        assert cursor == page["weddings"][0]["weddingId"]
        next_page = client.get("/v1/weddings", params={"cursor": cursor}, headers=headers).json()
        assert {cursor, next_page["weddings"][0]["weddingId"]} == {first, second}
        assert next_page["nextCursor"] is None
        assert client.get("/v1/weddings", params={"cursor": foreign}, headers=headers).status_code == 400
        assert client.get("/v1/weddings", params={"cursor": "bad"}, headers=headers).status_code == 400


def test_csv_preview_reports_rows_and_never_mutates_draft():
    with TestClient(create_app(local_auth=True)) as client:
        root = "/v1/weddings/" + create(client)
        before = client.get(root + "/draft")

        def preview(payload):
            return client.post(root + "/imports/csv/preview", content=payload,
                               headers={"Content-Type": "text/csv; charset=utf-8"})

        response = preview(
            "guest_id,name,requires_access,preferred_zone_id\n"
            ",Synthetic guest,true,\n"
            ",Invalid flag,maybe,\n"
            ",Unknown zone,false,00000000-0000-4000-8000-000000000001\n"
            "00000000-0000-4000-8000-000000000002,Unknown guest,false,\n"
        )
        assert response.status_code == 200
        rows = response.json()
        assert len(rows["guests"]) == 1 and rows["guests"][0]["requiresAccess"]
        assert [(issue["row"], issue["column"]) for issue in rows["issues"]] == [
            (3, "requires_access"), (4, "preferred_zone_id"), (5, "guest_id"),
        ]
        assert preview(b"name\n\xff").status_code == 422
        assert preview(b"name\n" + b"Sample\n" * 501).status_code == 413
        assert preview(b"x" * (128 * 1024 + 1)).status_code == 413
        after = client.get(root + "/draft")
        assert before.json() == after.json()
        assert before.headers["etag"] == after.headers["etag"]


def test_csv_quoted_utf8_duplicate_id_and_exact_row_limit():
    with TestClient(create_app(local_auth=True)) as client:
        root = "/v1/weddings/" + create(client)
        existing = str(uuid4())
        saved = client.put(root + "/draft", headers={"Idempotency-Key": str(uuid4()), "If-Match": '"1"'},
                           json={"guests": [{"guestId": existing, "name": "Synthetic"}], "zones": [], "tables": []})
        assert saved.status_code == 200
        csv_url = root + "/imports/csv/preview"
        data = (
            f'\ufeffguest_id,name,status\r\n{existing},"Synthetic É, ""quoted""\nGuest",active\r\n'
            f'{existing},Duplicate,canceled\r\n'
        ).encode("utf-8")
        response = client.post(csv_url, content=data, headers={"Content-Type": "text/csv"})
        assert response.status_code == 200
        preview = response.json()
        assert preview["guests"][0]["guestId"] == existing
        assert preview["guests"][0]["name"] == 'Synthetic É, "quoted"\nGuest'
        assert [(issue["row"], issue["column"]) for issue in preview["issues"]] == [(4, "guest_id")]

        # Padding the quoted name exercises the raw byte limit and still normalizes to a short name.
        header = b"name\n"
        regular = b"Synthetic\n" * 499
        name = b'"Synthetic'
        ending = b'"\n'
        padding = 128 * 1024 - len(header + regular + name + ending)
        maximum = header + regular + name + b" " * padding + ending
        response = client.post(csv_url, content=maximum, headers={"Content-Type": "text/csv"})
        assert response.status_code == 200
        assert len(response.json()["guests"]) == 500
        assert response.json()["issues"] == []
        assert client.post(csv_url, content=maximum + b" ", headers={"Content-Type": "text/csv"}).status_code == 413
        assert client.get(root + "/draft").json() == saved.json()


def test_draft_guest_limits_at_400_active_and_500_records():
    with TestClient(create_app(local_auth=True)) as client:
        root = "/v1/weddings/" + create(client)
        guests = [{"guestId": str(uuid4()), "name": f"Synthetic {index}",
                   "status": "active" if index < 400 else "canceled"} for index in range(500)]

        def replace_draft(records, etag):
            return client.put(root + "/draft", json={"guests": records, "zones": [], "tables": []},
                              headers={"Idempotency-Key": str(uuid4()), "If-Match": etag})

        accepted = replace_draft(guests, '"1"')
        assert accepted.status_code == 200
        etag = accepted.headers["etag"]
        over_active = [*guests[:400], {**guests[400], "status": "active"}, *guests[401:]]
        over_total = [*guests, {"guestId": str(uuid4()), "name": "Extra synthetic", "status": "canceled"}]
        assert replace_draft(over_active, etag).status_code == 422
        assert replace_draft(over_total, etag).status_code == 422
        assert client.get(root + "/draft").headers["etag"] == etag


def test_cloud_owner_comes_only_from_access_token_claims_in_gateway_scope():
    api = create_app(local_auth=True, cloud_mode=True, gateway_client_id="synthetic-client",
                     owner_resolver=lambda _: "bypass")
    claims = {"sub": "synthetic-owner", "token_use": "access", "client_id": "synthetic-client"}

    async def gateway(scope, receive, send):
        if scope["type"] == "http":
            scope["aws.event"] = {
                "version": "2.0",
                "requestContext": {"apiId": "synthetic-api", "authorizer": {"jwt": {"claims": claims}}},
            }
        await api(scope, receive, send)

    with TestClient(api) as direct:
        assert direct.get("/v1/weddings", headers={
            "Authorization": "Bearer fake", "X-Test-Owner": "synthetic-owner",
        }).status_code == 401
    with TestClient(gateway) as client:
        wedding = create(client)
        assert client.get("/v1/weddings").json()["weddings"][0]["weddingId"] == wedding
        claims["sub"] = "another-synthetic-owner"
        assert client.get("/v1/weddings").json()["weddings"] == []
        assert client.get(f"/v1/weddings/{wedding}/draft").status_code == 404
        claims["token_use"] = "id"
        assert client.get("/v1/weddings").status_code == 401
        claims.update(token_use="access", client_id="untrusted-client")
        assert client.get("/v1/weddings").status_code == 401


def test_lambda_solve_caps_preserve_persistence_time_and_local_limits(monkeypatch):
    from backend.optimization import initial, replan

    class Context:
        def __init__(self, milliseconds):
            self.milliseconds = milliseconds

        def get_remaining_time_in_millis(self):
            return self.milliseconds

    def budget(_problem, *_previous, limits):
        assert limits.validation_reserve_seconds == 0.35
        return limits.total_seconds

    monkeypatch.setattr(initial, "solve_initial", budget)
    monkeypatch.setattr(replan, "solve_replan", budget)
    problem = SeatingInput((), (), ())
    for remaining, expected in [(None, (9.5, 4.6)), (19000, (9.5, 4.6)), (7250, (2.25, 2.25)), (3000, (0, 0))]:
        scope = {"type": "http"} if remaining is None else {"type": "http", "aws.context": Context(remaining)}
        request = Request(scope)
        assert (_production_optimizer(problem, request), _production_replanner(problem, (), request)) == expected
