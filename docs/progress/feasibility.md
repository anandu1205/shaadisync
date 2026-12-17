# Feasibility and claims ledger

The complete frozen design and gate record are in [the architecture](../architecture.md#9-evidence-ledger-and-publication-wording). Published evidence below removes machine paths, returned optimizer assignments, and internal metadata unrelated to the benchmark. It contains no accounts, credentials or auth logs.

| Gate | Evidence and status |
|---|---|
| F1/F2 | Sydney read-only AWS access verified during F1. CP-SAT 9.15.6755 smoke passed on CPython 3.13.2 Windows. See [Linux probe pins](../../benchmarks/evidence/lambda-probe-pins.txt). |
| F3 | [Windows initial trials](../../benchmarks/evidence/f3-windows-initial.json). At 400 guests the eight-worker trials were feasible, but did not prove optimality or meet 10 seconds total. |
| F4 | [Replanning trials](../../benchmarks/evidence/f4-windows-replanning.json) and [approved results](../../benchmarks/evidence/f4-approved-baseline.json). All 24 feasible cases proved minimum moves; 23 proved preference optimality. Zero violations across 58 plans. |
| F5 | [Package sizes](../../benchmarks/evidence/f5-package-measurements.json), [native audit](../../benchmarks/evidence/f5-native-audit.json), [native smoke](../../benchmarks/evidence/f5-native-smoke.json). The full ZIP ran at 1,769 MB. The cause of the 3,538 MB rejection remains unresolved. |
| F6 | [AWS trials](../../benchmarks/evidence/f6-aws-runtime.json), [cleanup](../../benchmarks/evidence/f6-aws-cleanup.json), [approved record](../../benchmarks/evidence/f6-approved-aws-record.json). Unseeded initial solves returned UNKNOWN, one-move addition plans were valid with no minimum proof, and eight-move closures proved minimum. Peak 244 MB; independent cleanup passed. |
| F6A | [Single-worker control and constructor](../../benchmarks/evidence/f6a-windows-control-constructive.json), [polished initializer](../../benchmarks/evidence/f6a-windows-polished.json), [independent replay](../../benchmarks/evidence/f6a-verification-summary.json). Eight valid polished Windows trials, first candidates 40.45–58.01 ms and complete trials about 9.41–9.48 s. Lambda hybrid performance remains unverified. |

Report the audited minimum as 40.45 ms, or 40 ms at nearest whole millisecond. 41 ms is the same value rounded upward. The separate constructive-only run had a 32.71 ms minimum. Neither number is final client or Lambda latency. All previous scores exclude the proposed zone term; rerun affected benchmarks during Milestone 4. See the [synthetic fixture manifest](../../benchmarks/fixtures/manifest.json).
