# Milestone 4A verification

## Implemented scope

The Lead froze the immutable domain and optimizer port plus HTTP/state contract before dispatch. Optimization implemented direct contradiction proofs, locked placement, deterministic most-constrained-first construction, greedy E + 2F + Z scoring, bounded move/swap selection, corrected Boolean affinity indicators, complete hints, one-worker CP-SAT and a validated fallback. Backend implemented typed draft/run API contracts, the local in-memory owner-scoped repository, idempotency and lease handling, and fail-closed authentication scaffolding. Testing implemented the independent checker, exhaustive references, integration tests and the zone benchmark. Production replanning, plan acceptance and AWS provisioning remain gated.

## Tests

The complete local suite passed **21 tests** with Python 3.13.2 and OR-Tools 9.15.6755. The Starlette TestClient emitted one deprecation warning for its HTTPX adapter. Coverage includes hard constraints, invalid and duplicate identifiers, independent E/F/Z arithmetic, exhaustive small-case optimum, provable infeasibility, construction failure followed by real solver recovery, UNKNOWN, actual and injected timeout fallback, expired solver budget, oversized and normalized byte limits, default/cloud auth denial, two-owner isolation, idempotency, stale drafts/runs and expired leases.

The independent optimizer comparison checked 32 small four-guest cases (21 OPTIMAL and 11 INFEASIBLE) in the specialist worktree. Separately, the lead ran actual local HTTP over Uvicorn/FastAPI, using a synthetic draft with a locked guest, access requirement, separation, closed table and cancelled guest. Create, draft read/write, initial solve, replay and run fetch succeeded. The independently checked solution placed all 3 active guests and excluded the cancelled guest. E = 1, F = 1 and Z = 1, so P = 4. CP-SAT returned OPTIMAL with bound 4. [Sanitized HTTP evidence](../../benchmarks/evidence/m4a-loopback.json)

## Local zone-preference benchmark

Three trials per 400-guest fixture, one worker, from the 1712/1812/1912 F3 inputs and restrictive seed 2012. Four zones were assigned deterministically, with a preferred zone for every third guest. No stored witness or previously solved assignment was supplied as an initial input or hint. Only validated constructive assignments became hints. The harness records first validated candidate time separately from total computation including validation. HTTP/persistence and Lambda are outside these times.

| Seed | First validated candidate (ms) | Total computation (s) | E, F, Z | P | Raw CP-SAT lower bounds |
|---|---:|---:|---|---:|---|
| 1712 | 23.56–33.02 | 2.636–2.733 | 24, 55, 46 | 180 | −121 |
| 1812 | 27.19–33.45 | 2.643–2.965 | 25, 56, 42 | 179 | −116 |
| 1912 | 26.31–30.37 | 2.656–2.788 | 23, 54, 59 | 190 | −122 to −120 |
| 2012 | 26.89–27.82 | 2.572–2.624 | 37, 77, 43 | 234 | 31 |

All 12 local runs returned independently validated FEASIBLE arrangements under the 10-second target, with zero hard-constraint violations. CP-SAT reported FEASIBLE in each run; none proved optimality or beat the validated polished seed. Raw negative bounds are weak lower bounds, not attainable negative penalties. Scoring now includes requested zones, so scores cannot be compared directly to F6A without controlling for the objective. The different seeded search caps also prevent a like-for-like speedup claim. These results do not measure the production hybrid on Lambda. [Raw benchmark results](../../benchmarks/evidence/m4a-local-initial.json)

## Verification commands

Run with the pinned local development dependencies:

~~~text
python -m pytest -q -p no:cacheprovider
python -m benchmarks.m4a_initial --output benchmarks/evidence/m4a-local-initial.json
~~~

The local adapter is process-memory only. Real Cognito, DynamoDB writes, plan acceptance/concurrent acceptance, relocation proof testing in production, deployment and browser performance remain unverified or outside 4A. Any 4B implementation or cloud change requires separate approval.
