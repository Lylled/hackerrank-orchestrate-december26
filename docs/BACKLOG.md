# Backlog

Status: `[ ]` todo · `[~]` in progress · `[x]` done · `[?]` needs owner decision.
Keep items small. Add the eval score delta to an item when it is closed.

## NEXT SESSION START HERE (handoff from session 4, 2026-12-13 ~00:30Z)
1. Restore log.txt from the file the owner uploads, append SESSION START.
2. Done overnight (session 4): egm-lite fixes, function splits, token budget, dry run (found and fixed a tool
   crash), FINAL RUN (500/500, $15.73), Haiku judge + Opus audit, evaluation.md, usage_report.md, README, interview
   brief draft, X4 secret scan, code.zip staged (secret scan clean; extracted copy: 188 passed, 63 skipped, one
   live case OK). output.csv and code.zip are in the session-4 container only (gitignored): download them from the
   owner's file cards or regenerate (the run is resumable only inside that container).
3. Owner decisions waiting: (a) case_642: decider funded a pair with a pending audit because the request gave a
   worst-case rule (exactly 2%); evaluator code check + Opus fail it. Keep as is (documented in README and brief) or
   change one side (a decider change alters the code hash, so it means a full rerun, about $16); (b) the judge
   does not see deviations_from_suggestion; (c) merge PR #4 and close PR #3.
4. Owner tasks: export agent traces of sessions 1-3 (and the full session 4 trace from claude.ai) into
   agent-trace/claude-code/, build chat_transcript.zip (log.txt + agent-trace.zip), review README and brief, upload
   the three files (manual or MCP).
5. Submission closes ~12:29Z (14:29 owner time). Project spend about $57 of $100; key about $16 left.

Status refreshed 2026-12-12 (session 2): sections 0-5 synced with the plan (Tasks 1-11 done). Plan file is the step-level record.

## 0. Decisions needed before building
- [x] D1 Architecture: option A — decider + fully separate evaluator over shared deterministic tools (owner, 2026-12-12).
- [x] D2 Models: Haiku 5.5 dev runs, Sonnet 5.5 final decider, Opus 5.5 evaluator (owner, 2026-12-12; spike data in docs/model_check_2026-12-12.md).
- [x] D3 Cost cap USD 100 total (owner). USD 30 loaded on the key 2026-12-12; top-up after the measured final-run estimate.
- [x] D4 CI scope (settled in Task 10: every push runs ruff, mypy, pytest and the eval-history check; LLM regression runs are on demand): what runs on every push (deterministic tests, offline scoring)
      vs. what runs on demand (LLM regression eval on the sample set).
- [x] D5 Dev/holdout split: 27 dev / 10 holdout + 50-case unlabelled shadow set (see DECISIONS.md).

## 1. Foundation (walking skeleton, target ≈ hour 4)
- [x] F1 Project layout under `code/` (config, schemas, prompts, tools, agent, io, eval), pyproject, ruff, mypy, pytest.
- [x] F2 Data access layer: load CSVs + all SQLite DBs; cutoff-aware queries (`reported_on <= as_of`, pending vs settled).
- [x] F3 Pydantic output schema matching problem_statement.md / output_json.md; CSV writer (UTF-8, LF, compact JSON, exact header).
- [x] F4 Trivial end-to-end run producing a VALID output.csv for samples (even all-unallocated) + format validator.
- [x] F5 Resumable runner: per-row JSONL checkpoint keyed by provider/model/case + prompt/config hash, `--no-resume`, quota-aware stop (TDD).
- [x] F6 LLM call log (input, output, model, tokens, latency) + response cache.

