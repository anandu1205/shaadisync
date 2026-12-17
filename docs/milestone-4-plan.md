# Milestone 4 proposed implementation plan

**Entry gate:** Human approval of Milestone 3 and of the scope in this plan. The lead is the supervisor. A maximum of four active participants includes the lead and at most three delegated agents. Each writer uses its own feature branch in a linked worktree. The lead owns shared contracts and integration. No agent provisions AWS during Milestone 4.

## Assignment and dependency waves

| Wave | Lead Engineering | Parallel delegated work, at most three | Gate |
|---|---|---|---|
| A · Contracts and vertical slice | Publish immutable first versions of domain schema, solver result interface, HTTP contracts and DynamoDB adapter boundaries. Assign worktrees based on the setup SHA. | Optimization: hybrid initializer and independent validator; Backend: draft/CSV/auth boundary and local repository adapter; Testing: exhaustive oracle, synthetic fixture loaders and contract tests. | Model and draft contract agree; seed → validate → respond is usable locally; mandatory constraints and legal fallback tested. |
| B · Replanning and accepted plans | Integrate optimizer behind the solver interface, resolve contract questions and sequence backend changes. | Optimization: lexicographic replanning, structural bounds, zone preference; Backend: versions, receipts, solve lease, atomic acceptance; Testing: bound oracle and race/owner-isolation tests. | Exact fixture optima and lower bounds checked, three zone penalties tested, stale/idempotent/concurrent accept passes, independent validation persists through acceptance. |
| C · Planner UX and packaging prep | Integrate by contract and select a verified synthetic demo fixture. | Frontend: CSV, seating board, previews, statuses and version acceptance; DevOps/AWS: offline SAM, full package and rollback estimate; Testing: integrated local flow and one-worker measurements. | Local planner flow works, auth bypass disabled in cloud config, package checks pass, all timings and limits are documented. AWS remains untouched. |
| D · Review and handoff | Pin a candidate SHA, ask for independent review, resolve blockers through owners, and request human acceptance. | Independent Review examines the pinned candidate read-only; Submission/Demo prepares script, write-up, evidence labels and rehearsal; Testing reruns the approved integration matrix. | No unresolved release-blocking correctness, isolation or privacy findings; measurements scoped; demo verified locally; cloud approval requested separately. |

Within waves, Frontend can take a freed slot after the contracts are frozen and use mocks. DevOps can start offline work once package interfaces are available. When all three worker slots are occupied, wait for one to finish before dispatching another. The reviewer examines a pinned checkout and does not edit the code under review.

## Integration order and acceptance

1. Lead freezes schemas, error/result statuses and storage contracts. Feature owners never edit a peer's directory without explicit reassignment.
2. Merge fixture/oracle groundwork, then optimizer and independent validator, then draft/API/storage. Integrate initial-response and replan/accept vertical slices before UI polish.
3. Integrate Frontend and offline SAM validation against the same API schema. Capture an end-to-end local rehearsal and the measured zone-objective reruns.
4. Review the pinned candidate. Require independent replay, sound relocation bounds versus exhaustive minima, proof/fallback accuracy, owner separation, size limits, idempotency, stale-version rejection, one concurrent acceptance winner and cloud-mode auth guard.
5. Lead submits the verification record for human approval. Later cloud tests must use Python 3.13 x86-64, 1,769 MB and one worker unless separately changed. No production provisioning, account changes, recording publication or submission follows from this plan alone.

Branch prefix is codex/. Use a linked checkout for each writer, rebase or merge only under lead coordination, and make small reviews tied to specific evidence. The approved [architecture schedule](architecture.md#10-hackathon-execution-schedule) governs date targets; if time is tight, keep the approved core path and escalate scope changes.
