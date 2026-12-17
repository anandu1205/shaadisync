# ShaadiSync

Winter-wedding seating that can adapt to new guests and unavailable tables while preserving as many existing assignments as possible.

The first local slice creates a wedding, stores a draft, and returns an independently validated initial seating candidate through FastAPI. It uses a process-local repository and a synthetic local planner identity. The [project brief](PROJECT_BRIEF.md), [frozen architecture](docs/architecture.md), [status](STATUS.md), and [Milestone 4 plan](docs/milestone-4-plan.md) describe the approved scope and subsequent human gates.

## Run locally

Use Python 3.13 in an isolated environment. Install the development requirements and explicitly opt in to local authentication. Keep the server on loopback. Hosted authentication and persistence are outside this slice. By default the application denies authenticated routes, and Lambda environments ignore the local opt-in.

~~~powershell
python -m pip install -r requirements-dev.txt
$env:SHAADISYNC_LOCAL_AUTH = '1'
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
~~~

Use the local API docs at http://127.0.0.1:8000/docs, or exercise the real FastAPI application with python -m pytest -q. For the 400-guest benchmark and its reproducible inputs, see [benchmarks](benchmarks/README.md).

| Path | Purpose |
|---|---|
| frontend/ | React planner experience, planned |
| backend/ | FastAPI, immutable seating contracts and initial optimization |
| infrastructure/ | AWS packaging and SAM, planned |
| tests/ | Independent solver verification and API checks |
| benchmarks/ | Sanitized feasibility evidence and synthetic fixtures |
| submission/ | Demo and submission preparation |

See [the feasibility ledger](docs/progress/feasibility.md) for measured results and [AGENTS.md](AGENTS.md) for contributor instructions.
