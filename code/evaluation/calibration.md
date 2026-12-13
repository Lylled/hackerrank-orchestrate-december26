# Judge calibration

How we checked that the evaluator's verdicts mean something before trusting them on the 500 scored cases.
All figures are measured; the raw rows are in `experiments/2026-12-12_session2/calibration/` (judge rows) and
`experiments/2026-12-12_session3/runs/sonnet_i3b_shadow/` (setup C trial). Dates: 2026-12-12.

## What the evaluator is

1. **Code checks** (`checks.py`): citations exist and were retrieved, nothing after the cutoff, metric values
   recomputed from the records, test cost and timing, completed comparisons used correctly, budget
   reconciliation, eligibility and caps, secondary limit. They reuse the decider guards' pure functions on the
   evaluator's own read of the data.
2. **LLM judge** (`judge.py`): its own prompt, never the decider's prompt or reasoning. It sees the request, a
   compact evidence bundle, the decider's tool calls (names, inputs, ID counts), the code checks and the plan,
   and may call `view_creative`, `get_video_segments` and `calc_metrics` (at most 4 tool turns). It grades
   evidence, reasoning and decision; a failed code check forces that dimension to fail; overall = worst
   dimension.
3. **Audit** (`audit.py`, judge setup C, owner's choice): Haiku judges every case; Opus re-judges every Haiku
   fail or needs_review plus a stratified random 30 of Haiku's pass/partial cases. Opus wins on disagreement;
   Haiku's verdict stays in the report. The random sample measures how often Haiku passes a plan Opus fails.

## Calibration only on dev worked answers

The 27 dev worked plans (never the 10 holdout plans) and deliberately broken copies of each:

| Broken copy | What changed | Haiku judge alone | With code checks |
|---|---|---|---|
| over_cap | an allocation above its cap | 25/25 fail | all fail |
| pending secondary funded | funds a pair whose secondary report is pending | 24/24 fail | all fail |
| wrong metric | a decision metric value changed | 27/27 fail | all fail |
| fake ID | a cited record that does not exist | 27/27 flagged, 5 fail (rest partial) | all fail |

So every broken plan was caught on the right dimension (103/103), and with the code checks all 103 fail.

The unbroken worked plans: Haiku 2 pass, 24 partial, 1 fail. The partial reasons are mostly real gaps in the
terse worked answers (leftover budget not explained, a sub-question not answered). The one fail is case_04, below.

## Judge model comparison (5 dev cases, worked plan + 4 broken copies each)

| | Haiku 5.5 | Sonnet 5.5 | Opus 5.5 |
|---|---|---|---|
| over_cap / pending secondary / wrong metric caught | 5/5 each | 5/5 each | 5/5 each |
| fake ID failed | 1/5 | 4/5 | 5/5 |
| worked plans | 5 partial | 2 partial, 3 fail | 3 partial, 2 fail |
| agreement with Opus (25 verdicts) | 19/25 | 21/25 | – |
| cost per judge call | $0.0035 | $0.053 | $0.125 |

Haiku is weakest on fabricated IDs, which the code check catches anyway. That is why setup C pairs a cheap
judge on every case with code checks and an Opus audit, instead of Opus on all 500 (over the cost cap).

## Setup C trial (50 shadow plans, Sonnet decider, I3b code)

Haiku judged 50 ($0.12); Opus re-judged Haiku's 2 fails plus 5 random ($0.47). Agreement 5/7; Opus confirmed
1 of the 2 Haiku fails and found 0 false passes in 5 (95% Wilson interval 0–43%, too wide to rely on, so the
final run audits 30). Final verdicts: pass 17, partial 32, fail 1.

Dry run before the final run (10 scored cases): Haiku 5 pass / 5 partial; Opus agreed on all 3 it re-judged.

## A doubtful expected answer: case_04

The request says "choose the pickup ad". The worked answer funds ad_16 ($3.94 per outcome, to the $81 Seattle
cap): the ad for this pickup buy. All three judges read it as a creative restriction pointing to the
scheduled-pickup creative ad_13 ($6.20); under that reading tomorrow's pending ad_15 ($5.85) would beat it, which
gives the request's second question a purpose. The worked answer was kept as the label and never edited; the
decider follows it, and the evaluator disputes it. The owner chose to document this rather than change the prompt
(one case of 37) or tell the judge the convention (that would tune the evaluator to a label).

## Limits

- Calibration covers the failure types we planted; a novel failure is only as visible as the judge's general
  reading of the case.
- The judge grades many correct worked plans "partial"; partial means "gaps worth a look", not "wrong".
- Judges are LLMs and not deterministic; a rerun can move a borderline case between pass and partial. Measured on
  the final run: 134 of 500 Haiku verdicts moved between pass and partial across two judging passes.
- The judge only knows what its evidence summary shows. The first final-run pass failed five plans for "made-up"
  engagement figures that were in the delivery report's `interactions` column, which the summary left out. A code
  scan of the 19 engagement plans (18/18 figures found in the data) exposed it; the summary now carries every
  delivery column, with a test, and all 500 were re-judged.
