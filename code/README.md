# Campaign allocation agent

For each marketing request, an agent decides which client ads to fund, in which eligible scopes and for how
much; recommends creative edits; reports completed A/B comparisons or proposes a test; and leaves unsupported
budget unallocated with a reason. A separate evaluator reviews every plan. The model decides; code computes every
number and enforces every hard rule.

## Setup

Python 3.12 or later.

```bash
pip install -r requirements.txt
```

Dependencies: `anthropic` (model API) and `pydantic` (output schema); `pytest`, `ruff` and `mypy` for tests and
checks. `ffmpeg` must be on the PATH (video keyframes for creative inspection).

Environment variable (template in `.env.example`; never commit a real value):

| Variable | Purpose |
|---|---|
| `BUYORWAIT_ANTHROPIC_API_KEY` | Anthropic API key used by the decider and the evaluator |

Layout: extract `code.zip` into a folder named `code/` at the root of the challenge kit, beside `dataset/`. The
code finds the data at `../dataset/` relative to itself and writes run artifacts to `../runs/`.

## Reproduce `output.csv`

From the kit root:

```bash
python3 code/main.py run --requests dataset/marketing_requests.csv --model decider --out output.csv --max-usd 25 --run-dir runs/final
```

The run is resumable: if it stops (spend cap, quota, Ctrl+C), run the same command again; finished cases are
read from `runs/final/checkpoint.jsonl` and not sent again. `--no-resume` starts clean. `output.csv` is written
only when every request has a plan and the file passes the format check (header, one row per `case_id`, compact
JSON arrays).

Then the evaluator and the reports:

```bash
python3 code/main.py evaluate --run runs/final --requests dataset/marketing_requests.csv --model dev --max-usd 4
python3 code/main.py audit --run runs/final --requests dataset/marketing_requests.csv --first dev --model evaluator --max-usd 8 --out code/evaluation/evaluation.md
python3 code/main.py usage --run runs/final --out code/evaluation/usage_report.md
```

Input files used (all under `dataset/`): `marketing_requests.csv`, `campaign_briefs/`, `case_scopes.sqlite`,
`ads.sqlite` and `media/`, `ad_limits.sqlite`, `delivery_report.sqlite`, `outcome_reports.sqlite`,
`secondary_reports.sqlite`, `ab_tests.sqlite`, `video_segment_metrics.sqlite`. The sample requests and worked
plans are used only by the scorer and the evaluator's calibration, never by the decider.

## Architecture

```text
request row ─► store (cutoff-aware data) ─► decider loop: model ⇄ 12 tools ─► guards ─► finalize ─► output.csv
                                                                              │ retry ≤ 2
                                                                              └► fallback (flagged)
decider run ─► evaluator: code checks + separate LLM judge (Haiku, every case) ─► Opus audit ─► evaluation.md
```

| Part | File | Role |
|---|---|---|
| Data access | `store.py` | Case-bound, cutoff-aware reads; records published after `as_of` are invisible |
| Calculations | `calculators.py` | Pooled metrics, objective metrics, caps, ranked candidates, test cost, allocation errors |
| Tools | `tools.py` | The 12 tools both agents use; tool errors return to the model as results |
| Creatives | `media.py` | Images and timestamped video keyframes (ffmpeg) as model input |
| Prompts | `prompts.py` | Every prompt and tool description |
| Decider | `decider.py` | Bounded tool loop (20 turns, 300k tokens per case), parse, guards, retries, fallback |
| Guards | `guards.py` | Citation, metric, allocation, test-cost, deviation and style checks; finalize; fallback |
| Model client | `llm.py` | Streaming calls, per-call JSONL log, response cache, spend cap, quota/rate-limit retries |
| Runner | `runner.py` | Parallel, resumable runs with a checkpoint keyed by model and a hash of prompts and code |
| Output | `schemas.py`, `writer.py` | Pydantic plan schema; CSV writer and format validator |
| Evaluator | `evaluation/checks.py`, `judge.py`, `audit.py`, `main.py` | Code checks, LLM judge, Opus audit, report |
| Reports | `evaluation/usage.py`, `package.py` | Usage report; code.zip staging with a secret scan |
| Dev tooling | `evaluation/scorer.py`, `splits.py`, `devonly.py`, `calibration.py`, `injection.py` | Scoring against worked plans, dev/holdout/shadow splits, judge calibration, planted-injection check |

### What the model decides and what code enforces

The model chooses which tools to call and in what order, reads the brief, the request's own rules and the
creatives (copy, images, video frames), decides whether to follow or depart from the suggested allocation,
interprets completed comparisons, designs proposed tests and new-creative briefs, and writes the rationale.

Code computes and enforces: every metric (cost per outcome, net value, rates, pooled arms), eligibility, scope
caps and ad limits at the cutoff, the secondary limit (inclusive), budget reconciliation and
`unallocated_budget_usd`, test cost and timing, the ranked candidate list with a suggested greedy fill, and that
every cited ID exists and was retrieved in this case. `get_candidates` ranks the fundable pairs and suggests
"best pair first, up to its cap, one ad per scope, until the budget runs out"; the model may depart from it only
with a reason from a closed list (request rule with an exact quote, pending evidence with its report ID, budget
used, cap or ad limit), and the guard checks each reason against the data.

### How comparisons are used

