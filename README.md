# Are the Campaigns Working? — a campaign allocation agent for HackerRank Orchestrate

An AI agent that tells a marketing agency where to spend its clients' remaining campaign budgets. For 500
client requests across 30 campaigns it decides which ads to fund, in which markets and placements and for how
much. It also recommends creative edits, reports completed A/B comparisons or proposes a new test, and leaves
unsupported budget unallocated with a reason. Claude reads the briefs, the data and the creatives and makes the
decisions. Deterministic Python computes every number and enforces every hard rule.

This repository contains my entry to the HackerRank Orchestrate hackathon of December 2026. **I took part in the
live contest and placed 248th out of 4 459 participants (top 5.6%).**

The evaluation was based on:
- The code
- The generated `output.csv`
- The chat transcript with the AI coding agent
- A technical interview with an AI interviewer

## The challenge

[HackerRank Orchestrate](https://www.hackerrank.com/contests/hackerrank-orchestrate-december26/challenges/are-the-campaigns-working)
is an AI-agent hackathon. The December 2026 task, *Are the Campaigns Working?*, was to build an agent and a
separate evaluator for a marketing agency's budget review day.

Each client campaign has:
- a brief with a goal, a target audience, a qualifying outcome, a budget and a deadline;
- several ads, some with text, image or video variants;
- markets, audiences and placements, each with its own eligibility and spend cap;
- a primary objective (cost per outcome, net value or most confirmed outcomes) and a limit on a second metric
  to protect, such as a return rate.

Around these sit delivery reports, funnel and outcome reports that are published over time, secondary metric
reports, ad-specific limits, completed A/B comparisons, video engagement by timestamp and peer ads from similar
companies. Each request has an `as_of` date: only evidence published by then may be used.

For every request the output gives:
- the funded ad, scope and USD amount for each placement, and the budget left unallocated;
- the decision metrics with their status against the client's limit;
- creative recommendations and A/B comparison findings or test proposals, with test cost and timing;
- citations to the records the plan rests on;
- a short rationale.

The full specification is in [`problem_statement.md`](./problem_statement.md).

## What I did

I took part in the live contest and delivered the required files: `output.csv`, `code.zip` with the evaluation
and usage reports, and the chat transcript. I worked with Claude Code as the coding agent and made the decisions
myself:
- the model choice and the USD 100 budget cap for the whole project;
- the split between what the model decides and what code computes;
- the held-out set and the rules that keep it unseen;
- the evaluator setup;
- which fixes to keep, based on measured results.

All decisions are recorded with their reasons and measured results in [`DECISIONS.md`](./DECISIONS.md).

Main choices:
- **The model decides, the code computes.** Claude Sonnet 5.5 works through 12 tools: it reads the brief, the
  request's own rules and the creatives (copy, images and timestamped video frames), interprets comparisons,
  designs tests and writes the rationale. Every metric, cap, eligibility check, budget reconciliation and test
  cost is computed in Python.
- **Cutoff-aware data access.** The data layer is bound to one case and hides every record published after
  `as_of`, so the model cannot see the future.
- **A suggested plan with checked departures.** Code ranks the fundable ad and scope pairs and suggests a fill.
  The model may depart from it only with a reason from a closed list (a request rule with an exact quote, pending
  evidence, a cap or an ad limit), and a guard checks every reason against the data.
- **Guards after the model.** Citations must exist and have been retrieved in this case, metrics must match the
  tools, and allocations must respect caps and the budget. A violation goes back to the model at most twice;
  after that a fallback plan funds nothing and is flagged. Made-up IDs never reach the output.
- **A separate evaluator.** It has its own prompt and no access to the decider's prompt or reasoning. Code checks
  come first, then Claude Haiku 5.5 judges every plan, and Claude Opus 5.5 re-judges every fail plus a random
  sample of 30. The judge was calibrated on 103 deliberately broken plans.
- **Honest measurement.** Ten of the 37 worked samples were held out and scored only in aggregate. Their
  artifacts are sealed in their own folder, and a Claude Code hook blocks reads of them during development. A
  50-case unlabelled shadow set from the scored requests checks robustness.
- **Layered safety.** Briefs, ad copy and creatives are passed to the model as untrusted data. A planted
  prompt injection in the brief and every ad was obeyed in 0 of 27 cases. A secret scan runs before `code.zip`
  is written.
- **Reproducible and resumable.** Every model call is logged and cached, each run has a spend cap, and an
  interrupted run resumes from its checkpoint. Rerunning the final command made 0 calls and rebuilt a
  byte-identical `output.csv`.

## How it works

```text
request row ──► store (case-bound, cutoff-aware) ──► decider: Claude ⇄ 12 tools ──► guards ──► output.csv
                                                                                     │ retry ≤ 2
                                                                                     └► fallback (flagged)

decider run ──► code checks ──► Haiku judge (every case) ──► Opus audit ──► evaluation.md
```

| Module (`code/`) | Role |
|---|---|
| `store.py` | Case-bound, cutoff-aware reads; records published after `as_of` are invisible |
| `calculators.py` | Pooled metrics, objective metrics, caps, ranked candidates, test cost and timing |
| `tools.py`, `media.py` | The 12 tools; images and timestamped video keyframes (ffmpeg) as model input |
| `prompts.py` | Every prompt and tool description |
| `decider.py`, `guards.py` | Bounded tool loop, citation, metric, allocation and deviation checks, retries, fallback |
| `llm.py`, `runner.py` | Call log, response cache, spend cap; parallel, resumable runs with a checkpoint |
| `schemas.py`, `writer.py` | Pydantic plan schema; CSV writer and format check |
| `evaluation/` | Code checks, LLM judge, Opus audit, scorer, splits, calibration, injection check, usage report |
| `package.py` | `code.zip` staging with a secret scan |

[`docs/interview_brief.md`](./docs/interview_brief.md) traces one request through the whole
pipeline.

## Results

Scores against the worked sample plans (Sonnet 5.5 decider):

| Field | Development samples (27) | Held-out samples (10) |
|---|---|---|
| Allocation exactly as in the worked plan | 26/27 | 9/10 |
| Unallocated budget matches | 26/27 | 9/10 |
| Decision metric values | 27/27 | 10/10 |
| Secondary limit status | 27/27 | 10/10 |
| Comparison or test proposal agrees | 27/27 | 10/10 |
| Creative recommendation where expected | 27/27 | 10/10 |
| Citation precision / recall | 97% / 94% | 98% / 94% |
| Headline (mean of 12 fields) | 0.983 | 0.968 |

The submitted run on all 500 scored requests:
- **Plans:** 500 plans, 0 flagged, 0 fallbacks. 188 cases needed a retry, mostly for the rationale length
  rule, and all recovered.
- **Evaluator verdicts:** 195 pass, 299 partial, 6 fail. Opus confirmed 4 of Haiku's 13 fails and found 2 false
  passes in a random sample of 30.
- **Tests:** 252 offline tests, run in CI.
- **Cost:** decider $15.73, about $0.031 per request. With both evaluator passes the total was $24.70 and
  31.4M tokens, well under the USD 100 cap. See
  [`code/evaluation/usage_report.md`](./code/evaluation/usage_report.md).

## Running it

Requires Python 3.12 or newer, `ffmpeg` on the PATH and an Anthropic API key.

```bash
pip install -r code/requirements.txt
export BUYORWAIT_ANTHROPIC_API_KEY=...   # read from the environment only

# Generate output.csv (resumable; stops cleanly at the spend cap)
python3 code/main.py run --requests dataset/marketing_requests.csv --model decider \
  --out output.csv --max-usd 25 --run-dir runs/final

# Evaluator, Opus audit and usage report
python3 code/main.py evaluate --run runs/final --requests dataset/marketing_requests.csv --model dev --max-usd 4
python3 code/main.py audit --run runs/final --requests dataset/marketing_requests.csv --first dev \
  --model evaluator --max-usd 8 --out code/evaluation/evaluation.md
python3 code/main.py usage --run runs/final --out code/evaluation/usage_report.md
```

Tests:

```bash
cd code && python -m pytest -q
```

More options, the architecture and the evaluator are described in [`code/README.md`](./code/README.md).

## Known limitations

- No deterministic safety gate runs before the model, and the injection check is in English only.
- The suggested fill follows the allocation rule of the worked plans; a client rule outside the closed list of
  departure reasons would be missed.
- The six fails are mostly wrong statements around a correct allocation. Two move money: one funds an ad that a
  signed handoff excludes, one holds an ad to a superseded limit.
- When a request gives its own rule for a pending report, the decider follows the request, but the evaluator's
  code check fails the plan (one case).
- The judge is noisy: between two judging passes, 134 of 500 Haiku verdicts moved between pass and partial.
- The models are not deterministic, so a rerun without the cache can change choices in borderline cases. The
  numbers do not change, because code computes them.

## Repository layout

```text
code/              Agent, evaluator, tests, evaluation reports and experiment archives
dataset/           Challenge input data (from HackerRank)
docs/              Interview brief, project brief, backlog, model check, design and plan
spikes/            Model comparison spike run before the design was fixed
.claude/hooks/     Held-out guard and transcript log guard for Claude Code
DECISIONS.md       Decision log with measured results
```

## Credits

The problem statement, dataset and starter files are by HackerRank
([interviewstreet/hackerrank-orchestrate-december26](https://github.com/interviewstreet/hackerrank-orchestrate-december26)).
The solution was built with Claude Code; commits written by the agent are co-authored by Claude.