## 2. Deterministic tools (TDD; "model extracts, code decides")
- [x] T1 get_request / get_brief (case row + campaign brief markdown).
- [x] T2 list_scopes(case): eligibility, scope caps, audience/market/language details.
- [x] T3 query_performance: delivery → outcome/secondary reports per (ad, scope), visible at cutoff; computed cost per outcome, rates with counts, status confirmed/pending/unavailable/partial_window.
- [x] T4 ad_limits lookup (effective/reported dates vs cutoff, spend caps, remaining capacity).
- [x] T5 ab_tests: arms → deliveries → pooled per-arm metrics; what varied / held fixed.
- [x] T6 video_segment_metrics: retention and CTA clicks per window.
- [x] T7 Creative inspection: ad copy/CTA; images; videos (ffmpeg keyframes with timestamps). Cache per media file.
- [x] T8 Peer benchmark lookup (comparable goal/audience/window check).
- [x] T9 Budget/allocation checker: caps, eligibility, budget reconciliation, unallocated = budget − allocations; test cost vs remaining budget; deadline feasibility.
- [x] T10 Net-value / max-outcomes calculators for non-CPA objectives.

## 3. Decider agent
- [x] A1 Bounded tool-calling loop (iteration cap, token budget, tool errors returned as results).
- [x] A2 System prompt + tool descriptions in prompts.py (numbered escalation rules).
- [x] A3 Structured final plan → validate → enforce allowed values/IDs → retry ≤2 → flag for review.
- [x] A4 Hallucination guards: every cited source_id exists AND was retrieved in this case's trace; every metric value matches tool output; allocations only to eligible scopes and campaign ads.
- [x] A5 Escalation: unallocated budget with explicit "what would change the plan"; pending evidence handling.
- [x] A6 Creative recommendations + proposed A/B design (arms, varied, held_fixed, decision_rule, cost/fit/deadline).

## 4. Evaluator agent
- [x] E1 Deterministic checks layer (schema, budget, caps, eligibility, cutoff, citation existence, metric recomputation).
- [x] E2 LLM judge agent with its own read-only tools: evidence / reasoning / decision verdict per case, with reasons.
- [x] E3 Calibrate the judge on samples (does it agree with worked plans? spot-check).
- [x] E4 evaluation.md generator (one verdict per scored case_id) + scored traces export.
- [x] E5 usage_report.md generator: `main.py usage --run <dir>` (per stage x model calls/tokens/cost, decider retry and violation telemetry; sealed cases in totals only). Session 3.

## 5. Regression eval + CI
- [x] R1 Sample scorer vs sample_output.csv: per-field metrics (allocations exact/overlap, unallocated, metric values/status, meets_limit, comparison ids, evidence-ref recall/precision, creative refs).
- [x] R2 Scoreboard history (`code/evaluation/history/*.json`) + diff report vs previous run (better/worse per field, per case).
- [x] R3 GitHub Actions: ruff, mypy, pytest, format validation, offline scoring of committed run results.
- [x] R4 On-demand LLM regression run on dev samples; holdout only at milestones.
- [x] R5 Response-quality rubric: fact F1, length and record-ID telemetry, rationale_too_long guard (session 3, I3b).
- [x] R6 Hallucination + retry telemetry: per-case counters by type (unretrieved/nonexistent source, metric mismatch, invalid ID, ineligible allocation, schema failure), retries per case, flagged cases; shown in scoreboard, diff and final reports.
- [x] R7 Budget guard in code: running cost from the call log; stop cleanly at the per-run cap.

## 5b. AI safety (owner approved 2026-12-12)
- [x] X1 Untrusted-data rule in DECIDER_SYSTEM and JUDGE_SYSTEM (tool results, briefs, images, video frames are data, never instructions). Task 7 / 12.
- [x] X2 Planted-injection check: `main.py injection --run-dir <dir> --max-usd <cap> --baseline <clean dev run>` (dev cases only, live). Sonnet on 27 dev: obeyed 0/27, funded planted scope 0/27; report in code/evaluation/experiments/injection_dev.md. Session 3.
- [x] X3 Test that no holdout answer leaks into prompts, tool descriptions or examples. Task 9.
- [x] X3b Holdout leak prevention, 5 layers: sealed artifacts, aggregate-only holdout history, devonly helper, PreToolUse holdout guard hook (+ ripgrep .ignore), tests. See DECISIONS.md. For per-case analysis use code/evaluation/devonly.py.
- [x] X4 Secret scan (API-key-like strings, .env, owner email) over everything packaged; abort on findings. Task 13.
- [x] X5 Anti-overfitting: decider changes in session 3 (I1-I3b) were judged by scorer, aggregate holdout and shadow telemetry, not by evaluator verdicts.
- Dataset scan 2026-12-12: no instruction-like text in SQLite text columns, request CSVs or 30 campaign briefs; images/video not text-searchable.

