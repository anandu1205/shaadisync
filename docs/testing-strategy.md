# Testing and benchmark strategy

| Layer | Required evidence before integration |
|---|---|
| Solver correctness | Independent validation of every complete plan from immutable inputs. Test locks, separation, accessibility, cancellation, capacity and closed tables. Separate OPTIMAL, FEASIBLE, INFEASIBLE and UNKNOWN. Test unproven results and validated timeout fallback. |
| Exhaustive oracle | Enumerate tiny edited venues. For every feasible case, independently compute the optimum and verify each structural relocation bound is at most that optimum. Assert equality only for certified cases. Include overlapping forced moves and separation edges, new/cancelled guests, zero and unavoidable moves, and contradictory locks. |
| Preference regression | Verify all three penalty components and rerun original seed and restrictive benchmarks with the zone term. Report local one-worker results and separate cloud runs if later authorized. |
| Backend contracts | CSV and JSON validation, actual UTF-8 byte limits and DynamoDB item-size guards. Test idempotent replay and payload mismatch, stale ETags, concurrent acceptance with one winner, lease expiry and overlap, and two synthetic owners with denied cross-access. |
| Browser and integration | Signed-in planner flow, accessible grid/list, correct old/new diff, stale-reload behavior, visible proof/fallback states, and an infeasible edit leaving the accepted plan untouched. Cloud configuration must reject local-auth bypass. |
| Packaging/deployment | Verify pinned native dependencies, ZIP digest and extracted size. After separate approval test Mangum, DynamoDB transactions, Cognito, CORS, rollback and CloudWatch. Verify hybrid Lambda latency at the approved baseline. |

Use fixed synthetic fixtures and archive sanitized raw results, hardware/runtime, exact settings, objective, bound, status, relocation proof, violations, and cold/warm/client timing. Do not include withheld initial witnesses in solver inputs. The [feasibility ledger](progress/feasibility.md) separates measured results from targets.
