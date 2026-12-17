"""Exercise the production FastAPI application with entirely synthetic owners and plans."""

import json
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest import TestCase
from uuid import NAMESPACE_URL, uuid5

from fastapi.testclient import TestClient

from backend.domain.seating import Assignment, Guest, PreferenceScore, SeatingInput, SeatingResult, Table, Zone
from backend.main import create_app
from backend.optimization.initial import solve_initial
from backend.optimization.verification import score_assignment, verify_assignment
from backend.persistence.local import MemoryRepository


def synthetic_id(label: str) -> str:
    return str(uuid5(NAMESPACE_URL, f"shaadisync-m4a/{label}"))


OWNER = {"x-test-owner": "planner-one"}
OTHER_OWNER = {"x-test-owner": "planner-two"}
ZONE_A, ZONE_B = synthetic_id("zone-a"), synthetic_id("zone-b")
GUEST_A, GUEST_B = synthetic_id("guest-a"), synthetic_id("guest-b")
TABLE_A, TABLE_B = synthetic_id("table-a"), synthetic_id("table-b")


def local_client(**kwargs) -> TestClient:
    return TestClient(
        create_app(local_auth=True, owner_resolver=lambda request: request.headers.get("x-test-owner"), **kwargs)
    )


def draft_input() -> dict:
    return {
        "guests": [
            {
                "guestId": GUEST_A, "name": "Guest A", "status": "active",
                "requiresAccess": True, "prefersHeat": True, "preferredZoneId": ZONE_B,
            },
            {"guestId": GUEST_B, "name": "Guest B", "status": "active", "preferredZoneId": ZONE_B},
        ],
        "tables": [
            {"tableId": TABLE_A, "label": "Table A", "capacity": 1, "zoneId": ZONE_A, "accessible": True},
            {"tableId": TABLE_B, "label": "Table B", "capacity": 1, "zoneId": ZONE_B, "heated": True},
        ],
        "zones": [{"zoneId": ZONE_A, "label": "Entrance"}, {"zoneId": ZONE_B, "label": "Window"}],
        "separations": [[GUEST_A, GUEST_B]],
        "locks": [{"guestId": GUEST_A, "tableId": TABLE_A}],
    }


