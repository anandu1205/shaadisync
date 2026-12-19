# Synthetic fixtures and feasibility evidence

The [feasibility ledger](../docs/progress/feasibility.md) describes evidence scope. The fixture manifest records paths, provenance and SHA-256 hashes. Fixtures are exact constraint inputs from F3, F4 and F6A. The initial fixture directory contains no plans. Replanning fixtures contain a prior accepted solver plan under case.previous and must only be used as the old plan for that replan.

## Local reproduction

Using the Python environment from the [local setup](../README.md#run-locally), run the following from the repository root in PowerShell.

```powershell
python -m benchmarks.m4a_initial --output "$env:TEMP\shaadisync-initial.json"
python -m benchmarks.m4b_replan --output "$env:TEMP\shaadisync-replan.json"
```

Both runners use the approved zone-preference objective. Choose fresh output paths to preserve the published evidence.

## Authenticated cloud benchmark

[M6D raw results](evidence/m6d-cloud.json) and the [acceptance report](../docs/progress/m6d-acceptance.md) identify the deployed runtime, fixed fixtures, client and backend timing, proof status and independent validation. The addition workload is adapted to 392→400 active guests to comply with the planner limit.

The [cloud runner](../frontend/tests/cloud-benchmark.mjs) uses the existing hosted planner's Cognito authorization-code flow. Run `node tests/cloud-benchmark.mjs` from `frontend/` with Chrome installed, following an approved deployment and cost allowance. Supply these values through process environment variables.

| Variable | Value |
|---|---|
| `SHAADISYNC_LIVE_ORIGIN` | Hosted SPA HTTPS origin |
| `SHAADISYNC_LIVE_API` | Deployed HTTP API base URL |
| `SHAADISYNC_LIVE_COGNITO` | Hosted Cognito sign-in origin |
| `SHAADISYNC_OWNER_A`, `SHAADISYNC_PASSWORD_A` | Authorized synthetic demo identity |
| `SHAADISYNC_BENCH_EVIDENCE` | Fresh sanitized JSON output path |
| `SHAADISYNC_BENCH_PRIVATE` | Private timing ledger path outside the repository |

The cloud runner creates independent synthetic weddings and incurs AWS usage. CloudWatch report correlation is performed separately before publication. Preserve the raw evidence, exclude request identifiers and credentials, and distinguish solver proof from feasible incumbents.
