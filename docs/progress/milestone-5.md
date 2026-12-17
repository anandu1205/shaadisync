# M5 final local system acceptance

Baseline `d6cce6cf87324a3cce6fa89727dfa859ea8407ae`. Local readiness passed. The changes in this milestone are verification and deployment handoff files.

| Coverage gap | Evidence |
|---|---|
| Production bundle at the 400-guest limit | Chrome served the Vite production bundle over loopback against the actual FastAPI application and memory repository. The test loaded an existing synthetic input via HTTP, generated and accepted a plan through the planner, added a mandatory separation in the UI, inspected and accepted the replan, and opened both immutable versions. It independently checked assignments, all hard constraints, the preference scores and the relocation diff. |
| CSV edge cases and input limits | New tests verified quoted Unicode, BOM, an embedded newline, duplicate explicit IDs, a read-only preview at exactly 128 KiB and 500 rows, and rejection one byte over. A 500-record draft with 400 active guests was accepted. Adding one active guest or a 501st record was rejected without changing the saved revision. |
| Concurrency, isolation, preservation and deadlines | The final suite covered stale revisions and candidates, one concurrent acceptance winner, lease expiry, idempotent retries, two-owner access denial, fail-closed cloud authentication, bounded Lambda computation and ambiguous DynamoDB writes. The prior M4C and M4D browser runs cover CSV import, narrow layout, preserving the accepted plan after infeasibility, stale edits, and both timeout-recovery paths. |
| Release ZIP and offline deployment | Rechecked the existing ZIP against its manifest, all 20 backend sources, ZIP CRCs and all 193 Linux x86-64 shared libraries. The 75.77 MiB compressed and 205.44 MiB extracted artifact requires private S3 and fits the extracted limit. The final suite includes the offline infrastructure guard checks. The pinned Mangum smoke and SAM translation are reused. |

## System sample at 400 guests

| Case | Result | Independently checked | Computation | Browser to candidate |
|---|---|---|---:|---:|
| Initial seating | FEASIBLE. Preference 178. Optimality unproven. | Zero hard-constraint violations | 2.606 s | 3.551 s |
| Mandatory separation | OPTIMAL. Exactly one relocation proved. Preference 179 proved at that minimum. | Zero hard-constraint violations. The new separation required a move and there was a legal spare seat for a one-move solution. | 1.114 s | 1.205 s |

These are single Windows system trials. See [machine-readable evidence](m5-system-400.json) for first valid candidate, solver times and bounds. The initial solver's raw lower bound of -135 is not an observed penalty. M4A and M4B comparative benchmarks were reused.

## Reproduction and release gate

- `python -m pytest -q tests infrastructure/test_offline.py` passed 53 tests with the existing TestClient deprecation warning. `npm run build` passed.
- For the maximum-size browser check, run FastAPI in loopback local mode as documented in the README. Build the planner, run `npx vite preview --host 127.0.0.1 --port 15173 --strictPort` in `frontend/`, then run `node tests/system.mjs` from that directory. Set `SHAADISYNC_BROWSER_URL` for an alternate local URL.
- M6 still requires AWS approval, account and permission verification, live Cognito and DynamoDB checks, deployment validation, and cloud performance measurements. [M6 deployment checklist](m6-deployment-checklist.md)
