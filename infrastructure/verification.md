# Offline package verification

The complete M4C package includes the Lambda entry point, backend and all 25 hash-pinned runtime dependency wheels. It was built with Python 3.13 from a local wheelhouse.

| Check | Result |
|---|---|
| ZIP size | 79,446,812 bytes compressed (75.77 MiB), 215,420,902 bytes extracted (205.44 MiB) |
| SHA-256 | `d806f9a94e0710da1de6df1d0fbb0a3f9521f08a0c79791e5dadd000fc04764b` |
| Lambda limits | Exceeds the 50 MiB direct upload limit. Use private S3. Fits the 250 MiB extracted limit with 46,723,098 bytes (44.56 MiB) to spare. |
| ZIP integrity | 6,295 entries and valid CRCs. All 193 shared libraries passed Linux ELF x86-64 checks. All 20 backend source files match the checkout. |
| Dependency closure | 25 distributions satisfy 34 active Linux CPython 3.13 requirements. |
| Offline SAM translation | SAM Translator 1.118.0 produced 20 resources, including 10 JWT-protected integrations at 24 seconds and 10 route-scoped API Gateway invoke permissions. |
| Infrastructure regression | Four offline infrastructure tests passed. |

Gate F5 verified native dependency execution on Lambda. The integrated M4C ZIP, deployed Cognito, actual DynamoDB transactions and cloud initializer latency still require verification after separate AWS approval.
