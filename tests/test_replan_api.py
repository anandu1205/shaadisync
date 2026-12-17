"""Exercise the real FastAPI app through initial acceptance and immutable replanning history."""

from concurrent.futures import ThreadPoolExecutor
from unittest import TestCase

from backend.domain.replanning import ReplanResult
from backend.domain.seating import SeatingResult

from test_initial_seating_api import (
    GUEST_A, GUEST_B, OTHER_OWNER, OWNER, TABLE_A, TABLE_B, ZONE_A, ZONE_B,
    draft_input, local_client, synthetic_id,
)


NEW_GUEST = synthetic_id("replan-guest-c")


def accepted_plan(client, base, *, run_label="run", revision=2, accepted=None, key_label="accept-1", owner=OWNER):
    return client.post(
        base + "/plans",
        headers={**owner, "Idempotency-Key": synthetic_id(key_label)},
        json={
            "runId": synthetic_id(run_label),
            "expectedInputRevision": revision,
            "expectedAcceptedPlanVersion": accepted,
        },
    )


def replan_run(client, base, *, revision=3, accepted=1, run_label="replan"):
    return client.put(
        f"{base}/runs/{synthetic_id(run_label)}",
        headers=OWNER, json={"mode": "replan", "inputRevision": revision, "basePlanVersion": accepted},
    )


