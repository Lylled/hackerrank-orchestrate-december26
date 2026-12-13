# Interview brief (draft, session 4)

For the owner's 30-minute interview. Every figure is measured; sources are DECISIONS.md, the eval history and
the run artifacts. Final-run figures are in the last section.

## 1. One request traced end to end (case_37, dry run)

Request: campaign_21, budget $130, objective cost_per_outcome (fulfilled first app order after a new install),
secondary seven_day_uninstall_rate ≤ 10%, as_of 2026-10-15. "The latest performance deck credits one creative…
Which version should we fund, where, and how much? … Use the available room in each approved market."

1. `runner.py` loads the row (input validated: duplicate IDs rejected), builds a case-bound, cutoff-aware
   `Store` and starts `decide()`.
2. The model chose its tools: `get_case_brief` → `get_candidates` → `get_ad_limits` → `get_ab_tests` →
   `check_plan`. `get_candidates` (code) pooled each client ad × scope from delivery-level reports visible at the
   cutoff and ranked the fundable pairs: ad_98 at $6.79 per order vs ad_97 at $11.88 in scope_655; ad_98 at
   $20.19 in scope_656; uninstall rates 7.91% and 6.25%; caps from scope room and ad limits (ad-limit_131: $65).
3. The model followed the suggested fill: ad_98 $65 in scope_655 and $35 in scope_656. It did not credit the
   "deck's" creative claim, because no completed comparison isolates it.
4. Guards: first answer had a 5-sentence rationale → `rationale_too_long` → one retry → clean.
5. `finalize()` (code) recomputed `unallocated_budget_usd` = $30, filled `decision_metrics_json` for every
   eligible pair, added provenance citations for records the model received.
6. Evaluator: code checks passed; Haiku judge graded it; the plan was in the 10-case dry run where Opus agreed
   with every verdict it re-checked.

## 2. Architecture and why

Option A (owner): a decider agent and a completely separate evaluator over shared deterministic tools.
- Decider: bounded tool loop (20 turns, 300k tokens per case), the model picks tools and when to stop.
- Code computes every number and enforces every hard rule ("model extracts, code decides"), because metrics,
  caps, dates and budgets must be exact and auditable.
- Evaluator separate so it does not grade its own reasoning: own prompt, no access to the decider's prompt or
  text, only the decider's tool calls and plan, plus its own read-only tool calls.
- Judge setup C (owner): Haiku judges all 500 cheaply, Opus audits every Haiku fail plus a stratified 30.

## 3. Who decided what

Owner: architecture A; model routing (Haiku dev, Sonnet final decider, Opus evaluator/audit); USD 100 cost cap;
dev/holdout/shadow split design approval; AI-safety additions X1–X5; every fix kept or reverted (A, A2, B, C,
F-S v2, creative fix A, I2, I3b); case_04 kept as label and documented; 6c pre-LLM gate skipped; judge setup C
and its audit options; Anthropic-only judge; egm-lite triage; per-case token budget; overnight runs.

Claude (recorded as minor decisions or rulings): module layout, naming, prompt wording, the holdout re-draw after
inspection, sealing and the holdout guard implementation, report formats, the injection check design, the
calibration write-up, function splitting, the dry-run case choice.

## 4. What the model decides vs what code enforces

Model: tool choice and order; reading the request's own rules and the brief; creative inspection (copy, images,
video frames with timestamps); departing from the suggested fill (only with a reason from a closed list);
interpreting completed comparisons; designing proposed tests and creative briefs; the rationale.

Code: pooled metrics and objective values, eligibility, caps and ad limits at the cutoff, secondary limit
(inclusive), ranked candidates and the suggested fill, budget reconciliation, test cost and fit, citation
existence and retrieval, metric values, deviation reasons checked against the data, fallback.

Likely question: "Isn't the code making the decision?" Answer: the code computes what is fundable and ranks it,
which the problem statement encourages (budget reconstruction, deterministic verification). The model still
reads rules no table holds (a request that redefines counting, a named booking order, a second ad in a scope),
departs from the suggestion in about 12 of 50 shadow plans with checked reasons, and owns comparisons, tests,
creative and the rationale. Before the ranked list existed, 5 of 6 allocation misses came from the model doing
the arithmetic itself.

