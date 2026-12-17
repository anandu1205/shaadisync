# ShaadiSync production architecture proposal

**Milestone 2 · Approved and frozen · 17 December 2026 IST**

## 1. Decision summary

ShaadiSync gives a winter-wedding planner a table assignment that honors mandatory constraints, then adapts the plan when RSVPs or venue constraints change. The MVP’s signature interaction is previewing a late change, explaining who moves, and accepting a new plan without losing the original.

| Status | Decision |
|---|---|
| **Approved** | Initial seating uses most-constrained-first construction, greedy preference selection, bounded move-and-swap improvement, independent validation, complete CP-SAT hints and a validated fallback. Replanning minimizes surviving guests’ relocations first and preference penalties only after the minimum is proven. |
| **Approved baseline** | Sydney, ap-southeast-2. Lambda Python 3.13 x86-64, 1,769 MB, one CP-SAT worker. Full Linux dependencies are the provisional bundle. Rebuild and remeasure the production ZIP with the application included. |
| **Proposed** | One React SPA, one FastAPI Lambda, one API Gateway HTTP API, one DynamoDB table, one Cognito user pool and CloudWatch logs. Amplify Hosting serves the SPA. SAM describes the backend. Keep optimization synchronous and deadline-bound. |
| **Unresolved** | Cloud execution of the hybrid initializer, addition-case minimality on Lambda, the cause of the 3,538 MB rejection, and integrated API Gateway/Cognito/Amplify/DynamoDB/SAM permissions. |
| **Assumptions** | One owner per wedding, synthetic demo data, low demo traffic and a maximum of 400 active guests and 40 tables. Timing targets are subject to deployment testing. Repository creation, implementation and cloud changes require separate authorization. |

~~~mermaid
flowchart LR
  B["Planner browser · React SPA"] -->|Static site| H["Amplify Hosting"]
  B -->|Hosted sign-in · OAuth code + PKCE| C["Cognito user pool"]
  B -->|HTTPS · access token| A["API Gateway HTTP API · JWT authorizer"]
  C -.->|Token issuer| A
  A -->|Lambda proxy v2.0| L["Lambda · Mangum, FastAPI and CP-SAT"]
  L -->|Reads and conditional transactions| D["DynamoDB"]
  L -->|Structured logs| W["CloudWatch"]
  A -->|Gateway access logs| W
  Z["Private S3 build ZIP"] -.->|Deployment artifact| L
~~~

S3 holds build artifacts. The solver runs in the API Lambda process. The proposed stack has no queue, separate worker, container registry, VPC, cache, or AI model.

## 2. Exact MVP

| Workflow | Included |
|---|---|
| Planner and weddings | Sign in, create a wedding, list owned weddings, reopen a saved draft or accepted seating plan. One owner per wedding. |
| Guest intake | Preview a UTF-8 CSV import with row-level errors and apply it to the draft. Add, edit and cancel guests. Retain stable guest IDs across versions. |
| Venue | Edit table label, capacity, grid location, zone, heat, accessibility and open/closed state. |
| Constraints | Edit accessibility requirements, table locks, mandatory separation pairs, and one optional affinity group and preferred zone per guest. Record a heated-seating preference without collecting age or medical details. |
| Initial plan | Generate a complete validated table assignment, display status and preference breakdown, and accept explicitly. |
| Replan | Compare the edited draft with the current accepted plan. Preview additions, cancellations and moved guests before accepting a new version. |
| Seating view | Interactive table grid and accessible list. Show occupancy, heat, access and zones. Support selection, guest lookup, zone filtering and before/after comparison. |
| Failures | Explain a proven contradiction or expired search budget. Preserve the previous accepted plan while the edit is unresolved. |

**Proposed limits.** Up to 400 active guests, 500 guest records including cancellations, 40 tables, 12 zones, 400 separation pairs, table capacities of 1–20 and labels of up to 80 characters. Limit normalized draft JSON to 192 KiB, CSV upload to 128 KiB and 500 rows, and serialized run/plan records to 128 KiB including metadata. Verify UTF-8 byte lengths and DynamoDB item sizes before writes. Family and friends use the same optional single-group field.