class ReplanApiTest(TestCase):
    def initialized(self, client):
        created = client.post(
            "/v1/weddings", json={"name": "Synthetic wedding"},
            headers={**OWNER, "Idempotency-Key": synthetic_id("create")},
        )
        self.assertEqual(created.status_code, 201, created.text)
        base = f'/v1/weddings/{created.json()["weddingId"]}'
        old = client.get(base + "/draft", headers=OWNER)
        new = client.put(
            base + "/draft", json=draft_input(),
            headers={**OWNER, "If-Match": old.headers["etag"], "Idempotency-Key": synthetic_id("populate")},
        )
        self.assertEqual(new.status_code, 200, new.text)
        run = client.put(
            f"{base}/runs/{synthetic_id('run')}",
            headers=OWNER, json={"mode": "initial", "inputRevision": 2, "basePlanVersion": None},
        )
        self.assertEqual(run.status_code, 201, run.text)
        return base

    def change_draft(self, client, base, draft):
        old = client.get(base + "/draft", headers=OWNER)
        revised = client.put(
            base + "/draft", json=draft,
            headers={**OWNER, "If-Match": old.headers["etag"], "Idempotency-Key": synthetic_id("edit")},
        )
        self.assertEqual(revised.status_code, 200, revised.text)
        return revised.json()["inputRevision"]

    def turnover(self):
        draft = draft_input()
        draft["guests"][0]["status"] = "canceled"
        draft["guests"].append(
            {"guestId": NEW_GUEST, "name": "New guest", "status": "active", "preferredZoneId": ZONE_A}
        )
        return draft

    def test_accept_replan_and_fetch_two_immutable_snapshots(self):
        with local_client() as client:
            base = self.initialized(client)
            first = accepted_plan(client, base)
            self.assertEqual(first.status_code, 201, first.text)
            self.assertEqual(first.json()["planVersion"], 1)
            self.assertEqual(first.json()["inputRevision"], 2)
            initial = client.get(f"{base}/plans/1", headers=OWNER)
            self.assertEqual(initial.status_code, 200, initial.text)
            immutable = initial.json()
            self.assertEqual({(a["guestId"], a["tableId"]) for a in immutable["assignments"]},
                             {(GUEST_A, TABLE_A), (GUEST_B, TABLE_B)})
            self.assertEqual(immutable["inputSnapshot"]["guests"][0]["status"], "active")
            self.assertEqual(self.change_draft(client, base, self.turnover()), 3)
            self.assertEqual(client.get(base + "/draft", headers=OWNER).json()["acceptedPlanVersion"], 1)
            self.assertEqual(replan_run(client, base, accepted=99, run_label="wrong-base").status_code, 409)
            computed = replan_run(client, base)
            self.assertEqual(computed.status_code, 201, computed.text)
            result = computed.json()["result"]
            self.assertEqual(result["comparison"], {
                "relocationCount": 0, "moved": [],
                "added": [{"guestId": NEW_GUEST, "tableId": TABLE_A}],
                "cancelled": [{"guestId": GUEST_A, "tableId": TABLE_A}],
            })
            self.assertTrue(result["proof"]["relocationProven"])
            replayed_run = replan_run(client, base)
            self.assertEqual(replayed_run.status_code, 200)
            self.assertEqual(replayed_run.json(), computed.json())
            second = accepted_plan(client, base, run_label="replan", revision=3, accepted=1, key_label="accept-2")
            self.assertEqual(second.status_code, 201, second.text)
            self.assertEqual(second.json()["planVersion"], 2)
            self.assertEqual(client.get(f"{base}/plans/1", headers=OWNER).json(), immutable)
            new = client.get(f"{base}/plans/2", headers=OWNER)
            self.assertEqual(new.status_code, 200, new.text)
            self.assertEqual({(a["guestId"], a["tableId"]) for a in new.json()["assignments"]},
                             {(NEW_GUEST, TABLE_A), (GUEST_B, TABLE_B)})
            self.assertEqual({guest["guestId"] for guest in new.json()["inputSnapshot"]["guests"]},
                             {GUEST_A, GUEST_B, NEW_GUEST})
            listing = client.get(f"{base}/plans", headers=OWNER)
            self.assertEqual(listing.status_code, 200, listing.text)
            self.assertEqual({plan["planVersion"] for plan in listing.json()["plans"]}, {1, 2})
            self.assertEqual(client.get(f"{base}/plans/2", headers=OTHER_OWNER).status_code, 404)
            self.assertEqual(client.get(f"{base}/plans", headers=OTHER_OWNER).status_code, 404)
            self.assertEqual(accepted_plan(client, base, owner=OTHER_OWNER).status_code, 404)

    def test_concurrent_acceptance_has_exactly_one_winner_and_receipt_replays(self):
        with local_client() as client, ThreadPoolExecutor(max_workers=2) as pool:
            base = self.initialized(client)
            keys = ("accept-a", "accept-b")
            submitted = [pool.submit(accepted_plan, client, base, key_label=key) for key in keys]
            responses = [future.result(timeout=10) for future in submitted]
            self.assertEqual(sorted(response.status_code for response in responses), [201, 409])
            winner = keys[next(index for index, response in enumerate(responses) if response.status_code == 201)]
            replay = accepted_plan(client, base, key_label=winner)
            self.assertEqual(replay.status_code, 200, replay.text)
            self.assertEqual(replay.json()["planVersion"], 1)
            changed = accepted_plan(client, base, key_label=winner, revision=3)
            self.assertEqual(changed.status_code, 409, changed.text)
            self.assertEqual(len(client.get(f"{base}/plans", headers=OWNER).json()["plans"]), 1)

    def test_stale_candidate_cannot_be_accepted(self):
        with local_client() as client:
            base = self.initialized(client)
            self.change_draft(client, base, draft_input())
            stale = accepted_plan(client, base)
            self.assertEqual(stale.status_code, 409, stale.text)
            self.assertEqual(client.get(f"{base}/plans", headers=OWNER).json()["plans"], [])
            self.assertIsNone(client.get(f"{base}/draft", headers=OWNER).json()["acceptedPlanVersion"])

    def test_unknown_replan_is_reported_and_cannot_replace_prior_accepted_plan(self):
        def unknown(_problem, _previous):
            return ReplanResult(SeatingResult(status="UNKNOWN"), relocation_solver_status="UNKNOWN")

        with local_client(replanner=unknown) as client:
            base = self.initialized(client)
            first = accepted_plan(client, base)
            self.assertEqual(first.status_code, 201, first.text)
            self.assertEqual(self.change_draft(client, base, self.turnover()), 3)
            case = replan_run(client, base)
            self.assertEqual(case.status_code, 201, case.text)
            self.assertEqual(case.json()["result"]["status"], "UNKNOWN")
            self.assertIsNone(case.json()["result"].get("assignments"))
            reject = accepted_plan(client, base, run_label="replan", revision=3, accepted=1, key_label="unknown")
            self.assertEqual(reject.status_code, 422, reject.text)
            self.assertEqual(client.get(f"{base}/draft", headers=OWNER).json()["acceptedPlanVersion"], 1)
