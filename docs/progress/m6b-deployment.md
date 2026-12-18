# M6B backend deployment evidence

Approved source: `7c3e338e0903ba04d14374ae0ccc4b8627a255a2`. The Sydney stack `shaadisync-demo-2026` executed reviewed change set `shaadisync-5cd86c4bccdd-retry2` and reached CREATE_COMPLETE with all 20 expected resources complete. The Free Plan was active with approximately US$140 in credits.

## Resource and configuration verification

- Retained private artifact bucket `shaadisync-demo-26-7c3e338` and digest-keyed ZIP. Lambda's deployed code SHA-256 matches the M4D artifact.
- Lambda Python 3.13 x86-64, 1,769 MB, 20-second timeout, and one solver worker pinned in the verified source.
- HTTP API with ten JWT-authorized routes, correct issuer and client audience, 24-second proxy integrations, exact Amplify origin, ETag exposure and access logging.
- Active on-demand DynamoDB, TTL enabled on expiresAt. Cognito Lite, administrator-created users only, public OAuth code client, exact callback and logout and active hosted domain.
- Lambda-only IAM trust with the exact table-scoped read and transaction policy and dedicated log stream permissions. Ten API Gateway source-scoped invocation permissions and two log groups with three-day retention.
- Manual static Amplify app `shaadisync-demo-2026`, branch main, remains unpublished.

## Minimal smoke

The live unauthenticated endpoint returned HTTP 401 and exact-origin preflight passed. Three direct Lambda calls used synthetic gateway-shaped claims under an isolated synthetic owner, without creating Cognito users. The calls created a test wedding, saved a two-guest draft and generated a plan. They verified native OR-Tools, FastAPI, Mangum and the actual storage path.

| Operation | HTTP | Handler duration | Init duration | Peak memory |
|---|---:|---:|---:|---:|
| Create wedding | 201 | 891.31 ms | 1,173.49 ms | 119 MB |
| Save draft | 200 | 31.31 ms | — | 119 MB |
| Calculate initial plan | 201 | 2,507.99 ms | — | 233 MB |

The native solver returned OPTIMAL with proof, score and bound 2, and two assignments that independently satisfied every constraint in the fixture. Computation took 0.0943 seconds, of which 0.0792 seconds was solver time. This is a small synthetic runtime smoke. The draft and run remain in the isolated synthetic partition within the demo stack.

## M6C handoff

Retrieve `ApiBaseUrl`, `CognitoDomain`, `CognitoClientId` and the other deployment outputs directly from the named stack for the approved frontend build. Use the existing Amplify app and main branch. Output values and account identifiers are withheld from this evidence. Verify hosted sign-in and two-owner isolation with real Cognito-issued access tokens, live version acceptance, and representative 400-guest cloud performance during their approved stages.

Estimated preparation and smoke spend remains within the authorized US$2 allowance. Budget data can lag usage. The frontend publication and cloud qualification gates require human approval.
