# Milestone 4B verification

The approved 4A implementation was retained. The lead integrated the existing Optimization, Backend and Testing worktree commits, completed the production DynamoDB storage adapter, and resolved the independent review finding about transient storage contention. The frozen architecture was unchanged.

## Acceptance evidence

The actual FastAPI application ran over HTTP on loopback through Uvicorn. A synthetic wedding was created, its draft saved, and initial plan 1 accepted. The edited draft closed an occupied table, removed that guest's now-invalid lock and added a guest. Replanning proved exactly one surviving move and independently validated the result. The candidate was explicitly accepted as plan 2. Both plans retained their own immutable input snapshot. A later infeasible edit returned INFEASIBLE, acceptance returned 422, and plan 2 remained current and retrievable. [Sanitized HTTP evidence](../../benchmarks/evidence/m4b-loopback.json)

The complete regression suite passed **41 tests**. The only warning was Starlette TestClient's existing HTTPX adapter deprecation. Tests cover independent relocation/zone scoring, seven exhaustively checked small fixtures, structural lower bounds over a generated matrix (72 feasible of 96 cases), direct and solver infeasibility, stage UNKNOWN and fallback, leases, stale candidates, two-owner isolation, idempotency, one concurrent acceptance winner and input/record bounds. AWS SDK Stubber checked transaction request shape, pinned versions, atomic acceptance and receipt, lease claims, owner gating, route integration using an injected adapter, and transient-versus-stale handling. No AWS call was made. Independent review found the relocation proof sound and the cloud local-auth switch fail closed.

## Current zone-objective benchmark

[Raw local benchmarks](../../benchmarks/evidence/m4b-local-replanning.json) preserve every trial, input and source digest, status, bounds, proof, independent score and times. Windows x86-64, Python 3.13.2, OR-Tools 9.15.6755, one worker, shared 4.6-second budget with 0.35 seconds reserved. Two seeds per size, with addition, cancellation, mixed changes, separation, accessibility, closure and impossible scenarios. Deterministic zone requests are added to the synthetic inputs. Only previous accepted plans are supplied to replanning. Full reoptimization minimizes E + 2F + Z with no initial or previous-plan hint and the same time budget.

| Original guest count | Replan findings | Full reoptimization findings |
|---|---|---|
| 200 | 12 valid out of 12 feasible scenarios; 12 relocation and preference optima proved. Total moves 24, aggregate P 986. Valid computation 0.127–0.451 s. | 12 valid FEASIBLE; preference optimum unproven. Moves 1,890, aggregate P 1,864. Valid computation 4.256–4.265 s. |
| 400 | 12 valid out of 12 feasible scenarios; 12 relocation minima and 10 preference optima proved. Total moves 38, aggregate P 2,324. Valid computation 0.585–4.267 s; median 0.892 s. | 12 UNKNOWN within budget with no valid plan. No valid paired move or preference comparison at this size. |

Each method also proved the four impossible inputs infeasible. The independent verifier found zero hard-constraint violations in all 36 returned plans across the two methods. The 400-guest results with unproven preference optimality retained their independently proved relocation minimum. These are local in-process measurements, excluding HTTP, AWS and persistence latency. No claim about AWS deployment or live DynamoDB behavior follows from this evidence.

Reproduce with `python -m pytest -q -p no:cacheprovider` and `python -m benchmarks.m4b_replan --output benchmarks/evidence/m4b-local-replanning.json` in the pinned local environment. Hosted Cognito wiring, live DynamoDB verification, frontend, CSV preview, wedding listing and remaining deployment work are outside the completed local acceptance gate. No AWS resources were provisioned.
