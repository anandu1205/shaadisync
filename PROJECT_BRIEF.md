# ShaadiSync master project brief

## Objective and success criteria

ShaadiSync helps winter-wedding planners seat guests within access, capacity, separation and lock constraints, then handle last-minute changes with as few relocations as possible. The primary hackathon objective is a **top-10 eligible student shortlist for an Amazon interview**. Winning is secondary. The official judging criteria cover idea and impact, AWS use, design and usability, working execution, and a recorded demo under three minutes. The event runs 17–20 December 2026 IST. Target submission by 20:00 IST on 20 December. [Event and judging](https://www.wemakedevs.org/aws/winter) · [Submission and eligibility](https://www.wemakedevs.org/aws/winter/rules)

## Authoritative design and contracts

[The approved production architecture](docs/architecture.md) is incorporated by reference as the authoritative design. It contains the complete MVP, data shapes, API endpoints and status codes, DynamoDB keys and transactions, security, AWS resources, deadlines, schedule and demo steps. [Requirements](docs/requirements.md) and [testing strategy](docs/testing-strategy.md) operationalize those decisions.

- The single-owner workflow covers CSV preview and guest edits, venue/tables/zones, initial seating, minimum-disruption replanning, comparison, explicit acceptance and immutable history. Up to 400 active guests, 500 guest records, 40 tables, 12 zones and 400 separation pairs. No per-chair layout, public RSVPs, manual dragging, co-owner collaboration, messaging, exports, AI services, payments or multi-region deployment.
- Hard constraints are exactly one open table per active guest, capacities, required accessibility, mandatory separation, and active locks. Preference penalty = one for each heated preference missed, two per additional table occupied by an affinity group, and one for each requested zone missed. Lower is better.
- The approved initializer places locks first, selects the most constrained guest, greedily chooses legal tables, tries bounded restarts and applies constrained move/swap improvement. It independently validates and scores candidates, provides complete CP-SAT hints and keeps a validated fallback. A failed heuristic proves nothing about infeasibility.
- Replanning minimizes the number of surviving guests changing tables. New and cancelled guests do not count. Fix a proven minimum before minimizing preferences. Preserve the last accepted plan unless the planner accepts a complete validated replacement.
- Stateless React/TypeScript frontend on Amplify, synchronous FastAPI/Mangum through API Gateway HTTP API v2, owner identity from Cognito, and immutable DynamoDB snapshots and plan versions. Use conditional transactions and a short per-wedding compute lease. The verified AWS baseline is ap-southeast-2, Python 3.13 x86-64, 1,769 MB and one solver worker. Use a full Linux ZIP, private regional S3 and reviewed SAM/CloudFormation. Cloud provisioning remains gated.

## Verified evidence and limitations

The [feasibility ledger](docs/progress/feasibility.md) indexes the earlier sanitized trials and fixtures. M6D verified the deployed hybrid initializer and zone objective at 1,769 MB, one solver worker. All nine representative feasible cloud trials met the performance targets, six replans proved the minimum relocation count, and 12 complete plans passed independent validation. Initial preference optimality remains unproven. See the [final cloud evidence](docs/progress/m6d-acceptance.md) for measured times, bounds and limitations. The earlier 3,538 MB rejection has no confirmed account-specific explanation.

## Schedule and approval gates

Milestone 2 is approved and frozen. Milestone 3 is repository/workflow setup and human review. Milestone 4 begins only when approved, using the [parallel work plan](docs/milestone-4-plan.md). Production AWS changes, deployment verification, repository publication beyond the authorized setup, and submission are reviewed separately as applicable. The [architecture](docs/architecture.md#10-hackathon-execution-schedule) contains the IST schedule and a 2:48 demo storyboard. The public submission needs the repository, short write-up and a public or unlisted YouTube video. Use synthetic fixtures and clearly label local versus AWS results.
