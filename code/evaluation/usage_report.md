# Usage report: final

Built from the per-call logs that code/llm.py writes for every model call (tokens as reported by the API; cost from the prices in code/config.py). Cached replays cost nothing.

Provider: Anthropic (Messages API).

| stage | model | calls | cached replays | input | output | cache write | cache read | cost |
|---|---|---|---|---|---|---|---|---|
| decider | claude-sonnet-5-5 | 1818 | 0 | 5044 | 752206 | 2762535 | 12899823 | $15.7284 |
| judge (eval_dev) | claude-haiku-5-5 | 1178 | 0 | 4382 | 2735258 | 7395622 | 3499377 | $2.3275 |
| audit (eval_evaluator_audit) | claude-opus-5-5 | 121 | 0 | 410 | 146527 | 723267 | 485546 | $6.6457 |
| all stages | all models | 3117 | 0 | 9836 | 3633991 | 10881424 | 16884746 | $24.7016 |

**Total: $24.7016** for this run, of the USD 100 project cap.

Total tokens: 31409997 (input 9836, output 3633991, cache write 10881424, cache read 16884746).
Average per request: 62820 tokens, $0.0494 over 500 requests.

## Retries and guard violations (decider)

| measure | count |
|---|---|
| cases | 500 |
| cases with a retry | 188 |
| retries | 204 |
| flagged for review | 0 |
| fallback plans | 0 |

Guard violations by type, each sent back to the model. Hallucination types: nonexistent_id, unretrieved_id, non_record_source, metric_mismatch, invalid_allocation, test_cost_mismatch, unsupported_reason; format and style: schema, missing_rationale, rationale_too_long.

| type | count |
|---|---|
| rationale_too_long | 195 |
| schema | 1 |
| unsupported_reason | 20 |

Decider cost per case: $0.0315 over 500 cases.
