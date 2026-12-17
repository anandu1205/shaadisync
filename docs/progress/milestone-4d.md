# Milestone 4D independent review

Reviewed baseline `fed655ebdab3060ec82b78ecbf22c2841bf09ea6`. The independent reviewer covered hosted authentication, AWS wiring, IAM, packaging, and publication safety. The lead covered solver proof and fallback, persistence transactions, client recovery, and integration.

## Confirmed findings and fixes

- **Client recovery.** The browser gave up at 22 seconds, before the 24-second gateway deadline. A run lost before submission left the client polling a missing record indefinitely. The client now waits the approved 27 seconds, checks the original run after a disconnect, and offers an explicit retry with the same run ID and original input and base versions when storage reports no record. A committed run is recovered by reading it. HTTP 401 shows a sign-in message.
- **Cloud computation deadline.** The solver used its full local budget even after slow AWS reads, and the DynamoDB SDK defaults could outlive the invocation. The Lambda path now caps solver time against the remaining invocation time and reserves five seconds for persistence and response. The SDK uses 0.5-second connect and 1-second read timeouts and one attempt per call. An ambiguous transaction transport failure is retryable with its original request key. [Lambda context](https://docs.aws.amazon.com/lambda/latest/dg/python-context.html) · [DynamoDB SDK timeouts](https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/programming-with-python.html)

The review found no further confirmed critical defect in the independent assignment checks, relocation bounds and proof gates, owner-scoped access, lease or acceptance conditions, JWT routing, scoped runtime IAM, or staged publication content.

## Verification

- 51 backend and offline infrastructure tests passed. New coverage exercised the Lambda budget cap and ambiguous DynamoDB transport failure handling. A local smoke test with the pinned Mangum wheel confirmed invocation deadline propagation. The existing suite covered proof, fallback, concurrency, stale revisions, idempotency, and two-owner isolation.
- TypeScript and Vite production build passed. Chrome with the real local API recovered both an unsent initial request and an already completed replan whose response was lost. It also checked immutable versions, the exact move, stale draft handling, and an infeasible edit preserving the accepted plan.
- The [offline Lambda package record](../../infrastructure/verification.md) identifies the updated artifact. Existing M4A–M4C benchmark and feasibility evidence was reused.

## Remaining release risks

| Classification | Remaining risk |
|---|---|
| Blocking for cloud launch | Separate AWS approval, account plan, credits and deployer permissions. Verify the real Cognito-to-API path with two synthetic owners, DynamoDB transactions, and the deployed package before the public demo. |
| Non-blocking for this review | Hybrid initializer performance on Lambda remains unmeasured. Avoid claiming the cloud latency target until the production artifact is timed. The previous higher-memory rejection remains unresolved. |