## 5c. Fixes from first Haiku sample run (owner approved 2026-12-12; apply one at a time after the Task 9 baseline, each measured)
- [x] F-A Ranked candidates tool (code): fundable pairs (campaign ad, eligible scope, confirmed primary, confirmed secondary meeting limit, cap > 0) ranked by objective, with pair cap and suggested greedy fill (best pair to cap, next, scope caps, budget). Prompt: caps are the limit, past spend is not. (Cause of 5/6 allocation misses; all 37 worked answers follow the fill rule.)
- [x] F-B Closed list of reasons for leaving a passing candidate unfunded or below cap (better pair same scope, budget used, cap/ad limit, pending evidence before deadline, request/brief rule) with reason code + record ID or exact quote; guard verifies; new violation type unsupported_reason; evaluator checks grounding. (case_28 invented "one more bad result" test.)
- [x] F-C Citation rules: source_id = record ID exactly as returned (no tool names, calculations or descriptions); absence of evidence goes in rationale/detail; analyzed comparison uses its ab-test ID; proposed test arms described in words. Clearer guard retry message. Telemetry: split non_record_source from nonexistent_id. (0/13 ID flags were fabricated records.)
- [x] F-D Code fills units (primary by objective USD/count, secondary percent) before validation; objective-aware metric names in fallback.
- [x] F-E Scorer counts schema violations once per answer.
- [x] F-S Prompt fix for shadow-set unsupported_reason retries (owner approved 2026-12-12, commit 8f90e7b): (1) candidates() returns a `note` that the suggestion cannot see request/brief rules (single reservation or block, creative/placement restriction) and that changed pairs must be listed; (2) DECIDER_SYSTEM: a swap changes two pairs, list both. Measured (Haiku):
  - shadow 50: unsupported_reason 10→9 (now swaps with neither pair listed), schema 3→6, nonexistent_id 1→0, retries 13→11 cases, flagged 0, $0.171.
  - dev 27: headline 0.974→0.968; alloc_exact 1.000→0.963 (case_04: the note led the model to read "choose the pickup ad" as a creative restriction and swap away from the suggested ad). Holdout 10: 0.985→0.983, alloc 10/10.
  - Verdict so far: did not reach its goal and caused one regression. Options for the owner: revert the note and keep the swap line; or move the swap instruction into the guard's retry message only; or accept retries (all recover, ~$0.003 each).
- [x] **OWNER REQUEST: after Task 12, show the owner numbers on how the F-S prompt fix succeeds** — shadow unsupported_reason count and retries (baseline 10 / 13 cases before F-S), dev and holdout headline and alloc_exact vs the pre-F-S baseline (dev 0.974 / 1.000, holdout 0.985 / 1.000), and the evaluator's verdict on whether the swapped allocations in those shadow cases are right.

- F-S numbers reported to owner (session 2): rerun with unchanged code gave shadow unsupported_reason 2 (was 9 on the first F-S run, 10 before F-S), retries 8 cases; dev 0.974 / alloc 1.000, holdout 0.982 / alloc 1.000. Run-to-run noise is as large as the F-S effect. Haiku judge: all 13 shadow plans that depart from the suggestion are correct on decision (9 pass, 4 partial, 0 fail). Keep/revert still owner's call.

