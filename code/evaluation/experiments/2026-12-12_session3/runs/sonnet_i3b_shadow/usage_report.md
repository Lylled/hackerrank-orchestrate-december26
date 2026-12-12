# Usage report: sonnet_i3b_shadow

Built from the per-call logs that code/llm.py writes for every model call (tokens as reported by the API; cost from the prices in code/config.py). Cached replays cost nothing.

| stage | model | calls | cached replays | input | output | cache write | cache read | cost |
|---|---|---|---|---|---|---|---|---|
| decider | claude-sonnet-5-5 | 186 | 0 | 512 | 77270 | 297521 | 1322027 | $1.6497 |
| judge (eval_dev) | claude-haiku-5-5 | 62 | 0 | 226 | 139418 | 377591 | 198638 | $0.1189 |
| audit (eval_evaluator_audit) | claude-opus-5-5 | 8 | 0 | 30 | 10929 | 50395 | 13784 | $0.4734 |

**Total: $2.2421** for this run, of the USD 100 project cap.

## Retries and guard violations (decider)

| measure | count |
|---|---|
| cases | 50 |
| cases with a retry | 20 |
| retries | 20 |
| flagged for review | 0 |
| fallback plans | 0 |

Guard violations by type (hallucination telemetry; each one was sent back to the model):

| type | count |
|---|---|
| non_record_source | 1 |
| rationale_too_long | 20 |
| unsupported_reason | 3 |

Decider cost per case: $0.0330 over 50 cases.