class InitialSeatingApiTest(TestCase):
    def create_draft(self, client: TestClient) -> str:
        created = client.post(
            "/v1/weddings", json={"name": "Synthetic wedding"},
            headers={**OWNER, "Idempotency-Key": synthetic_id("create")},
        )
        self.assertEqual(created.status_code, 201, created.text)
        return f'/v1/weddings/{created.json()["weddingId"]}'

    def populate(self, client: TestClient, base: str):
        initial = client.get(base + "/draft", headers=OWNER)
        self.assertEqual(initial.status_code, 200, initial.text)
        headers = {**OWNER, "If-Match": initial.headers["etag"], "Idempotency-Key": synthetic_id("populate")}
        updated = client.put(base + "/draft", json=draft_input(), headers=headers)
        self.assertEqual(updated.status_code, 200, updated.text)
        self.assertEqual(updated.json()["inputRevision"], 2)
        return headers, updated.headers["etag"]

    def run_request(self, client, base: str, label: str = "run", owner: dict = OWNER):
        return client.put(
            f"{base}/runs/{synthetic_id(label)}",
            json={"mode": "initial", "inputRevision": 2, "basePlanVersion": None}, headers=owner,
        )

    def test_end_to_end_candidate_scores_against_plain_original_inputs(self):
        with local_client() as client:
            base = self.create_draft(client)
            self.populate(client, base)
            completed = self.run_request(client, base)
            self.assertEqual(completed.status_code, 201, completed.text)
            payload = completed.json()
            self.assertEqual(payload["state"], "complete")
            candidate = payload["result"]
            problem = SeatingInput(
                (
                    Guest(GUEST_A, "Guest A", requires_access=True, prefers_heat=True, preferred_zone_id=ZONE_B),
                    Guest(GUEST_B, "Guest B", preferred_zone_id=ZONE_B),
                ),
                (
                    Table(TABLE_A, "Table A", 1, ZONE_A, accessible=True),
                    Table(TABLE_B, "Table B", 1, ZONE_B, heated=True),
                ),
                (Zone(ZONE_A, "Entrance"), Zone(ZONE_B, "Window")),
                separations=((GUEST_A, GUEST_B),), locks=((GUEST_A, TABLE_A),),
            )
            assignments = tuple(Assignment(row["guestId"], row["tableId"]) for row in candidate["assignments"])
            self.assertFalse(verify_assignment(problem, assignments))
            self.assertEqual(score_assignment(problem, assignments), PreferenceScore(1, 0, 1))
            self.assertEqual(candidate["preference"]["total"], 2)
            self.assertTrue(candidate["proof"]["optimalityProven"])
            replay = self.run_request(client, base)
            self.assertEqual(replay.status_code, 200)
            self.assertEqual(replay.json(), payload)
            fetched = client.get(f"{base}/runs/{synthetic_id('run')}", headers=OWNER)
            self.assertEqual(fetched.json(), payload)
            self.assertIsNone(client.get(base + "/draft", headers=OWNER).json()["acceptedPlanVersion"])

    def test_idempotency_and_stale_drafts(self):
        with local_client() as client:
            base = self.create_draft(client)
            headers, _ = self.populate(client, base)
            replay = client.put(base + "/draft", json=draft_input(), headers=headers)
            self.assertEqual(replay.status_code, 200)
            self.assertEqual(replay.json()["inputRevision"], 2)
            modified = draft_input()
            modified["guests"][0]["name"] = "Another synthetic name"
            collided = client.put(base + "/draft", json=modified, headers=headers)
            self.assertEqual(collided.status_code, 409)
            stale = client.put(
                base + "/draft", json=modified, headers={**headers, "Idempotency-Key": synthetic_id("old-etag")}
            )
            self.assertEqual(stale.status_code, 409)

    def test_owner_isolation_and_cloud_fail_closed(self):
        with local_client() as client:
            base = self.create_draft(client)
            self.populate(client, base)
            self.assertEqual(client.get(base + "/draft", headers=OTHER_OWNER).status_code, 404)
            self.assertEqual(self.run_request(client, base, owner=OTHER_OWNER).status_code, 404)
        with local_client(cloud_mode=True) as client:
            response = client.get(base + "/draft", headers=OWNER)
            self.assertEqual(response.status_code, 401)

    def test_duplicate_and_malformed_identifiers_and_oversized_draft(self):
        with local_client() as client:
            base = self.create_draft(client)
            initial = client.get(base + "/draft", headers=OWNER)
            headers = {**OWNER, "If-Match": initial.headers["etag"], "Idempotency-Key": synthetic_id("bad-draft")}
            duplicate = draft_input()
            duplicate["guests"].append(duplicate["guests"][0].copy())
            self.assertEqual(client.put(base + "/draft", json=duplicate, headers=headers).status_code, 422)
            malformed = draft_input()
            malformed["tables"][0]["tableId"] = "bad-id"
            self.assertEqual(client.put(base + "/draft", json=malformed, headers=headers).status_code, 422)
            oversized = '{"unexpected":"' + "x" * (256 * 1024) + '"}'
            response = client.put(
                base + "/draft", content=oversized, headers={**headers, "content-type": "application/json"}
            )
            self.assertEqual(response.status_code, 413)

    def test_active_run_deduplicates_and_edit_prevents_stale_publication(self):
        entered, release = Event(), Event()

        def blocked_optimizer(problem):
            entered.set()
            if not release.wait(timeout=10):
                raise RuntimeError("Synthetic synchronization timed out")
            return solve_initial(problem)

        with local_client(optimizer=blocked_optimizer) as client, ThreadPoolExecutor(max_workers=1) as pool:
            base = self.create_draft(client)
            _, etag = self.populate(client, base)
            pending = pool.submit(self.run_request, client, base)
            try:
                self.assertTrue(entered.wait(timeout=5))
                self.assertEqual(self.run_request(client, base).status_code, 202)
                self.assertEqual(self.run_request(client, base, label="competing").status_code, 409)
                updated = client.put(
                    base + "/draft", json=draft_input(),
                    headers={**OWNER, "If-Match": etag, "Idempotency-Key": synthetic_id("change-during-run")},
                )
                self.assertEqual(updated.status_code, 200)
            finally:
                release.set()
            self.assertEqual(pending.result(timeout=10).status_code, 409)
            stored = client.get(f"{base}/runs/{synthetic_id('run')}", headers=OWNER).json()
            self.assertEqual(stored["state"], "stale")
            self.assertIsNone(stored.get("result"))

    def test_invalid_solver_candidate_is_withheld(self):
        def invalid_candidate(_problem):
            return SeatingResult(
                status="FEASIBLE", solver_status="FEASIBLE", source="solver",
                assignments=(Assignment(GUEST_A, TABLE_B),), preference=PreferenceScore(),
            )

        with local_client(optimizer=invalid_candidate) as client:
            base = self.create_draft(client)
            self.populate(client, base)
            failed = self.run_request(client, base)
            self.assertEqual(failed.status_code, 500)
            self.assertNotIn(GUEST_A, failed.text)

    def test_local_authentication_is_off_by_default(self):
        with TestClient(create_app(owner_resolver=lambda _request: "planner-one")) as client:
            response = client.post(
                "/v1/weddings", json={"name": "Synthetic wedding"},
                headers={"Idempotency-Key": synthetic_id("default-off")},
            )
            self.assertEqual(response.status_code, 401)


    def test_normalized_multibyte_draft_limit_is_distinct_from_request_limit(self):
        with local_client() as client:
            base = self.create_draft(client)
            etag = client.get(base + "/draft", headers=OWNER).headers["etag"]
            draft = {
                "guests": [
                    {"guestId": synthetic_id(f"cancelled-{i}"), "name": "💐" * 80, "status": "canceled"}
                    for i in range(500)
                ],
                "tables": [],
                "zones": [],
            }
            body = json.dumps(draft, ensure_ascii=False, separators=(",", ":")).encode()
            self.assertLess(len(body), 256 * 1024)
            response = client.put(
                base + "/draft", content=body,
                headers={
                    **OWNER, "If-Match": etag, "Idempotency-Key": synthetic_id("normalized-limit"),
                    "content-type": "application/json",
                },
            )
            self.assertEqual(response.status_code, 413)
            self.assertEqual(response.json()["code"], "draft_too_large")
            self.assertEqual(client.get(base + "/draft", headers=OWNER).headers["etag"], etag)

    def test_expired_run_cannot_publish_or_displace_its_replacement(self):
        now = [0.0]
        entered, release = Event(), Event()
        repository = MemoryRepository(clock=lambda: now[0])

        def optimizer(problem):
            if not entered.is_set():
                entered.set()
                if not release.wait(timeout=10):
                    raise RuntimeError("Synthetic synchronization timed out")
            return solve_initial(problem)

        with local_client(optimizer=optimizer, repository=repository) as client, ThreadPoolExecutor(max_workers=1) as pool:
            base = self.create_draft(client)
            self.populate(client, base)
            pending = pool.submit(self.run_request, client, base)
            try:
                self.assertTrue(entered.wait(timeout=5))
                now[0] = 31.0
                old_url = f"{base}/runs/{synthetic_id('run')}"
                self.assertEqual(client.get(old_url, headers=OWNER).json()["state"], "expired")
                replacement = self.run_request(client, base, label="replacement")
                self.assertEqual(replacement.status_code, 201, replacement.text)
            finally:
                release.set()
            self.assertEqual(pending.result(timeout=10).status_code, 409)
            new_url = f"{base}/runs/{synthetic_id('replacement')}"
            self.assertEqual(client.get(new_url, headers=OWNER).json()["state"], "complete")
            self.assertIsNone(client.get(old_url, headers=OWNER).json().get("result"))