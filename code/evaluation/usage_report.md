# Usage report: final

Built from the per-call logs that code/llm.py writes for every model call (tokens as reported by the API; cost from the prices in code/config.py). Cached replays cost nothing.

Provider: Anthropic (Messages API).

| stage | model | calls | cached replays | input | output | cache write | cache read | cost |
|---|---|---|---|---|---|---|---|---|
| decider | claude-sonnet-5-5 | 1818 | 0 | 5044 | 752206 | 2762535 | 12899823 | $15.7284 |
| judge (eval_dev) | claude-haiku-5-5 | 587 | 0 | 2180 | 1361377 | 3671401 | 1730354 | $1.1571 |
| audit (eval_evaluator_audit) | claude-opus-5-5 | 58 | 0 | 198 | 68912 | 331866 | 220615 | $3.0825 |
| all stages | all models | 2463 | 0 | 7422 | 2182495 | 6765802 | 14850792 | $19.9681 |

**Total: $19.9681** for this run, of the USD 100 project cap.

Total tokens: 23806511 (input 7422, output 2182495, cache write 6765802, cache read 14850792).
Average per request: 47613 tokens, $0.0399 over 500 requests.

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
