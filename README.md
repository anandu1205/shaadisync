# ShaadiSync

Winter-wedding seating that can adapt to new guests and unavailable tables while preserving as many existing assignments as possible.

Create a wedding, import guests, configure the venue, and review a validated seating candidate. After an edit, the planner shows exactly which surviving guests would move before you accept a new version. The [project brief](PROJECT_BRIEF.md), [frozen architecture](docs/architecture.md), [status](STATUS.md), and [Milestone 4 plan](docs/milestone-4-plan.md) describe the scope and approval gates.

## Run locally

Use Python 3.13 in an isolated environment and Node.js 22.12 or newer. Local mode uses process-local storage and a synthetic planner identity. Keep the backend bound to loopback and use synthetic data. By default the application requires authentication, and the cloud configuration disables the local opt-in.

~~~powershell
python -m pip install -r requirements-dev.txt
$env:SHAADISYNC_LOCAL_AUTH = '1'
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
~~~

In a second terminal, run the Vite planner.

~~~powershell
cd frontend
npm ci
npm run dev
~~~

Open [the local planner](http://127.0.0.1:5173) or [the local API docs](http://127.0.0.1:8000/docs). Run `npm run build` and `npm run test:browser` from `frontend/` with both services running and Chrome installed. For backend and offline infrastructure tests, run `python -m pytest -q tests infrastructure/test_offline.py` from the root. See [benchmarks](benchmarks/README.md) for the synthetic workloads and [the deployment runbook](infrastructure/README.md) for the separately approved AWS path.

| Path | Purpose |
|---|---|
| frontend/ | React planner and browser acceptance test |
| backend/ | FastAPI, optimization, immutable snapshots and repository adapters |
| infrastructure/ | Offline AWS configuration, packaging and deployment runbook |
| tests/ | Independent solver verification and API checks |
| benchmarks/ | Sanitized feasibility evidence and synthetic fixtures |
| submission/ | Demo and submission preparation |

See [the feasibility ledger](docs/progress/feasibility.md) for measured results and [AGENTS.md](AGENTS.md) for contributor instructions.