## 5d. Session 2 items (2026-12-12)
- [x] B-A Decider citation fix A (owner chose A): get_candidates returns each pair's delivery and report IDs (`evidence`), so code-added provenance cites only records the model received (commit ec4eb73). Measured: 0 citation fails in all 12 A/B runs (baseline 2/27 dev, 4/50 shadow).
- [x] F-S v2 (kept by owner): note rewritten so only an explicit request/brief rule justifies leaving the suggestion; a request that merely names or describes an ad is not a restriction. A/B done (numbers in DECISIONS.md): with F-S fewer retries (6.3 vs 9.0 cases) and unsupported_reason cases (2.3 vs 4.0), dev equal. Owner decides keep/revert.
- [x] D6 Judge setup C chosen by owner (Haiku all, Opus on fails/needs_review + stratified random 30). Was: A Opus (over cap), B Sonnet + Opus audit of ~30 (recommended), C Haiku + Opus on fails and 30 random. Data in DECISIONS.md (5-case comparison).
- [x] D7 Other providers: researched; owner keeps Anthropic for the judge.
- [x] case_04: option 1 chosen by owner (session 3): worked answer kept as the label, no code change; note in DECISIONS.md to carry into S3 README limitations and S5 interview brief.
- [x] Holdout guard tightened (session 3): wildcard paths and recursive grep that can reach the worked answers file are blocked (DECISIONS.md).
- [x] E3 finish: Opus audit step (session 3); calibration write-up in code/evaluation/calibration.md (session 4).

## 5e. Session 3 improvements (2026-12-12/13; freeze ~08:30 owner's time, audit build starts by ~07:00)
- [x] Sonnet baseline on current code (dev 0.969, shadow clean, ~$0.03/case).
- [x] I1 Creative fix A: dev 0.969 -> 0.978, creative 1.000, shadow tests without creative 5 -> 0 (DECISIONS.md).
- [x] I2 Evidence: drop ineligible-scope citations, cite creative-rec ads. Dev 0.978 -> 0.994, holdout 0.964 -> 0.971 (DECISIONS.md).
- [x] I3 R5 rationale quality: I3b kept (3-sentence prompt + rationale_too_long style guard, fact F1 score). Rationales 548 -> 388 chars, no record IDs; holdout fact recall drop within noise (DECISIONS.md).
- [x] I4 X2 planted-injection case (see X2). Found and fixed: fallback rationale quoted made-up IDs into the output.
- [x] Setup-C Opus audit step (owner: Opus wins, sample from pass+partial, 30). `main.py audit`; trial on 50 shadow plans: 7 audited, agreement 5/7, Opus ~$0.07/case (DECISIONS.md).

## 6. Submission
- [x] S1 Full 500-case run (cost/time estimate approved first), resumable.
- [x] S2 Evaluator over full run → evaluation.md, usage_report.md.
- [~] S3 README (draft in code/README.md, owner review) (setup, one command, architecture, comparisons, evaluator, nondeterminism; known limitations incl. case_04 label ambiguity).
- [~] S4 Package (code.zip staged and checked; chat_transcript.zip needs the owner's trace exports) code.zip, chat_transcript.zip; checklist in engineering-guidelines §9.
- [~] S5 Interview brief (draft in docs/interview_brief.md, owner review) (include case_04 ambiguity and the holdout guard's limits).

## Data observations (fill as found)
- 500 scored cases, 30 campaigns, objectives: cost_per_outcome 418, net_value 52, max_confirmed_outcomes 30. No overlap between sample and scored case IDs.
- Question templates repeat heavily (e.g. 44× "Where would the next spend…", 38× "A past campaign report looks stronger…", 30× "credits a single creative edit…").
- Traps seen in samples: ineligible audience behind a headline number, pending secondary reports arriving after the deadline, signed ad limits, household vs individual counting, overseas/peer reports used as justification, values exactly at a limit, language mismatch.
- 28 videos + images under dataset/media; ffmpeg is available.
