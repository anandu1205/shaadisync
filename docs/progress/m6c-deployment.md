# M6C frontend and live integration

The existing Sydney Amplify static app and main branch deployed successfully at [ShaadiSync](https://main.d2g1db4igavj5l.amplifyapp.com). The production frontend was built from the approved M5 code at `7c3e338e0903ba04d14374ae0ccc4b8627a255a2` using the live API and public Cognito client configuration. The 73,168-byte static ZIP has SHA-256 `df876f6f9c395ec07a0c275a5de78645017bb3178838c15416e05a55ac05f3cd`. The verified build artifact is retained locally for rollback.

## Verified results

| Check | Result |
|---|---|
| Static build, credential-pattern scan, HTTPS and SPA rewrite | Passed |
| Cognito admin-only signup, authorization code and S256 PKCE, exact callback/logout | Passed |
| Hosted sign-in and sign-out for two synthetic users | Passed; access tokens held in memory |
| Missing bearer token and ID token | HTTP 401 |
| CORS | Exact deployed origin accepted, unrelated origin denied |
| Initial seating and explicit version acceptance | OPTIMAL, preference 0, independent hard-constraint checks passed |
| Edited draft and adaptive plan | OPTIMAL, one relocation proved, one addition and one cancellation, preference 1 proved |
| Concurrent acceptance | Exactly one HTTP 201 and one HTTP 409 |
| Stale revision | HTTP 409 |
| Owner isolation | Cross-owner read/write denied; foreign wedding excluded from lists |
| Fresh-session DynamoDB persistence | Both immutable accepted versions retrieved and independently validated |

The live case used three initial synthetic guests, two tables, an accessibility requirement, a closed table, a cancellation and a new guest. Both returned plans met every hard constraint. The browser test used the actual published SPA, real Cognito-issued access tokens and the real backend. Two administrator-created demo identities remain available for the authorized demonstration. Their passwords are stored in a local Windows DPAPI-protected inventory outside the checkout. No account identifiers, credentials or authentication tokens are recorded here.

Reproduction script: [frontend/tests/live-integration.mjs](../../frontend/tests/live-integration.mjs). It requires the approved synthetic identities and public deployment configuration supplied through process environment variables. Each execution creates synthetic wedding records.

Estimated deployment and integration usage remains below US$0.05 before credits, within the approved US$2 allowance. Full 400-guest cloud performance testing remains a separate M6D gate.