Spend rules (one function, `allocation_errors` in calculators.py, used by the `check_plan` tool, the guards and
the evaluator's code checks):

| Rule | Source |
|---|---|
| Total allocated at most the request budget | `budget_usd` in the request |
| Each scope at most its spend cap | `max_spend_usd` in the case's scopes |
| Each ad in each scope at most the lower of the scope cap and any ad limit in effect at the cutoff | ad limits |
| Only the client's campaign ads, only in eligible scopes | scopes, `eligible = 1` |
| Proposed test cost compared with the budget left after the rollout | request test prices and fees |
| Each allocation 0 or more; no minimum spend | problem statement: leave unsupported spending unallocated |

The unallocated amount is computed by code, never by the model. Four final-run plans fund nothing, each with a
reason. Gaps: spending below a cap is not checked (case_404 held an ad to a superseded $67 limit instead of the
signed $87 and passed every code check; only the judge caught it), and the remaining-capacity field (18 of 792
ad limits, all with a dollar cap too) is shown to the model but not enforced.

## 5. Kept simple on purpose

Single decider agent (no planner/critic chain); one narrow handoff to a separate evaluator. No retrieval stack
(the data is structured SQLite, queried by case). No classifier training. No pre-LLM safety gate (owner skipped
6c; read-only tools and code-enforced limits contain the risk).

## 6. Failure modes and how they are handled

- Malformed or rule-breaking answer → guard feedback, ≤ 2 retries → keep the latest soft/style-only draft, else a
  flagged fallback that funds nothing and repeats no fabricated ID.
- Tool misuse (e.g. a JSON string instead of an array, found in the dry run) → error returned to the model, the
  case continues.
- Runaway loop → 20-turn and 300k-token caps.
- Spend → per-run `--max-usd` cap; quota/rate limits → backoff, then a clean stop; reruns resume from the
  checkpoint without re-sending finished cases.
- Prompt injection in briefs, copy or images → untrusted-data rule; planted note obeyed 0/27.
- Holdout leakage during development → sealing, aggregate-only holdout history, dev-only helpers, a guard hook.

## 7. Measured iterations and reverts (Haiku, then Sonnet; dev / holdout headline)

| Change | Result |
|---|---|
| Fix A: ranked candidates + suggested fill | dev 0.882 → 0.893, holdout 0.908 → 0.880 |
| Fix A2: code fills decision metrics + provenance | dev 0.971, holdout 0.983, allocations 27/27, 10/10 |
| Fix C: citation rules | tool-name citations 31 → 0; dev 0.960, holdout 0.980 |
| Fix B: closed list of departure reasons | dev 0.974, holdout 0.985, retries 13 → 2 |
| F-S v2 note (A/B 3+3 runs) | retry cases 9.0 → 6.3; kept by owner |
| Sonnet baseline | dev 0.969, holdout 0.958 |
| Creative fix A | dev 0.978, holdout 0.964, tests without creative 5 → 0 |
| I2 evidence fix | dev 0.994, holdout 0.971, evidence precision 0.916 → 0.970 |
| I3 rationale prompt | rationales doubled; holdout 0.952 → replaced |
| I3b capped rationale + style guard (current) | dev 0.983, holdout 0.968; rationale chars ~550 → ~370 |

Reverted or replaced: I3 (verbosity), the first F-S note (caused a dev regression), Opus as judge for all cases
(over the cap).

## 8. What was tested and what was not

Tested: deterministic code test-first (pytest, 250 tests: store, calculators, tools, guards, decider loop with a
scripted model, runner resume and interruption, writer, scorer, evaluator checks, audit, usage, injection,
sealing and the guard hook, secret scan); CI runs ruff, mypy, pytest and the eval-history check on every push.
LLM behaviour measured by the scorer on dev/holdout, the shadow set's label-free telemetry, the judge, and the
planted-injection check.

Not tested: multilingual injection; a pre-LLM gate; judge stability across reruns at scale; the decider on the 500
scored cases against labels (none exist; the evaluator is the check).

## 9. How correctness was measured

Scorer vs worked plans on 12 fields (allocations exact/overlap, unallocated, metric values and status,
meets_limit, comparison IDs, evidence recall/precision, creative refs, rationale facts) plus hallucination
counters by type and retries; holdout only in aggregate; shadow set for label-free robustness; evaluator verdicts
with code checks; judge calibrated on 103 broken plans (all caught).

## 10. Known limitations

See the README: no pre-LLM gate, closed list of departure reasons, case_04 ambiguity, judge "partial" inflation
and noise, superseded-rule mistakes (case_404, case_409), SDK default timeout.

## 11. Monitoring in production

Track per run: flagged and fallback rates, retries and violations by type (hallucination vs format), judge fail
rate and Opus agreement on a random sample, cost per case, cases hitting the turn or token cap. Alert on a rise in
any hallucination type or fallback rate; re-run the planted-injection check and the calibration set on every
prompt or model change.

## 12. Cost decisions

Model spike before choosing (Haiku $0.005, Sonnet $0.059, Opus $0.156 per case on early code). Haiku for
development runs, Sonnet only for the final decider, Haiku judge for all with an Opus audit instead of Opus for all
(~$65). Prompt caching and a compact judge evidence bundle (prompt ~65k → ~37k characters). Spend cap per run in
code; project cap USD 100.

## 13. Grading criteria → where they are met

| Criterion | Where |
|---|---|
| Agent with tools for brief, performance, creatives | `code/tools.py`, `code/media.py`, `code/decider.py` |
| Comparisons used / tests proposed with cost and timing | `get_ab_tests`, `calc_test_cost` in `code/tools.py`; rule 6 in `code/prompts.py` |
| Cutoff and eligibility respected | `code/store.py`, `code/calculators.py`, `code/guards.py` |
| Evaluator: evidence, reasoning, decision | `code/evaluation/checks.py`, `judge.py`, `audit.py`; `evaluation/evaluation.md` |
| Output contract | `code/schemas.py`, `code/writer.py`; `output.csv` |
| Usage and cost report | `code/evaluation/usage.py`; `evaluation/usage_report.md` |
| Reproducibility | `code/README.md`, resumable `code/runner.py` |

## 14. Final run (2026-12-12/13)

- Decider: Sonnet 5.5, code 396e323, 500/500 plans, 0 flagged, 0 fallbacks, 0 errors; 188 cases with a retry
  (195 rationale_too_long, 20 unsupported_reason, 1 schema), all recovered; $15.73, 17 minutes.
- output.csv: writer check and an independent contract check pass; 4 plans fund nothing, each reasoned.
- Resume: rerunning the same command made 0 API calls and rebuilt a byte-identical output.csv.
- Evaluator, first pass: Haiku 11 fails, Opus audit, final 178 pass / 313 partial / 9 fail. Five of the nine
  were "made-up engagement numbers". A free code scan of all 19 engagement plans found all 18 figures in the data:
  the judge's evidence summary dropped the delivery `interactions` and `video_starts` columns the decider sees.
  Talking point: the evaluator's own bug, caught by checking the checker in code.
- Fix test-first (judge.py, part of the judge config hash, so every verdict was redone): Haiku 177 pass / 310
  partial / 13 fail ($1.17); Opus audit of 13 fails + 30 random ($3.56): 4/13 fails confirmed, 2/30 false passes
  (95% interval 2–21%). Final: 195 pass, 299 partial, 6 fail. The five engagement cases are now partial.
- Six fails: case_67 and case_155 blame a funnel gap on returns; case_465 proposes a test that ignores a related
  ad's result; case_409 and case_404 follow superseded rules (wrong ad; $20 moved to a costlier ad); case_642.
- Judge noise, measured: 134/500 Haiku verdicts moved between pass and partial across the two passes.
- Cost: one pass $20.46 ($0.041 per request); both judging passes counted, $24.70, 3,117 calls, 31.4M tokens.
  Project spend about $62.
- Talking point, case_642: the request gives a pending audit's breakdown and a worst-case rule (≤ 2%, exactly
  met); the decider followed the request with a quoted reason, the evaluator's code check and Opus failed it.
  Shows the evaluator is strict and independent, and where the two disagree; owner decision whether to change
  either side.

