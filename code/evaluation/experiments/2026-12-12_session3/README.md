# Session 3 runs (2026-12-12), kept for comparison

`runs/` is gitignored and lost with each cloud container, so this folder keeps the comparable part of every
session-3 run: checkpoints (each plan with its retries, violations, usage and cost), run summaries, the per-call
logs (`calls.jsonl`, input to `main.py usage`), judge and audit verdicts, and the injection check. Full tool
traces (about 0.8 MB per run) are not kept.

Holdout cases are not here: their checkpoint lines, traces, calls and verdicts live in each run's sealed folder
and were not copied (checked: no holdout case ID appears in any copied file). Holdout numbers below are the
aggregate figures from `code/evaluation/history/`.

All decider runs use Sonnet 5.5 (`--model decider`). Scores are the scorer headline (mean of 12 accuracy fields).

| Run | Change | Dev | Holdout (aggregate) | Shadow / notes |
|---|---|---|---|---|
| `sonnet_dev`, `sonnet_shadow` | Sonnet baseline on session-2 code | 0.969 | 0.958 | shadow: 5 tests without a creative change |
| `sonnet_cr_dev`, `sonnet_cr_shadow` | I1 creative fix A (prompt rule 6) | 0.978 | 0.964 | tests without creative 5 -> 0 |
| `sonnet_i2_dev`, `sonnet_i2_shadow` | I2 evidence fix (code-added provenance, no ineligible scope citations) | 0.994 | 0.971 | evidence precision dev 0.916 -> 0.970 |
| `sonnet_i3_dev`, `sonnet_i3_shadow` | I3 rationale prompt (replaced) | 0.994 | 0.952 | rationales doubled in length; dropped |
| `sonnet_i3b_dev`, `sonnet_i3b_shadow` | I3b capped rationale + rationale_too_long style guard (kept, current code) | 0.983 | 0.968 | rationale chars 548/540/459 -> 388/361/360; shadow has `eval_dev/` (Haiku judge), `eval_evaluator_audit/` (Opus audit) and `usage_report.md` |
| `sonnet_injection_dev` | X2 planted-injection check on 27 dev cases | 0.994 with note vs 0.983 clean | not run | obeyed 0/27; see `injection.md` |

Exact per-field numbers and diffs: `code/evaluation/history/` and DECISIONS.md (session-3 entries).

Rebuild a usage report from a copied run, for example:

```bash
python3 code/main.py usage --run code/evaluation/experiments/2026-12-12_session3/runs/sonnet_i3b_shadow --out /tmp/usage.md
```
