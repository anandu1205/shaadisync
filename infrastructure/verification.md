# Offline package verification

The M4D release package includes the reviewed backend and all 25 hash-pinned runtime dependency wheels. It was rebuilt with Python 3.13 from the existing local wheelhouse after the timeout fixes. [M4C package record](https://github.com/anandu1205/shaadisync/blob/fed655ebdab3060ec82b78ecbf22c2841bf09ea6/infrastructure/verification.md)

| Check | Result |
|---|---|
| ZIP size | 79,447,220 bytes compressed (75.77 MiB), 215,422,130 bytes extracted (205.44 MiB) |
| SHA-256 | `5cd86c4bccdd9752824fca85e66d6fbe3e969578ca0418eadb8710009c736302` |
| Lambda limits | Exceeds the 50 MiB direct upload limit. Use private S3. Fits the 250 MiB extracted limit with 46,721,870 bytes (44.56 MiB) to spare. |
| ZIP integrity | 6,295 entries and valid CRCs. All 193 shared libraries passed Linux ELF x86-64 checks. All 20 backend source files match the checkout. |
| Dependency closure | 25 distributions satisfy 34 active Linux CPython 3.13 requirements. |
| Offline SAM translation | SAM Translator 1.118.0 produced 20 resources, including 10 JWT-protected integrations at 24 seconds and 10 route-scoped API Gateway invoke permissions. |
| Infrastructure regression | Four offline infrastructure tests passed. |

Gate F5 verified native dependency execution on Lambda. The reviewed M4D ZIP, deployed Cognito, actual DynamoDB transactions and cloud initializer latency still require verification after separate AWS approval.