**Out of scope.** Individual chairs, manual dragging of guests, freeform floor-plan design, co-planner sharing, public RSVP links, notifications, exports, payments, AI recommendations and cross-region deployment.

### Constraints and scoring

- Assign every active guest exactly once to an open table. Exclude cancelled guests.
- Respect open table capacities and accessibility requirements.
- Place each active mandatory separation pair at different tables.
- Preserve each active guest’s locked table. A closed or incompatible locked table is a contradiction until the planner changes the draft.

Proposed penalty, lower is better: **1 per heated-seating preference placed at an unheated table + 2 per additional table occupied by an affinity group + 1 per missed requested zone**. The first two weights match the benchmarks. The optional zone term is proposed and requires tests and a timing rerun. It contributes zero when absent. Preference never overrides a mandatory constraint or a proven minimum move count.

## 3. Optimization and result semantics

### Initial seating

1. Pin and normalize the input. Test provable contradictions such as total seat shortfall, accessible-seat shortfall, impossible locks, and two mandatory-separated guests locked to the same table.
2. Place locks first. Repeatedly choose the guest with the fewest eligible tables left. Break ties using constraint degree and group continuity. Choose a legal table using preference cost, family fit and protection of scarce accessible seats. Try a few deterministic restart orders under a short cap.
3. Independently validate every complete heuristic candidate. Improve the best one using bounded moves/swaps that preserve all constraints. Validate and score it again. Keep it before starting solver search.
4. Build the corrected table-level CP-SAT model with eligible guest–table decisions, sparse constraints for declared separation pairs, and group–table indicators. Hint all decision and auxiliary variables from the validated plan. If a valid seed exists, propose at most two seconds of solver search within the remaining deadline, because the local solver found no lower score than the polished seed in eight trials. With no valid seed, use the remainder of the search budget.
5. Validate any solver incumbent and recompute its penalty from the immutable input. Return the best independently validated candidate. An incomplete construction is never an infeasibility proof. Withheld benchmark witnesses are never inputs to the constructor or hints.

### Minimum-disruption replanning

Disruption is the number of stable guest IDs present in both the accepted plan and the new active guest list whose table changed. Additions and cancellations are reported separately.

1. Build the same hard-constraint model on the edited input. Hint compatible assignments from the previous plan. A hint is optional guidance; a lock is mandatory.
2. Minimize moves. A sound independent lower bound can count guests forced out of closed or newly inaccessible tables, plus disjoint old-table separation conflicts among guests not already counted.
3. Only after a validated incumbent matches a sound bound or the solver proves the recomputed relocation minimum, fix that move count and minimize preferences. Spend only the remaining shared budget.
4. If move minimality is unproven, return any valid incumbent with its bound and label. The previous assignment is an eligible fallback only if it is independently complete and valid for the revised input. If the preference stage ends UNKNOWN, keep the validated minimum-move plan and its existing proof. Leave the accepted plan intact until explicit acceptance.

| Status | Meaning for the planner |
|---|---|
| OPTIMAL | The stated stage’s objective is proven, provided independent validation and score recomputation agree. Show move proof and preference proof separately. |
| FEASIBLE | A complete valid plan exists; show the incumbent, applicable lower bound and independent move proof if available. |
| UNKNOWN with fallback | Return the validated plan and its source. The solver supplied no proof. |
| UNKNOWN without a plan | Search ended without a valid result. Keep the draft pending and offer constraint review or an explicit retry. |
| INFEASIBLE or conclusive precheck | No valid arrangement exists for this immutable input. Show a specific explanation only when established. |
| MODEL_INVALID or validator failure | Internal error. An INFEASIBLE solver result alongside a validated plan for the same input is also an internal contradiction. Log sanitized diagnostics and withhold the inconsistent claim. |

