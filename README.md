# ShaadiSync

**Adaptive seating for winter weddings that keeps guests comfortable and minimizes last-minute moves.**

[Live application](https://main.d2g1db4igavj5l.amplifyapp.com) · [Cloud benchmark results](#verified-cloud-results) · [Run locally](#run-locally)

## The problem

Winter wedding planners must balance heated seating for elderly guests, accessibility, family groups, table capacities and guest conflicts. A late RSVP or a table closure can disrupt an arrangement that has already taken hours to prepare.

Spreadsheets and static seating charts make it difficult to check every constraint. Generating a fresh seating plan from scratch can also move guests unnecessarily. ShaadiSync gives wedding planners, venue coordinators and families a validated seating plan they can adapt as circumstances change.

## How ShaadiSync works

1. Import guests using CSV or add them manually.
2. Configure table capacities, heated seating, accessibility, venue zones, guest preferences, separation rules and locked assignments.
3. Generate and review an independently validated seating candidate, then explicitly accept it as the current plan.
4. Update the guest list or venue constraints when plans change.
5. Review exactly who would move, alongside additions and cancellations, before accepting a new version. Previous accepted versions remain available.

![ShaadiSync seating review showing one proven minimum relocation, separate additions and cancellations, and table occupancy](docs/progress/m4c-browser/replan-desktop.png)

*Actual local application screenshot using synthetic guests.* [Mobile view](docs/progress/m4c-browser/replan-mobile.png) · [Infeasible edit preserving an accepted plan](docs/progress/m4c-browser/infeasible-keeps-version.png)

## Verified cloud results

**All nine representative feasible cloud trials met their performance targets. All six replans proved minimum relocation counts.**

Measured through the deployed, authenticated API in AWS Sydney, using 1,769 MB Lambda memory and one CP-SAT worker. Each scenario had three independent trials.

| Scenario | Guests / tables | Computation | Client-observed latency | Outcome |
|---|---|---|---|---|
| Initial seating | 400 / 40 | 2.98–3.05 s | 3.42–5.92 s | Feasible, preference optimum unproven |
| Eight last-minute additions | 392→400 / 40 | 0.60–0.63 s | 1.02–1.29 s | Zero existing guest relocations, minimum proved |
| Table closure | 400 / 40, 39 open | 0.57–0.62 s | 0.99–1.11 s | 8, 11 and 8 relocations, each minimum proved |

- **50.4–55.0 ms** to the first independently validated initial candidate, measured inside the optimization workflow. The full client-observed initial latency is shown in the table above.
- **12 independently validated complete plans**, including three baseline setup solves, with zero hard-constraint violations, duplicate assignments or missing assignments.
- **364 MB peak Lambda memory** out of 1,769 MB allocated.
- **Below US$0.10 estimated cumulative AWS expenditure** at technical acceptance, before credits.
- **53 regression tests passed** at final local system acceptance.

[Full cloud evidence](docs/progress/m6d-acceptance.md) · [Raw samples, bounds and timings](benchmarks/evidence/m6d-cloud.json) · [Local acceptance evidence](docs/progress/milestone-5.md)

## Optimization engine

**Initial seating.** ShaadiSync builds a feasible candidate by placing locked guests first, prioritizing the most constrained guests, greedily selecting legal tables, and applying bounded restarts and move-and-swap improvements. A validated candidate becomes a complete hint for Google OR-Tools CP-SAT and remains available as a fallback.

**Adaptive replanning.** The solver first minimizes the number of surviving guests assigned to a different table. Once that minimum is proved, it optimizes preferences at the fixed relocation count. If time expires before minimality is established, the planner receives the validated incumbent with its actual proof status when one exists. Without a validated candidate or infeasibility proof, the result is UNKNOWN.

Every returned plan must satisfy capacity, accessibility, exactly one open table per active guest, mandatory separation and locked assignments. The preference penalty is the sum of missed heat requests, twice the additional tables occupied by each affinity group, and missed preferred zones.

## AWS architecture

```mermaid
flowchart TB
    subgraph Runtime["Runtime in ap-southeast-2"]
        Hosting["AWS Amplify Hosting"] -->|Serves static SPA| Browser["Planner browser<br/>React + TypeScript"]
        subgraph Backend["Authenticated backend"]
            Cognito["Amazon Cognito"]
            API["Amazon API Gateway<br/>HTTP API + JWT authorizer"]
            Lambda["AWS Lambda<br/>FastAPI · Mangum · OR-Tools"]
            DB[("Amazon DynamoDB<br/>Drafts, plans and transactions")]
            Logs["Amazon CloudWatch"]
            API -->|HTTP API v2| Lambda
            API -.->|JWT issuer and signing keys| Cognito
            Lambda <-->|Transactional reads and writes| DB
            API -->|Access logs| Logs
            Lambda -->|Execution logs| Logs
        end
        Browser <-->|OAuth code flow with S256 PKCE| Cognito
        Browser -->|HTTPS and bearer access token| API
    end
    subgraph Deployment["Deployment flow"]
        Build["Vite static build"] --> Hosting
        SAM["AWS SAM template"] --> CFN["AWS CloudFormation"]
        S3[("Private Amazon S3<br/>Verified Lambda ZIP")] -->|Artifact reference| CFN
    end
    CFN -.->|Provisions backend stack| Backend
```

| AWS service | Responsibility |
|---|---|
| Amplify Hosting | Hosts the responsive static planner |
| Cognito | Hosted sign-in, administrator-created accounts and access tokens |
| API Gateway | JWT authorization, HTTPS routing and exact-origin CORS |
| Lambda | Runs the synchronous optimization API in Python 3.13 on Linux x86-64 |
| DynamoDB | Persists immutable snapshots, versions, compute leases and idempotency receipts |
| CloudWatch | Records access logs, invocation duration and peak memory |
| S3 | Stores the private, digest-keyed deployment artifact |
| SAM and CloudFormation | Define and deploy the backend resources and scoped IAM role |

**Technology stack** — React, TypeScript, Vite, CSS, FastAPI, Pydantic, Mangum, OR-Tools CP-SAT, pytest and Playwright.

## Correctness and security

- Independent checks validate assignments, preference scores and relocation counts before returning a candidate and again at acceptance.
- Immutable snapshots and conditional DynamoDB transactions preserve accepted plans after failed or infeasible edits.
- Stale versions are rejected, requests are deduplicated and compute leases guard against competing requests.
- Wedding access is scoped to the authenticated Cognito owner.

Live integration verified two-owner isolation, access-token enforcement and persistence across sign-in sessions, with exactly one winner during concurrent acceptance. See the [integration evidence](docs/progress/m6c-deployment.md).

## Run locally

Prerequisites are Python 3.13, Node.js 22.12 or newer, and npm. From the repository root in Windows PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
$env:SHAADISYNC_LOCAL_AUTH = '1'
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

In a second terminal:

```powershell
cd frontend
npm ci
npm run dev
```

Open [the local planner](http://127.0.0.1:5173) or [the local API docs](http://127.0.0.1:8000/docs). Local mode uses a synthetic identity and in-memory persistence on loopback. The deployed backend disables the local authentication switch.

### Testing and reproduction

From the repository root, using the isolated Python environment:

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests infrastructure/test_offline.py
.\.venv\Scripts\python.exe -m benchmarks.m4a_initial --output "$env:TEMP\shaadisync-initial.json"
.\.venv\Scripts\python.exe -m benchmarks.m4b_replan --output "$env:TEMP\shaadisync-replan.json"
```

Run `npm run build` and `npm run test:browser` from `frontend/` with the local services running and Chrome installed.

The [benchmark guide](benchmarks/README.md) describes the fixtures, evidence and authenticated cloud runner. The [deployment runbook](infrastructure/README.md) covers offline package generation and the reviewed AWS deployment path.

## Limitations

- The planner supports up to 400 active guests, 500 guest records and 40 tables, with assignment at table level.
- Initial preference optimality remains unproven in the reported 400-guest cloud trials. Replan guarantees depend on the reported proof status.
- Cloud measurements are descriptive samples from synthetic workloads with limited cold-start coverage. They establish performance under the tested conditions.
- The hosted application uses administrator-created identities. For independent exploration, use the documented local setup.

## Hackathon

Built for [WeMakeDevs Winter Hacks 2026](https://www.wemakedevs.org/aws/winter), in collaboration with AWS Builder Center, December 17–20, 2026. The project addresses the winter and festive-season theme through comfortable, accessible seating and less disruption when wedding plans change.

Developed with OpenAI Codex assistance and the open-source technologies listed above. [Project requirements](docs/requirements.md) · [Architecture and decisions](docs/architecture.md) · [Technical acceptance](STATUS.md)
