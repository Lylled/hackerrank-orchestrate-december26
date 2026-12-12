# Model check (spike) — 10 sample cases, same tools/prompt, effort=medium

Total spend for the check: ~$2.20. Scores vs. worked sample plans; h_* are hallucination counters.

| model | n | valid | alloc_exact | alloc_pairs_jaccard | unallocated_match | metric_pair_recall | metric_value_acc | meets_limit_acc | comparison_match | evidence_recall | h_nonexistent_ids | h_unretrieved_ids | h_invalid_allocations | retries | tool_calls | cost_total | cost_per_case | sec_per_case | est_500_cases |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| claude-haiku-5-5 | 10 | 1.00 | 1.00 | 1.00 | 1.00 | 0.33 | 0.90 | 1.00 | 1.00 | 0.41 | 0 | 0 | 0 | 0 | 8.1 | $0.05 | $0.005 | 20 | $2 |
| claude-opus-5-5 | 10 | 1.00 | 1.00 | 1.00 | 1.00 | 0.61 | 0.90 | 1.00 | 0.30 | 0.41 | 0 | 0 | 0 | 0 | 9.0 | $1.56 | $0.156 | 30 | $78 |
| claude-sonnet-5-5 | 10 | 1.00 | 1.00 | 1.00 | 1.00 | 0.42 | 0.80 | 1.00 | 0.40 | 0.45 | 1 | 0 | 0 | 0 | 7.4 | $0.59 | $0.059 | 14 | $29 |

| case | claude-haiku-5-5 | claude-opus-5-5 | claude-sonnet-5-5 |
|---|---|---|---|
| case_01 | exact=1 jac=1.00 unalloc=1 ev=0.69 | exact=1 jac=1.00 unalloc=1 ev=0.69 | exact=1 jac=1.00 unalloc=1 ev=0.77 |
| case_02 | exact=1 jac=1.00 unalloc=1 ev=0.31 | exact=1 jac=1.00 unalloc=1 ev=0.31 | exact=1 jac=1.00 unalloc=1 ev=0.27 |
| case_03 | exact=1 jac=1.00 unalloc=1 ev=0.24 | exact=1 jac=1.00 unalloc=1 ev=0.36 | exact=1 jac=1.00 unalloc=1 ev=0.44 |
| case_07 | exact=1 jac=1.00 unalloc=1 ev=0.43 | exact=1 jac=1.00 unalloc=1 ev=0.43 | exact=1 jac=1.00 unalloc=1 ev=0.48 |
| case_12 | exact=1 jac=1.00 unalloc=1 ev=0.52 | exact=1 jac=1.00 unalloc=1 ev=0.38 | exact=1 jac=1.00 unalloc=1 ev=0.48 |
| case_14 | exact=1 jac=1.00 unalloc=1 ev=0.35 | exact=1 jac=1.00 unalloc=1 ev=0.38 | exact=1 jac=1.00 unalloc=1 ev=0.42 |
| case_19 | exact=1 jac=1.00 unalloc=1 ev=0.29 | exact=1 jac=1.00 unalloc=1 ev=0.33 | exact=1 jac=1.00 unalloc=1 ev=0.38 |
| case_24 | exact=1 jac=1.00 unalloc=1 ev=0.45 | exact=1 jac=1.00 unalloc=1 ev=0.36 | exact=1 jac=1.00 unalloc=1 ev=0.41 |
| case_32 | exact=1 jac=1.00 unalloc=1 ev=0.45 | exact=1 jac=1.00 unalloc=1 ev=0.45 | exact=1 jac=1.00 unalloc=1 ev=0.45 |
| case_636 | exact=1 jac=1.00 unalloc=1 ev=0.40 | exact=1 jac=1.00 unalloc=1 ev=0.40 | exact=1 jac=1.00 unalloc=1 ev=0.40 |