Return separate fields for outcome, plan source, each stage’s status, incumbent and bound, relocation proof, preference proof, independently recomputed score, and elapsed times. A negative solver bound is not an observed penalty.

### Deadlines

| Layer | Proposed guard |
|---|---|
| Initial computation | Target under 10 seconds from loaded immutable input to checked candidate. Use a 9.5-second monotonic computation budget and reserve at least 350 ms for independent checks and selection. |
| Replan computation | Target under five seconds over both stages. Start with a 4.6-second computation cap, a 350 ms validation reserve and a 2.8-second first relocation search slice. Any retry uses the remaining budget. |
| Handler and client | Lambda timeout 20 seconds as tested. Propose 24 seconds at HTTP API and 27 seconds of browser waiting. Bound search by available Lambda time with room for persistence and response. After a disconnect, check the same run ID before retrying. |
| Measurements | Instrument data load, construction, model setup, search, validation, write and response. Track cold and warm function measurements separately from browser latency. These are release targets, not cloud SLAs. |

API Gateway documents a 30-second maximum integration for HTTP APIs. Direct CLI timings include CLI startup and network overhead. [Lambda invocation limits](https://docs.aws.amazon.com/lambda/latest/dg/lambda-services.html)


## 4. Frontend and backend

**React SPA.** Use TypeScript, Vite and a modest CSS setup. Keep draft edits together in form state and use a typed API client. Organize four views: owned weddings, guest intake and constraints, venue configuration, and seating review. Implement an HTML or SVG table grid based on coordinates, with a keyboard-accessible table list, search, visible focus, responsive layout and persistent legends. Heat and accessibility need labels or icons in addition to color. The review shows table occupancy, the candidate and accepted versions, a change list with previous and next tables, separate additions/cancellations, and clear proof labels. Disable duplicate compute/accept actions. Keep an explicit loading state and avoid presenting fake progress percentages.

**FastAPI.** One deployable application. Use Pydantic types and OpenAPI, with clear boundaries between routes, owner authorization, CSV normalization, DynamoDB access, optimization and independent verification. The verifier consumes immutable input and plain assignments, with no solver-variable access. Mangum adapts HTTP API v2.0. Run CPU-bound solves off the ASGI event-loop path with one CP-SAT worker. Reuse the AWS SDK client across warm invocations, and keep solver/model objects request-local. Rehearse locally through the same domain rules and a temporary repository adapter. A local-only identity must be disabled in cloud.

## 5. Proposed API contracts

Routes use /v1, HTTPS and a planner access token. IDs are UUIDs. Draft revisions start at 1. Accepted version starts at null and then increases by one. Successful responses carry typed JSON. Errors use {code,message,fieldErrors?,requestId}. Use Cache-Control no-store for planner data.

| Route | Contract |
|---|---|
| POST /weddings | Request {name} plus Idempotency-Key UUID. 201 returns {weddingId,inputRevision,acceptedPlanVersion}. Replays return the original result. Reuse with different content returns 409. |
| GET /weddings | Returns owner-scoped heads. Query limit defaults to 25 and uses an opaque, owner-bound cursor. Invalid cursor returns 400. |
| GET /weddings/{id}/draft | Returns {inputRevision,acceptedPlanVersion,guests,tables,zones,separations,locks} and a draft ETag. Unknown/foreign wedding returns 404. |
| POST /weddings/{id}/imports/csv/preview | UTF-8 text/csv. Proposed columns guest_id,name,group_id,prefers_heat,requires_access,preferred_zone_id,status. Blank IDs are allocated for new rows. Return normalized rows and row/column errors; no write. Duplicate or unknown explicitly provided IDs and invalid zones require review. 413 for size/row caps and 422 for an unreadable format. |
| PUT /weddings/{id}/draft | Require If-Match draft ETag and Idempotency-Key. Replace the normalized snapshot and return the new revision/ETag. Preserve cancelled IDs with their status. 409 stale version or key collision, 428 missing precondition, 413 oversized snapshot, 422 invalid content. |
| PUT /weddings/{id}/runs/{runId} | Client-generated UUID. Request {mode,inputRevision,basePlanVersion}. Initial mode requires no accepted plan. Replan requires the current accepted version. 201 returns the stored outcome with a validated candidate if one exists. Same-key replay returns 200 for a saved result or 202 and Location for an active run. 409 stale versions, mismatched key or a competing active run. Persisted INFEASIBLE or UNKNOWN are domain outcomes, independent of transport errors. |
| GET /weddings/{id}/runs/{runId} | Returns running, stale, expired, internal-error or complete, with stored result if available. This route never starts a solve. |
| POST /weddings/{id}/plans | Require Idempotency-Key and {runId,expectedInputRevision,expectedAcceptedPlanVersion}. Accept the validated stored candidate and return {planVersion,inputRevision,runId}. 409 if versions moved or the candidate expired. 422 if there is no complete valid plan. |
| GET /weddings/{id}/plans | Paginated accepted version summaries in plan-version order. |
| GET /weddings/{id}/plans/{version} | Returns the selected immutable version, references, assignments, scores, proof and the associated input snapshot. 404 for an unknown version. |

Guest fields: guestId, name, status, groupId?, prefersHeat, requiresAccess, preferredZoneId?. Table fields: tableId, label, capacity, enabled, gridX, gridY, zoneId, heated, accessible. Separations are pairs of guest IDs; locks pair a guest ID with a table ID. Reject duplicate entity IDs, self-separation and invalid references. Authenticated callers cannot supply a candidate assignment to be accepted. Use 429 for throttle, 503/504 for service unavailability or timeout, and 500 for internal correctness errors. On a timeout, fetch the existing run before an explicit retry.

## 6. DynamoDB and concurrency

Use one on-demand regional table with string partition and sort keys, encryption at rest and no GSI or streams. Authorize every wedding operation via an exact, strongly consistent lookup of the owner-scoped head using the JWT subject. The server assigns a globally unique wedding ID. Scope client cursors and idempotency records to their owner and operation.

| PK | SK | Fields and access |
|---|---|---|
| OWNER#subject | WEDDING#weddingId | Mutable head and list row: title, draft revision, accepted version, timestamps and optional compute lease. Query head prefix and get exact head. |
| OWNER#subject | CREATE#requestId | Create receipt containing request hash and wedding ID. |
| WEDDING#weddingId | INPUT#paddedRevision | Immutable normalized snapshot JSON and schema metadata. Exact read at a pinned revision. |
| WEDDING#weddingId | RUN#runId | Idempotent request state, request hash, pinned draft/base versions, expiry, validation, scores, bounds and candidate IDs by table. |
| WEDDING#weddingId | PLAN#paddedVersion | Immutable accepted version, its input revision, predecessor, assignment IDs and proof. Query prefix for history and get exact version. |
| WEDDING#weddingId | REQ#DRAFT#requestId or REQ#ACCEPT#requestId | Durable retry receipt with request hash and prior successful version. |

Compact snapshots let the service commit a complete plan atomically. The proposed caps leave room below DynamoDB’s 400 KB item limit. Each transaction touches at most four distinct items, below the 100-item and 4 MB limits. Transactional operations consume extra read/write units; record sizes matter for cost. [DynamoDB transaction limits](https://docs.aws.amazon.com/amazondynamodb/latest/APIReference/API_TransactWriteItems.html) · [Read/write capacity accounting](https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/read-write-operations.html)

- **Create and edit.** Create the head, revision 1 and receipt atomically. Saving a draft conditionally advances its revision and writes an immutable input and receipt in the same transaction. First check a matching receipt on replay so a successful request can retry even after its ETag becomes stale.
- **Claim a solve.** A transaction checks expected draft/base versions, claims a per-wedding lease and writes the RUN item. Return the existing run for same-key retries. Concurrent solve requests fail while the lease is live. Propose a 30-second logical lease, longer than Lambda’s 20-second timeout.
- **Finalize.** Search against pinned immutable input and accepted plan. A transaction updates RUN and clears only the matching lease. If draft or accepted head changed during search, mark the result stale and clear that run’s lease only. An expired RUNNING lease is treated as expired by the application; DynamoDB TTL is housekeeping. A single request cannot spend a second solver budget to recover a stale or timed-out run.
- **Accept.** Revalidate the stored candidate against its pinned input. Atomically condition-check the candidate and both head versions, advance the accepted pointer, write the immutable plan, and store the receipt. A concurrent acceptance or edit causes conflict and leaves the winning state intact.
- **Read and retain.** Strong reads for head-sensitive operations. Historical plans always use their associated input revision. Propose 24-hour logical expiry for runs and receipts, with input/accepted history retained for the event. Review retention before any real use.

## 7. AWS, deployment, authentication and safeguards

| Component | Proposal |
|---|---|
| Lambda | One Event Function with Python 3.13 x86-64, 1,769 MB, one solver worker, 20-second timeout and the full verified Linux bundle. Add production code and pin the coherent AWS SDK dependency set before remeasuring. Preserve native libraries. |
| API Gateway | One regional HTTP API with explicit routes, Lambda proxy v2.0 and JWT authorization. Exact approved CORS origins, allow authorization, content-type, If-Match and Idempotency-Key headers, and expose ETag. Unauthenticated OPTIONS for preflight only. Use best-effort solve route throttling and restrict Lambda invocation to approved callers and the gateway. [JWT authorizers](https://docs.aws.amazon.com/apigateway/latest/developerguide/http-api-jwt-authorizer.html) · [SAM HTTP API](https://docs.aws.amazon.com/serverless-application-model/latest/developerguide/sam-resource-httpapi.html) |
| Amplify Hosting | Publish a static Vite build through the manual static ZIP path, with build output at the root and a SPA rewrite for app routes. Use the hosted HTTPS domain and keep private data and secrets out of build output. [Amplify manual deployment](https://docs.aws.amazon.com/amplify/hosting/userguide/manual-deploys.html) · [SPA rewrites](https://docs.aws.amazon.com/amplify/hosting/userguide/redirect-rewrite-examples.html) |
| Cognito | One proposed Lite user pool with classic hosted UI, approved callback/sign-out origins, public app client without a secret, authorization code flow and S256 PKCE. Disable self-sign-up and provision only authorized demo users. Keep short-lived access tokens in browser memory. Gateway validates issuer and app audience; backend requires token_use=access and the expected app-client context. Use sub for owner identity. Test isolation with a second synthetic owner. [Cognito authentication](https://docs.aws.amazon.com/cognito/latest/developerguide/cognito-user-pools.html) · [PKCE for browser clients](https://docs.aws.amazon.com/cognito/latest/developerguide/troubleshooting.html) |
| IAM and logs | Runtime gets only necessary DynamoDB and log operations scoped to its resources. The deployer retains private S3 artifact access and scoped iam:PassRole. Use structured request IDs, stage timings, input sizes, solver status/proofs and error codes. Keep log retention short, proposed three days. Never log guest names, complete payloads, tokens or secrets. Use standard Lambda REPORT and gateway access logs before custom metrics. [Lambda execution roles](https://docs.aws.amazon.com/lambda/latest/dg/lambda-intro-execution-role.html) |

**SAM feasibility.** Propose one SAM backend template for function, HTTP API, table, authentication, roles and log groups. Reuse the verified Windows binary-only Linux wheel route. Package production code alongside the full bundle, verify hash and sizes, upload to a private Sydney S3 build key derived from the content hash, and set SAM CodeUri to that object. The smoke ZIP measured 61,718,999 bytes compressed and 191,065,387 bytes extracted. This requires S3-backed deployment under the 50 MB direct and 250 MB unzipped Lambda limits. An AWS CLI CloudFormation change set with a prebuilt S3 artifact can apply the SAM transform. Installing SAM CLI or Docker is unnecessary for this route. Review the change set and IAM scope before execution, retain the previous artifact for rollback, and publish the static SPA separately. Actual stack creation and the production ZIP remain unverified. [SAM S3 CodeUri](https://docs.aws.amazon.com/serverless-application-model/latest/developerguide/sam-resource-function.html) · [Reviewing change sets](https://docs.aws.amazon.com/AWSCloudFormation/latest/UserGuide/using-cfn-updating-stacks-changesets-create.html) · [Lambda package limits](https://docs.aws.amazon.com/lambda/latest/dg/gettingstarted-limits.html)

**Cost and deployment gates.** Recheck STS, region, account plan, credits and resource-specific write/delete permissions before AWS changes. General Free Tier coverage and previous list access leave production write access unverified. Review stack changes, resource scope and credit limits before exposing an authenticated demo. Tag the single demo stack and keep an inventory. Use synthetic fixtures, a short log retention, no provisioned concurrency and one active solve lease per wedding. A planning envelope of 200 solver calls × 20 billed seconds at 1,769 MB is about 6,910 GB-seconds, roughly **US$0.12 in Lambda compute before allowances** at the public first-tier rate. Cold-start overage, other services and request charges are separate. It is an estimate, not a spending commitment. The existing $10 alert is not a hard cap. Obtain approval for a deployment allowance, then clean up demo resources after submission while retaining sanitized evidence and the video. [AWS service eligibility](https://docs.aws.amazon.com/accounts/latest/reference/supported-services-sign-up-new.html) · [Lambda pricing](https://aws.amazon.com/lambda/pricing/) · [AWS Free Tier alerts](https://docs.aws.amazon.com/us_en/awsaccountbilling/latest/aboutv2/tracking-free-tier-usage.html)


## 8. Testing and release criteria

| Stage | Acceptance criteria |
|---|---|
| Unit and reference fixtures | Test exact assignment, capacity, accessibility, locks, mandatory separation, cancellation, and closed tables. Enumerate small fixtures to check minimum moves and edge cases. Test heuristic dead ends, solver deadline UNKNOWN, and forced validated fallback. Independently reproduce preference and relocation arithmetic. |
| Parser, API and state | Test CSV quoted values, BOM, newlines, malformed or duplicate rows, Unicode and byte caps. Check same-key replay, stale draft, competing accept operations, expired leases, double-clicks, owner isolation and preservation of old accepted plans during errors. |
| Integrated path | Authenticate in a fresh browser, check CORS and refresh, save/read through DynamoDB, load the ZIP on Lambda, generate/accept/replan and reload the new version. Verify the version history and a meaningful infeasibility case. Smoke-check CloudWatch and rollback. |
| Reproducible workloads | Keep F3 seeds 1712/1812/1912, stress seed 2012 and the F4 addition and closure scenarios as fixed synthetic fixtures. Record artifact hash, model/settings, guest counts, hardware, solver/handler/client times, status, scores, bounds and validation. Preserve raw evidence and sample size. |
| Cloud qualification | During approved deployment, test the **hybrid** initializer at 1,769 MB and one worker before claiming cloud performance. Target at least three trials per representative case across cold/warm states if budget and time permit. Track first valid candidate separately from final response. Never infer a percentile from a handful of samples. |
| Release demo | A planner can import synthetic data, accept an initial plan, see why guests move, accept a replan and retain the previous plan during an infeasible edit. Record the actual working flow against the selected artifact. |

If the 400-guest cloud target is still missed, keep the same architecture and use a measured smaller cohort for the hosted recording. Show the 400-guest Windows results with the platform explicitly labeled. If a cloud permission blocks full deployment, preserve the working local rehearsal and use an actually verified AWS integration or organizer-accepted AWS open-source tooling before relying on a local submission. No claim of a publicly working app until that route is verified.

## 9. Evidence ledger and publication wording

The linked files contain per-trial details, statuses, bounds, scores, validation and fixture descriptions where applicable. They are outside the project workspace.

| Gate | Results and limits | Evidence |
|---|---|---|
| F1 · AWS access | STS, Sydney, and list/read access to Lambda, API Gateway, DynamoDB, Amplify and CloudWatch passed. The Free Plan was active when checked. These were scoped read-only checks. | Earlier Gate F1 report in this project conversation. |
| F2 · OR-Tools | Windows x86-64, CPython 3.13.2 and OR-Tools 9.15.6755 passed the CP-SAT smoke test. Windows and Linux wheels were identified. | [Production baseline package pins](../benchmarks/evidence/lambda-probe-pins.txt) |
| F3 · Initial Windows benchmark | Three OPTIMAL runs each at 50, 100 and 200 guests. End-to-end ranges were 0.04–0.05 s, 0.20–0.93 s and 2.68–5.56 s. At 400 guests three runs returned FEASIBLE in 10.44–10.87 s, first solver plans at 1.03–3.27 s. The strict 10-second target and optimality proof were missed at 400. All 12 returned plans validated, and the deliberately inaccessible fixture was proven infeasible. Eight workers. | [F3 raw trials](../benchmarks/evidence/f3-windows-initial.json) |
| F4 · Windows replanning | All 24 feasible cases had a proven minimum relocation count; preference optimality was proven in 23. Zero hard violations across 58 returned plans. Aggregate relocation reductions against full reoptimization were 98.42% at 200 and 98.50% at 400. 400-guest median 1.67 s, maximum 4.66 s. Eight workers. | [F4 raw trials](../benchmarks/evidence/f4-windows-replanning.json) · [Approved record](../benchmarks/evidence/f4-approved-baseline.json) |
| F5 · ZIP and native runtime | 20-package full ZIP at 61.72 MB compressed and 191.07 MB extracted. Ubuntu WSL resolved native dependencies across 193 ELF files. Lambda smoke at 1,769 MB returned HTTP 200 and CP-SAT OPTIMAL with assignment [1,0] on both calls. Cold initialization 3,324.38 ms; handler 155.19 ms cold and 5.01 ms warm; peak 194 MB. The 3,538 MB rejection remains unresolved. Cleanup independently verified. | [ZIP measurements](../benchmarks/evidence/f5-package-measurements.json) · [ELF audit](../benchmarks/evidence/f5-native-audit.json) · [Smoke and cleanup record](../benchmarks/evidence/f5-native-smoke.json) |
| F6 · Focused Lambda scalability | Nine invocations at 1,769 MB, one worker. Unseeded initial solves at 400 guests returned UNKNOWN in all three, with no valid plan. Warm handler/client medians 10.25/13.02 s. Addition cases all moved one guest with bound zero, so minimality remained unproven; medians 3.15/6.04 s. Closure proved eight moves and preference score 88; medians 1.59/4.33 s. Zero violations across six replans, cold init 2.51 s, 244 MB peak, independent cleanup passed. | [AWS trial evidence](../benchmarks/evidence/f6-aws-runtime.json) · [Independent cleanup](../benchmarks/evidence/f6-aws-cleanup.json) · [Approved F6 record](../benchmarks/evidence/f6-approved-aws-record.json) |
| F6A · Windows hybrid initialization | One worker. Approved constructor with polishing returned valid plans in 8/8 runs over three F3 seeds and one restrictive seed; unseeded returned 4/8. Full approved runs were 9.41–9.48 s. Construction and polishing phase took about 0.32–0.38 s. One actual and one forced solver UNKNOWN exercised the saved fallback. Independent replay checked 20 returned plans and 16 fallback candidates. No optimality proof, and no cloud hybrid measurement. | [Unseeded and constructive data](../benchmarks/evidence/f6a-windows-control-constructive.json) · [Polished raw trials](../benchmarks/evidence/f6a-windows-polished.json) · [Replay and grouped data](../benchmarks/evidence/f6a-verification-summary.json) |

### Reconciliation of 40 versus 41 ms

The fastest of the eight polished trials was seed 1912, repeat 1, at **0.04044680000515655 s**. The slowest first candidate was tight seed 2012, repeat 0, at **0.058013000001665205 s**. Publish **40.45–58.01 ms to a first validated candidate in eight one-worker Windows trials**, or “under 60 ms in eight local trials.” The minimum rounds to 40 ms at nearest whole millisecond and to 41 ms if rounded upward. The separate constructive-only run had a 32.71 ms minimum and is outside this polished range. None of these numbers is full optimization latency or cloud latency.

For the approved polished variant, the final preference ranges for F3 seeds 1712, 1812 and 1912 were 133–136, 121–131 and 121–129. The tighter workload returned 180–187 versus unseeded 230, with 404 seats and 280 separation pairs. The heuristic was successful in all 64 construction attempts in that variant. The benchmark does not establish production performance or general optimality.

## 10. Hackathon execution schedule

All times are IST. The organizer specifies Thursday, 17 December at 08:00 through the end of Sunday, 20 December. The internal target is submission by Sunday 20:00, leaving four hours before midnight. Confirm the displayed form deadline. The submission requires a public repository, a short write-up and a public or unlisted YouTube demo under three minutes. Verify student eligibility through the organizer flow. [Official event and judging criteria](https://www.wemakedevs.org/aws/winter) · [Submission and eligibility rules](https://www.wemakedevs.org/aws/winter/rules)

| Target | Exit condition |
|---|---|
| Thu 17 Dec, by 20:00 | Human approves scope and contracts; repository setup gets separate authorization. Demonstrate a local vertical slice for draft → initial solve → validated candidate. |
| Fri 18 Dec, by 13:00 | Complete minimum-disruption logic, versioning and API contracts. Demonstrate add → preview → accept locally and pass exhaustive reference checks. |
| Fri 18 Dec, by 21:00 | Integrate CSV, venue grid, before/after review, failure feedback and concurrency tests. Freeze additional features. |
| Sat 19 Dec, by 11:00 | If separately approved, package, review the change set, deploy the backend, publish the SPA, and check login and persistence. Run the hybrid cloud benchmarks. |
| Sat 19 Dec, by 17:00 | Choose the verified hosted or local recording path. Cut only optional polish if blocked. Rehearse before the evening and capture a draft recording. |
| Sun 20 Dec, by 14:00 | Final recording and write-up. Verify reproduction from the public repository and confirm that no real guest data or credentials were included. |
| Sun 20 Dec, by 20:00 | Submit, confirm receipt and check the video link signed out. Hold the remaining four hours for submission issues. |

## 11. Recorded demo

| Time | Scene | Judging criterion |
|---|---|---|
| 0:00–0:20 | A winter wedding loses a useful table shortly before guests arrive. Show why access, heat and keeping assigned guests together matter. | **Idea and impact** |
| 0:20–0:55 | Import synthetic CSV data, show heated and accessible table indicators, and accept an initial plan. | **Design and usability** |
| 0:55–1:55 | Add a late guest, then show an unavailable-table case. Compare affected guests and proof labels, and accept a replan. | **Execution** |
| 1:55–2:20 | Ask for more accessible seats than exist. Show the reason and preservation of the accepted version. | **Execution and usable failure handling** |
| 2:20–2:48 | Show the verified AWS path and sanitized evidence. Point to the reproducible benchmark and write-up. | **Built on AWS and recorded demo** |

Use the recorded video to show actual behavior, because the organizer scores submitted material and has no live demo. Show proof labels and measured outcomes from the fixture on screen. A working short flow is the priority.

## 12. Approval requested

- Confirm the defined MVP, owner-only model, limits and optional zone preference weighting.
- Approve the synchronous request path, DynamoDB snapshots/leases, and explicit stable-plan acceptance.
- Approve Cognito classic hosted sign-in, Amplify manual static hosting and the SAM/CloudFormation packaging plan.
- Approve the computation budgets and a short post-seed search that preserves validated fallbacks.
- Confirm the next milestone separately. Repository setup, implementation, AWS provisioning and agent configuration are outside this proposal.