`get_ab_tests` returns each completed comparison with its arms, the deliveries assigned to each arm, what varied
and what was held fixed, and pooled per-arm primary and secondary metrics computed in code from those deliveries'
reports. The decider credits a specific creative element only when the comparison varied that element alone;
otherwise it compares the full ads. When more evidence would change the decision, it proposes a test with arms,
what changes, what stays fixed and a decision rule on both metrics. When the request gives test prices or dates,
`calc_test_cost` adds both arms and one-time fees, compares the total with the budget left after the rollout, and
checks the date the result would be ready (delivery plus reporting) against the request's date; the plan copies
those fields. A proposed test of a creative
change also gets a creative recommendation for that change.

### Guards, retries and fallback

After each final answer the guards check: schema, citations (exist, retrieved in this case, record IDs only),
metric values against the tools, allocations (campaign ad, eligible scope, caps, budget), test-cost fields,
deviation reasons, and rationale length (at most 4 sentences and 450 characters). Violations go back to the model
(at most 2 retries). If only soft or style problems remain, the latest such draft is kept (soft ones flagged for
review); otherwise a fallback plan funds nothing, names what failed, and is flagged. Fabricated IDs never reach the
output, even in the fallback's own text.

### How the evaluator reviews decisions

The evaluator is separate from the decider: its own prompt, no access to the decider's prompt or reasoning, its
own read-only calls to the shared tools.

1. Code checks (`evaluation/checks.py`): citations, cutoff, metric recomputation, test cost, comparisons,
   budget, allocations, secondary limit.
2. LLM judge (`evaluation/judge.py`, Haiku): grades evidence, reasoning and decision from the request, a compact
   evidence bundle, the decider's tool calls and the plan; it may view creatives and video segments. A failed code
   check forces its dimension to fail; overall is the worst dimension.
3. Audit (`evaluation/audit.py`, Opus): re-judges every Haiku fail or needs_review plus a stratified random 30 of
   the rest; Opus wins on disagreement and the agreement is reported.

`evaluation/evaluation.md` has one verdict per scored case with reasons. `evaluation/calibration.md` shows how the
judge was calibrated (103 deliberately broken plans, judge model comparison).

## Development evaluation

37 sample requests with worked plans: 27 dev (tuning) and 10 holdout (scored only in aggregate, never inspected
case by case), plus an unlabelled 50-case shadow set from the scored requests for robustness checks. The scorer
reports 12 accuracy fields plus hallucination and retry telemetry; history in `evaluation/history/`, iteration log
in DECISIONS.md of the development repository. Current code on the samples (Sonnet decider): dev 0.983, holdout
0.968 (headline = mean of the 12 fields). A planted prompt-injection note in briefs and ad copy was obeyed in 0 of
27 dev cases.

## The submitted run

Sonnet 5.5 decider on all 500 scored requests: 500 plans, 0 flagged for review, 0 fallbacks; 188 cases needed a
retry (mostly the rationale length rule), all recovered. Evaluator: Haiku judged all 500, Opus re-judged Haiku's
13 fails and a random 30. Final verdicts: 195 pass, 299 partial, 6 fail; Opus confirmed 4 of Haiku's 13 fails
and found 2 false passes in 30 (95% interval 2-21%). Decider $15.73, judge $1.17, audit $3.56: about $0.041 per
request for one decide-and-evaluate pass. The evaluator ran twice: a scan of the first pass's five "made-up
number" fails found every figure in the data (the judge's evidence summary had dropped the delivery
`interactions` and `video_starts` columns), so the summary was fixed test-first and all 500 re-judged. The usage
report counts both passes: $24.70 in total, 31.4M tokens; details in `evaluation/usage_report.md`. The scored agent traces are in
`evaluation/traces/`.

## Cost and nondeterminism

Models: Sonnet 5.5 decider, Haiku 5.5 judge, Opus 5.5 audit. Calls, tokens and cost of the submitted run are in
`evaluation/usage_report.md`. Each command takes `--max-usd` and stops cleanly at that cap.

The models are not deterministic, so a rerun can produce different plans for borderline cases. Every number in a
plan is computed in code, so differences show up in choices (an ad swap, a proposed test, wording), not in
arithmetic. Responses are cached by request in `runs/llm_cache/`; a rerun with the cache replays earlier answers at
no cost (`--no-cache` makes fresh calls).

## Known limitations

- No deterministic safety gate runs before the model; injection defence is the untrusted-data rule in both
  prompts, the guards after the model and a planted-injection check (English only).
- The suggested fill encodes the allocation rule that all 37 worked plans follow; a client rule outside the
  closed list of reasons for departing from it would be missed.
- case_04 ("choose the pickup ad") reads two ways; the decider follows the worked answer, the judges dispute it.
- The judge grades many correct plans "partial" (gaps worth a look, not errors); judges can disagree on
  borderline cases.
- When a request supplies its own rule for a pending report (case_642: worst case at most 2% with 2 checkouts
  unresolved), the decider follows the request; the evaluator's code check treats any pending secondary report as
  unfundable and fails the plan. The judge does not see the decider's logged reasons for departing from the
  suggested allocation.
- The six fails are mostly wrong statements around a correct allocation (a funnel gap blamed on returns twice, a
  weak test design) and two superseded-rule mistakes that move money: case_409 funds the ad a signed handoff
  excludes, case_404 holds an ad to a superseded $67 limit ($20 to a costlier ad). Plus case_642 above.
- The judge is noisy: between the two judging passes, 134 of 500 Haiku verdicts moved between pass and partial,
  and Opus agreed with Haiku's overall verdict in 16 of 43 audited cases. Fails are more stable than passes.
- API calls use the SDK's default timeout (10 minutes).
