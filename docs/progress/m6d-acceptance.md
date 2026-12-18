# M6D cloud performance and technical acceptance

The [live planner](https://main.d2g1db4igavj5l.amplifyapp.com) and production backend were verified in Sydney. Deployed code matches the reviewed M4D ZIP, with the M5 source commit `7c3e338e0903ba04d14374ae0ccc4b8627a255a2`, Python 3.13 x86-64, 1,769 MB, 20-second Lambda timeout and one solver worker. The exact backend and frontend rollback artifact digests matched their saved copies.

## Cloud trials

The authenticated API used a fresh wedding for each replicate, with a real Cognito access token and accepted initial baseline. Trials used existing approved seeds 1712 and 1812, with seed 1712 repeated independently. Each initial trial was followed by the matching F4 table closure. For the addition scenario, eight original non-locked, non-accessibility-required guests outside mandatory separation pairs were removed deterministically to retain the approved eight additions while respecting the 400-active-guest cap. Addition trials started at 392 and finished at 400 guests. No previous assignments were supplied as initial solver hints. The three 392-guest setup solves and unfavorable results are retained in the raw evidence.

| Scenario | Trials | First validated candidate | Computation | Solver | Lambda handler | Client-observed |
|---|---:|---:|---:|---:|---:|---:|
| Initial, 400 guests, 40 tables | 3 | 50.4–55.0 ms | 2.981–3.046 s | 2.008–2.040 s | 3.061–5.564 s | 3.416–5.920 s |
| Eight additions, 392→400, 40 tables | 3 | 4.5–4.7 ms | 0.603–0.633 s | 0.178–0.217 s | 0.718–0.745 s | 1.020–1.289 s |
| Table closure, 400 guests, 39 of 40 tables open | 3 | 4.5–4.8 ms | 0.572–0.619 s | 0.187–0.223 s | 0.682–0.722 s | 0.988–1.113 s |
| Infeasible accessibility edit | 1 | No candidate | 0.000864 s | Not run | 0.076 s | 0.358 s |

The production API exposes the first validated candidate, total computation, and solver times. Exact constructor-only duration was unavailable. The raw evidence reports total minus solver time as a non-solver envelope that includes model setup and independent validation. Initial non-solver time was 0.972–1.020 seconds. Both computation and client-observed times satisfied the initial 10-second and replan five-second targets in all measured representative feasible trials.

| Scenario | Preference and proof | Relocations |
|---|---|---|
| Initial | FEASIBLE in all three; preference 178, 184, 178; optimum unproven | Not applicable |
| Eight additions | OPTIMAL in all three; preference 179, 182, 179 at proven minimum | 0, 0, 0 proved |
| Table closure | OPTIMAL in all three; preference 179, 182, 179 at proven minimum | 8, 11, 8 proved |
| Infeasible accessibility | Capacity contradiction proved without CP-SAT; no candidate | Accepted version 2 retained and independently revalidated |

All 12 complete plans, including the three setup solves, had zero hard-constraint violations, missing assignments or duplicate assignments. Preference arithmetic and every relocation comparison were independently checked against immutable input and the previous accepted assignment. All six initial and setup solves retained the validated heuristic incumbent with solver status FEASIBLE. Four replans retained an independently validated constructive incumbent with a matching optimum proof and two returned a solver-sourced optimum. The initial raw objective bounds were negative lower bounds. The addition results pertain to the capped 392→400 workloads. The impossible edit required 147 accessible seats with only 146 available.

## CloudWatch and cost

The 46 recorded API calls plus the login-list call yielded 47 backend requests and 47 Lambda REPORT records. One automatic CORS preflight was excluded from the correlation. Exact gateway request IDs and sequential backend reports were joined in memory; durations were checked against the solver computation and gateway latency. The published evidence contains no request or session IDs. All 13 measured solver requests have correlated handler duration and peak memory.

Two Lambda initialization reports appeared outside the measured solver requests, with maximum initialization 1,190.85 ms. The first measured initial invocation had 5.564 seconds of handler duration. It had no Lambda initialization marker, so the extra handler time cannot be attributed conclusively to cold initialization. No controlled cold-start experiment was performed. Peak observed Lambda memory was 364 MB of 1,769 MB (20.6%).

CloudWatch reported 31,217 billed milliseconds, corresponding to roughly US$0.0009 in benchmark Lambda compute before allowances. The cumulative deployment, integration and benchmark usage is conservatively estimated below US$0.10. The US$10 monthly budget reported US$0.00 actual spend; available credits were US$159.999064 and the Free Plan was active. Billing measurements can lag usage.

## Final technical assessment

The deployed application meets the measured local and cloud acceptance targets. M6C evidence confirms hosted authentication, owner isolation, atomic acceptance, stale rejection, and persistence across sessions. M6D used a fresh hosted code-flow sign-in and logout, verified immutable accepted-plan preservation after an impossible edit, and confirmed deployment provenance and rollback artifacts.

Evidence: [cloud samples and solver proof fields](../../benchmarks/evidence/m6d-cloud.json), [benchmark runner](../../frontend/tests/cloud-benchmark.mjs), [M6C integration evidence](m6c-deployment.md), [M6B deployment evidence](m6b-deployment.md). Three representative trials per feasible scenario are limited descriptive samples. Neither a cloud latency SLA nor initial preference optimality is established by these results.

Recommended final technical acceptance. Submission preparation and any later cleanup remain subject to human approval.
