# Solver reproduction report (Phase 1)

Release: 0.2.0

Candidate DCFs (fully specified, not excluded by rule 1): **0**; reproduced within 5% on every endpoint: **0** (**0%**; acceptance threshold 60%: NOT met). Timing convention inferred by search (filing silent): 0.

Candidates are DCF rows whose inputs could all be built from verified data (status reproduced or miss); rows missing an input, including a terminal metric outside the projections, are 'underspecified' and are not candidates.

## Residual distribution (max relative error over the two endpoints)

| Bucket | DCFs |
| --- | --- |
| <=0.5% | 0 |
| 0.5-1% | 0 |
| 1-2% | 0 |
| 2-5% | 0 |
| 5-10% | 0 |
| >10% | 0 |

## Reasons for misses and drops

| Reason | DCFs |
| --- | --- |
| cash_flows_incomplete | 2 |
| in_review_queue | 39 |
| missing | 240 |

Per-DCF detail (disclosed ranges are answers to family C tasks, including held-out ones) is in `reports/private/solver_detail.md`, which is gitignored.
