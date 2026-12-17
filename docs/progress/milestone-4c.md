# Milestone 4C acceptance evidence

The lead integrated the React planner, owner-scoped wedding listing, bounded CSV preview and API Gateway claim handling. The DevOps agent prepared the SAM template, Amplify static build, hash-locked packager and deployment and rollback runbook. The approved solver and immutable acceptance paths were reused.

## Local browser

The reproducible Chrome test in [frontend/tests/browser.mjs](../../frontend/tests/browser.mjs) uses the actual Vite app and FastAPI API with the loopback memory repository. It covered invalid CSV preview, valid import, venue controls, initial generation and acceptance, search, a replan, immutable plan history, reopening the wedding, and stale draft rejection with unsaved edits preserved.

Closing Marigold, opening accessible seating at Jasmine, adding Dev Example and cancelling Biren Example yielded exactly one relocation. Asha Example moved from Marigold to Jasmine. The backend proved the minimum of one move and preference penalty one. The planner accepted it as version 2. An edit closing the remaining table was infeasible, kept version 2 available and provided no acceptance action. The test verified a 390-pixel viewport without horizontal page overflow.

[Desktop replan](m4c-browser/replan-desktop.png) · [Mobile replan](m4c-browser/replan-mobile.png) · [Infeasible edit preserving version 2](m4c-browser/infeasible-keeps-version.png)

## Regression and package

- `npm run build` passed TypeScript and Vite checks. The main JS bundle was about 69 kB gzipped. Updating Vite to 7.3.8 cleared the dependency audit, which reported zero known vulnerabilities.
- `python -m pytest -q tests infrastructure/test_offline.py` passed 49 tests. The test client emitted one dependency deprecation warning. The suite includes CSV bounds and read-only behavior, owner scope, API Gateway access-token claim handling and the DynamoDB query shape through SDK Stubber.
- The [production ZIP manifest](../../infrastructure/verification.md) records compressed and extracted size, handler presence, native library checks, and the offline SAM translation. The [runbook](../../infrastructure/README.md) covers deployment and rollback after separate approval.
- Backend optimization benchmarks were reused from [Milestone 4A](milestone-4a.md) and [Milestone 4B](milestone-4b.md). The browser fixture measures workflow correctness. Cloud login, actual DynamoDB operations, deployed runtime and cloud performance remain unverified.
