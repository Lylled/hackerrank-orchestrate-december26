# Session 2 runs (2026-12-12), kept for comparison

`runs/` is gitignored and lost with each cloud container, so this folder keeps the comparable part of every
session-2 run: checkpoints (each plan with its retries, violations, usage and cost), run summaries, judge
verdicts and judge calibration rows. Full tool traces (about 1 MB per run) are not kept.

Holdout cases are not here: their checkpoint lines, traces and verdicts lived in each run's sealed folder and were
not copied. Dev runs therefore score on the 27 dev cases only.

## Runs (`runs/<name>/`)

All decider runs use Haiku 5.5 (`--model dev`).

| Run | Code | What it is |
|---|---|---|
| `dev`, `shadow` | 50a9708 (same decider as 1261bdd: F-S v1) | Rerun baseline at session start. dev 0.9743, holdout 0.982 (aggregate), shadow 8 cases with a retry. Haiku judge verdicts in `eval_dev/`. |
| `ab_with_r{1,2,3}_{dev,shadow}` | ec4eb73 | F-S v2 (rewritten note + swap line) and fix A (candidate evidence IDs). No cached replays. |
| `ab_without_r{1,2,3}_{dev,shadow}` | ec4eb73 minus F-S (note key and swap line removed in a scratch copy) | Same as above without F-S. `ab_without_r1_shadow` finished case_339 on a resume after the tool_use bug fixed in f6b818c. |

`ab_fs_v2_table.json` holds the per-replicate A/B numbers reported to the owner (also in DECISIONS.md). F-S v2 was
kept by the owner.

## Judge calibration (`calibration/`)

Rows from `main.py calibrate`: each dev worked plan and its deliberately broken copies, judged without code checks
(`judge_only`) and with them applied (`with_checks`).

| File | Judge | Cases |
|---|---|---|
| `judge_dev.json` | Haiku 5.5 | 27 dev cases, compact bundle |
| `judge_decider.json` | Sonnet 5.5 | first 5 dev cases |
| `judge_evaluator.json` | Opus 5.5 | first 5 dev cases |

## How to compare a new run against these

From `code/`:

```bash
python3 -c "from pathlib import Path; from evaluation.scorer import summarize; from evaluation.devonly import dev_ids; print(summarize(Path('evaluation/experiments/2026-12-12_session2/runs/ab_with_r1_dev'), 'dev', dev_ids(), history_dir=None)['headline'])"
```

`evaluation.scorer.load_results` and `diff` work on these folders as on any run folder. Shadow runs have no
worked answers: compare their retries, violations and flagged counts from the checkpoint.
