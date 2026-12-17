# ShaadiSync contributor and agent instructions

Read [PROJECT_BRIEF.md](PROJECT_BRIEF.md), [the approved design](docs/architecture.md), [the testing strategy](docs/testing-strategy.md), and [STATUS.md](STATUS.md) before editing. The architecture is frozen by human approval. Propose changes in a decision record and wait for approval. Human instructions and managed permissions govern execution.

## Coordination

The Lead Engineering Agent owns shared contracts, milestone sequencing, branch hygiene and integration. Use the role definitions in .codex/agents and the [Milestone 4 plan](docs/milestone-4-plan.md). Count the lead as one active participant and allow at most three delegated agents. The lead dispatches assignments. Delegated agents do not spawn further agents. A task brief identifies branch, worktree, allowed paths, dependencies, tests and stop conditions.

Work from worktrees created from the agreed main SHA. Use one feature branch and one writer per worktree. Resume only on the assigned checkout. If shared contracts must change, request a lead-owned contract patch before crossing ownership. Merge through review. The Independent Review Agent reviews a pinned SHA and reports findings without editing the implementation it reviews.

## Mandatory safeguards

- Independently validate every returned seating arrangement against the original immutable inputs. Validate the candidate again at acceptance.
- Verify the independent relocation lower bound against exhaustive small-case fixtures. Bound claims must remain sound when mandatory constraints change.
- Rerun affected benchmarks after adding the approved zone preference objective. Report raw samples, platform, artifact, worker count, solver status, objective, bound, fallback source, proof stage and deadline.
- Preserve the best independently validated fallback. Only claim optimality when the recomputed objective and proof agree. Distinguish UNKNOWN from INFEASIBLE.
- Test idempotency, stale-version rejection, competing plan acceptance, solve lease expiry and two-owner isolation. Enforce request, CSV and DynamoDB item-size limits.
- Use synthetic data only. Keep local auth bypass disabled in cloud and exclude tokens, account IDs, personal paths and private logs from commits and demos.
- Do not publish withheld initial-plan witnesses as inputs or hints. F4 baseline plans are accepted solver outputs for replanning fixtures only.
- Do not provision, deploy, delete or modify AWS resources, billing, IAM or credentials without separate human approval. Preserve sanitized evidence.
- Stop on a milestone approval gate, unexplained correctness issue, secret or data exposure, possible cost impact, conflict outside owned paths, or architecture drift.

Record a handoff with exact checks and results, remaining limitations and the commit SHA. Mark unverified claims clearly. Worktrees isolate working files; the host permissions still apply.
