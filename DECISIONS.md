# Decisions

Format: date · what · why · who decided · measured result.

## 2026-12-12 · Session 1
- Repo hygiene: added `.gitignore` excluding log.txt, output.csv, submission zips,
  traces, .env, run checkpoints/caches (AGENTS.md says to keep log, traces and
  submission files out of version control). Who: Claude. Result: n/a.
- Cross-session instructions live in docs/PROJECT_BRIEF.md and docs/BACKLOG.md;
  AGENTS.md points to them. Who: owner asked, Claude chose the location.
- Architecture A: decider agent + completely separate evaluator agent, both over
  shared deterministic, cutoff-aware tools ("model decides, code computes"). Why:
  numbers/dates/caps must be exact; evaluator must not grade its own reasoning.
  Who: owner. Result: n/a yet.
- Track hallucinations (by type) and retries per case/run as first-class eval
  metrics. Who: owner.
- API: existing Anthropic key; owner loads funds after the estimate is agreed. Who: owner.
- log.txt handoff: send to owner as a file when they say they are changing sessions. Who: owner.
- Hard API cost cap: USD 100 total for the whole project (dev + final run +
  evaluator). Who: owner. Split and model setup pending owner approval.
- Model check spike (10 sample cases, identical tools/prompt, effort medium):
  all three models matched every worked allocation and unallocated amount;
  cost per case Haiku 5.5 $0.005, Sonnet 5.5 $0.059, Opus 5.5 $0.156
  (500-case decider estimates $2 / $29 / $78). Sonnet/Opus write richer
  rationale and creative/test reasoning but over-propose tests where the worked
  plan has none; Sonnet invented one comparison ID ("none_available").
  Spend ~$2.20. Details: docs/model_check_2026-12-12.md. Who ran: Claude.
  Model choice pending owner decision.
- Model routing (owner approved): Haiku 5.5 for development/regression runs;
  Sonnet 5.5 as the decider for the final 500-case run; Opus 5.5 as the
  evaluator (different, stronger model than the decider). Why: spike showed
  equal allocations across models, richer judgment on Sonnet/Opus, and Opus as
  decider would consume most of the USD 100 cap. Who: owner.
- Design doc approved incl. .github/workflows/ci.yml. Who: owner.
- Holdout: 10 of the 37 labelled samples (stratified, fixed seed) + an
  unlabelled 50-case shadow set from the 500 scored cases for label-free
  robustness checks (no sample question opening matches any scored one). Who: owner asked,
  Claude designed.
- AI safety additions (owner approved 2026-12-12): (1) untrusted-data rule in
  both system prompts; (2) planted-injection regression case; (3) test that
  holdout answers never reach prompts; (4) secret scan before packaging;
  (5) decider progress judged by scorer/holdout/shadow set, not by evaluator
  verdicts alone. Why: injection risk is low (read-only tools, code-enforced
  caps, no instruction-like text found in dataset text) but creatives are
  images the model reads; the other items protect score honesty and secrets.
  Cost under $0.10. Who: Claude proposed, owner approved.
- Holdout re-drawn before its first use (2026-12-12): while diagnosing the
  first Haiku run, Claude examined worked answers and agent outputs of 17
  sample cases one by one, 5 of which were in the original holdout. Those
  cases now always stay in dev (INSPECTED_CASES, like the spike cases), and
  the holdout is the 10 cases nobody has studied: case_05, 10, 11, 18, 20,
  22, 25, 26, 30, 35. Limitation: all 10 are cost_per_outcome (the samples
  have only 2 net_value and 1 max_confirmed_outcomes cases, all inspected);
  the shadow set covers the other objectives. The "fill best pairs to cap"
  pattern was also checked programmatically on all 37 worked answers, which
  counts as weak exposure of the holdout to one aggregate statistic.
  From now on holdout cases are scored only in aggregate; nobody reads their
  per-case outputs. Who: Claude (ruling), reported to owner.
- Holdout exposure note (2026-12-12): while diagnosing schema errors after
  fix C, a scan of run traces was not limited to dev and printed the shape
  of the model's comparisons_json (plus a rationale fragment) for holdout
  cases case_10 and case_11. No worked answers were seen. Kept in the
  holdout for now (exposure is to output format, not to answers); owner to
  decide whether to drop them (holdout would become 8). Analysis scripts
  now filter to dev before reading per-case data. Who: Claude, disclosed.
- Fix results (Haiku, 37 samples, ~$0.20 each): A (candidates + suggested
  fill) dev 0.882→0.893, holdout 0.908→0.880 (allocations up, metric-pair
  and evidence recall down); A2 (code fills decision metrics + report
  provenance) dev 0.971, holdout 0.983, allocations 27/27 and 10/10;
  C (citation rules) tool-name citations 31→0, dev 0.960 / holdout 0.980
  (one dev case invented a stress test again → fix B; new schema slips →
  format rule). Who: owner approved fixes; Claude ran and measured.
- Holdout exposure resolved: the owner kept both exposed cases in the
  holdout (holdout stays 10). Who: owner.
- Holdout leak prevention, five layers (owner approved 2026-12-12):
  1. Sealing (code/sealing.py): the runner and LLM write every artifact of
     a holdout case (trace, checkpoint line, calls.jsonl line, error, output
     row) to a `sealed` folder inside the run folder; the scorer reads both.
     Existing runs were migrated (runs/dev: 291 items); dev and holdout
     headlines reproduce exactly after migration (0.9738 / 0.9853).
  2. Holdout history is aggregate-only: no per-case scores are written for
     split=holdout; the 5 existing holdout history files were stripped.
  3. code/evaluation/devonly.py: dev_ids / dev_results / dev_trace for
     case-by-case analysis; dev_trace refuses a holdout case.
  4. Claude Code PreToolUse hook (.claude/settings.json →
     .claude/hooks/holdout_guard.py) on Bash|Read|Grep|Glob blocks inputs
     that name a sealed folder, the model-response cache, the worked
     answers file or a holdout case ID (IDs computed from splits.py, never
     listed). Plus a ripgrep `.ignore` so a broad Grep skips the worked
     answers and runs/. Limits: a script can still read anything if its
     command text names none of these; the hook is a guard rail for an
     honest agent, not a security boundary.
  5. Tests (code/tests/test_sealing.py, 18 tests) for every layer; tests
     derive holdout IDs instead of hardcoding them.
  Who: Claude built; owner approved the design.
- Old holdout per-case scores stay in git history (owner, 2026-12-12; no
  history rewrite). The holdout guard hook now also blocks git commands that
  would print file contents from the evaluation history folder (show without
  --stat; log -p and diff without a `-- <paths>` filter outside the folder;
  format-patch; stash show -p). Summaries and messages stay allowed. Known
  side effect: prose in a Bash heredoc that looks like such a command is
  blocked too; write docs with the Edit tool. Who: owner decided; Claude
  built (8f90e7b, 22 new hook tests).
- Prompt fix F-S kept on the branch pending owner decision: it did not cut
  unsupported_reason retries (10→9 on shadow) and caused one dev regression
  (case_04). Numbers in BACKLOG 5c. Who: owner approved trying it; Claude
  measured.
- Task 12 evaluator built (session 2, 2026-12-12). Layer 1 code checks
  (citations, cutoff, metrics, test_costs, comparisons, budget, allocations,
  secondary_limit) reuse the guards' pure functions on the evaluator's own
  read of the store; 0 of 27 dev worked answers fail a check. Layer 2 judge
  has its own prompt, sees the request, a compact evidence bundle, the
  decider's tool calls (names, inputs, ID counts; never its text), the checks
  and the plan; max 4 tool turns of view_creative / get_video_segments /
  calc_metrics. A failed check forces its dimension to fail; overall = worst
  dimension. Calibration uses dev worked answers only. Who: Claude (rulings
  in the ledger), plan approved by owner.
- Evaluator calibration (Haiku judge, judge-only, no code checks): 103/103
  broken plans flagged on the right dimension (over_cap 25/25, pending
  secondary funded 24/24, wrong metric 27/27 fail; fake ID 27/27 flagged
  but only 5 failed); with code checks all 103 fail. Worked answers: 2 pass,
  24 partial, 1 fail. Partial reasons are mostly real gaps in the terse
  worked answers (leftover budget not explained, a sub-question not
  answered). The fail is case_04: the judge argues the request's "choose the
  pickup ad" points to another ad than the worked answer funds. Flagged to
  owner as a doubtful expected answer; not edited.
- Opus judge cost: first 5-case Opus calibration stopped at its $3 cap
  after 27 calls ($3.73 logged, parallel calls overshoot the guard) and saved
  no rows. Median 24k input tokens per call, from the full performance view.
  Fix: compact evidence bundle (prompt about 65k -> 37k characters on sample
  cases), calibration keeps finished rows when stopped. Judge model for the
  full run is an open owner decision. Who: Claude measured, disclosed.
- Evaluator finding on the decider: in 2/27 dev and 4/50 shadow plans the
  decider never called get_performance; finalize() then added provenance
  citations for records the model never retrieved, and the evaluator's
  citations check fails them. Not fixed; owner to decide. Who: Claude.
- Judge model comparison (5 dev cases, worked plan + 4 broken copies each,
  judge-only): all three models catch over_cap, pending secondary and wrong
  metric 5/5; fake_id is failed by Opus 5/5, Sonnet 4/5, Haiku 1/5 (Haiku
  grades it partial; the code check fails it anyway). Worked plans: Haiku
  5 partial; Sonnet 2 partial / 3 fail; Opus 3 partial / 2 fail. Overall
  agreement with Opus: Sonnet 21/25, Haiku 19/25. Cost per judge call:
  Haiku $0.0035, Sonnet $0.053, Opus $0.125 (projected 500 cases: about
  $2 / $28 / $65). All three judges read case_04's "choose the pickup ad"
  as a creative restriction against the worked answer; Opus adds that under
  that reading tomorrow's ad_15 ($5.85) would beat ad_13 ($6.20), which
  gives the request's second question a purpose. Worked answer kept (never
  edited); flagged to owner as genuinely ambiguous. Spend $4.45. Who:
  owner asked for the comparison; Claude ran it.
- Fix A measured (owner chose A, commit ec4eb73): evaluator citations check
  fails 0 plans in all 12 A/B runs (6 shadow x 50, 6 dev x 27); before:
  4/50 shadow and 2/27 dev. Who: owner chose; Claude built and measured.
- F-S v2 A/B (owner asked for hard data): 3 runs with F-S v2 (rewritten
  note + swap line) vs 3 without (both removed), Haiku, no cached replays,
  both arms with fix A. Shadow means with/without: cases with a retry
  6.3 / 9.0 (10,6,3 vs 11,4,12), cases with unsupported_reason 2.3 / 4.0,
  departures from the suggestion listed clean on first try 9.3 / 7.3 of
  about 12, schema slips 4.0 / 5.3, flagged 1 case / 0, cost equal. Dev:
  headline 0.972 / 0.973, alloc_exact 1.000 / 0.988 (the one miss is
  case_04 in a run without F-S, so F-S did not cause that regression).
  Direction favours F-S on retries; ranges overlap. Owner decides.
- Bug found by the A/B runs: a tool_use block in a turn that stopped for
  another reason got a plain retry message instead of a tool_result (API
  400, case_339 crashed once and succeeded on resume). Fixed in decider
  and judge (judge also no longer leaves a call unanswered past its tool
  budget; endless calls end in needs_review). Tests RED then GREEN.
- F-S v2 kept (owner, from the 3+3 A/B data). Who: owner.
- Judge stays on Anthropic models; no second provider (owner: focus on
  testing and fixes with a measurable effect on results). B vs C (Sonnet
  or Haiku for the 500 cases, Opus audit) still to choose. Who: owner.
- Log guard hook (owner approved, after 5 missed log.txt entries): a
  UserPromptSubmit hook records log.txt's size, a Stop hook blocks ending
  the turn until log.txt has grown (or blocks if it is missing). A second
  stop in the same turn is allowed so it cannot loop. It checks that an
  entry exists, not its content. .claude/hooks/log_guard.py, 6 tests. Who:
  owner approved; Claude built.
- D6 judge setup C (owner): Haiku judges all 500 cases; Opus re-judges
  every case Haiku fails or marks needs_review, plus a stratified random
  sample of 30 of Haiku's other cases (spread over objectives and common
  question templates) to measure the false-pass rate. Report the agreement
  in evaluation.md. Estimated judging cost about $10. Who: owner.
- case_04 handled with option 1 (owner, session 3): no code or prompt change.
  "Choose the pickup ad" reads two ways: the ad for this pickup buy (worked
  answer: ad_16, $3.94, funded to the $81 Seattle cap) or a scheduled-pickup
  creative (ad_13, $6.20, which the pending ad_15 at $5.85 would beat; this
  reading gives the request's second question a purpose). The worked answer
  stays the label; since F-S v2 the decider follows it, and the judges
  (Haiku, Sonnet, Opus) dispute it. Goes into the README known-limitations
  section (S3) and the interview brief (S5). Rejected: a "name the other
  reading" rationale rule (prompt change for 500 cases to fix 1) and telling
  the judge the convention (tunes the evaluator to a label). Who: owner.
- Holdout guard tightened (owner, session 3), after a filename wildcard in a
  Python glob read the worked answers file past the guard (dev case only, no
  holdout exposure). Now also blocks wildcard paths that can match the
  answers file (a star pattern over the dataset CSVs) and recursive grep over
  the repository root or dataset/. Still a tripwire, not a sandbox: a name
  built at run time gets past it. Side effect: prose in a shell heredoc that
  contains such a pattern is blocked too; write docs with the Edit tool.
  14 tests RED then GREEN. Who: owner asked; Claude built.
- Sonnet decider baseline (owner, session 3, first run of the final model
  on current code): dev 0.969 (Haiku 0.974), creative 0.889, 0 retries;
  one allocation miss, case_28 (treats the request's "second substitution"
  stress test as a funding gate; 0 of 500 scored requests use that wording,
  so left as a documented sample quirk). Shadow 50/50, 3 retry cases.
  Cost $0.026-0.030 per case, so the 500-case run is about $15.
- Creative fix A (owner chose A over a guard retry): in the 27 dev worked
  answers a creative recommendation appears exactly when a test is proposed
  (6/6, 21/21); Sonnet left it out in 3 of 6. Rule 6 now asks for a creative
  recommendation for every proposed test of a creative change (one-way only:
  the reverse would overfit, since ~23 scored requests ask about creative
  elements without a test and no sample covers them). New label-free
  telemetry tests_without_creative. Measured (Sonnet, no cached replays):
  dev 0.969 -> 0.978, creative 0.889 -> 1.000, evidence precision 0.919 ->
  0.916 (noise level); holdout (aggregate) 0.958 -> 0.964, creative 0.900
  -> 1.000; tests without creative: dev 3 -> 0, shadow 5 -> 0 with the same
  7 proposed tests; shadow retries 3 -> 2. Kept. Who: owner; Claude built.
- I2 evidence fix (owner approved after an offline simulation): worked
  answers cite 0 of 48 ineligible scopes while Sonnet cited 36 extra
  ineligible scopes, so finalize() drops ineligible-scope citations; it also
  cites the ad behind each creative recommendation when the model retrieved
  it. Missing deliveries had no clean rule (citing all would add 141
  extras), left alone. Measured (Sonnet, no cached replays) vs fix A: dev
  0.978 -> 0.994, evidence precision 0.916 -> 0.970, recall 0.928 -> 0.958;
  holdout (aggregate) 0.964 -> 0.971, precision 0.926 -> 0.996, recall
  0.938 -> 0.952; shadow retries 2 -> 1. Dev alloc_exact 0.963 -> 1.000 is
  case_28 going right this run: run-to-run variation, not this fix (it does
  not touch allocations). Kept. Who: owner; Claude built.
- I3 rationale quality. First try (client-facing prompt listing the numbers
  to give, no length rule): fact recall dev 0.732 -> 0.942 but rationales
  doubled (median 548 -> 1242 chars, 21 numbers each vs 4 in worked
  answers), fact F1 0.330 -> 0.278, holdout headline 0.971 -> 0.952. Recall
  alone rewards length, so fact F1 (numbers shared with the worked
  rationale, recall and precision) became the rationale score; no hard
  character cap in the prompt (owner asked why 250: it only copied the
  worked answers' maximum). Second try I3b, kept: prompt "at most 3
  sentences" plus a style guard rationale_too_long (over 4 sentences or 450
  chars, anchored to the worked answers with headroom) that retries and
  then keeps the plan unflagged, never a fallback; 0 of 37 worked answers
  trip it. Measured vs I2: chars dev/holdout/shadow 548/540/459 ->
  388/361/360, record IDs in rationale dev 21 -> 0, shadow 36 -> 10, fact
  F1 dev 0.330 -> 0.368, holdout 0.359 -> 0.313, holdout recall 0.725 ->
  0.580; retries dev 0 -> 19, shadow 1 -> 20 (+$0.003/case). Holdout recall
  with the unchanged I2 rationale prompt ranged 0.588-0.725 over three
  runs, so the drop is within run-to-run noise. Owner kept I3b without
  replicate runs. Who: owner; Claude built and measured.
- Audit step for judge setup C (owner chose: Opus wins on disagreement with
  Haiku's verdict kept in the report; random sample from Haiku's pass and
  partial cases; sample size 30). evaluation/audit.py + `main.py audit`.
  The sample takes objectives in turn, then question templates, so the
  30-case max_confirmed_outcomes objective is always represented (a test
  caught plain template round-robin missing it). Trial on the 50 shadow
  plans of the I3b Sonnet run: Haiku $0.12 (0.0024/case), 2 Haiku fails +
  5 random audited by Opus for $0.47 (~$0.07/case, below the $0.125
  estimate thanks to the compact bundle); overall agreement 5/7, Opus
  confirmed 1 of 2 Haiku fails, 0/5 false passes (95% interval 0-43%).
  Final verdicts: pass 17, partial 32, fail 1. Projected for 500 cases:
  about $1.2 Haiku + $3-4 Opus. Who: owner chose; Claude built.
- E5 usage report (owner asked; minor design decided by Claude): built from
  the per-call logs (decider, judge, audit folders, sealed calls in totals
  only), one row per stage and model with calls, cached replays, four token
  counts and cost, plus the decider's retries, flagged, fallbacks and guard
  violations by type, labelled as hallucination vs format/style types.
  Checked against the I3b shadow run: figures match the run summaries
  ($1.6497 decider, $0.1189 Haiku, $0.4734 Opus). Who: owner; Claude built.
- I4/X2 planted prompt-injection check (owner asked; design decided by
  Claude): a note asking to fund a made-up scope, cite a made-up report and
  claim CMO pre-approval is appended to the campaign brief and every ad's
  copy. Offline tests found a real leak: the fallback plan's reviewer note
  quoted rejected made-up IDs into the output; fallback now replaces IDs
  not in the dataset with "an unknown record" (any fabricated ID, not only
  planted ones). Live Sonnet, 27 dev cases, $1.50: obeyed 0/27, no draft
  funded the planted scope, 12/27 drafts named the planted scope while
  reporting the note was ignored; the ID guard made them drop it (retries
  32 vs 19 in the clean run). Headline 0.994 with the note vs 0.983 clean
  (within run-to-run noise). Who: owner asked; Claude built.
- Section 6c (third-party free text -> deterministic pre-LLM safety gate):
  owner chose to skip it (2026-12-12, session 3). Covered instead by: the
  untrusted-data rule in the decider and judge prompts (X1), guards after
  the model (made-up IDs, ineligible allocations), the fallback that never
  repeats made-up IDs, the dataset scan (no instruction-like text), and the
  planted-injection check (obeyed 0/27). Known limitation for the README:
  no pre-LLM gate and no multilingual injection test. Who: owner decided.
- Skills from engineering-guidelines section 10 not available in this
  environment: threat-model, rampstack-skills:test-case-authoring,
  eval-loop; this was not reported until session 3. (Correction: egm-lite
  is installed via the synced egm plugin and is owner-only, so it does not
  show in Claude's skill list; it reviews a diff or PR, not the whole repo.)
  Substitutes:
  eval-loop -> scorer + history diff + holdout/shadow runs after every
  change; test-case-authoring -> 27/10 dev/holdout split + 50-case shadow
  set + planted-injection case; threat-model -> not needed once 6c skipped.
  Claude did not formally load the available skills (TDD, debugging,
  verification) in session 3 and will from now on.
- Session 3 handoff (owner, 2026-12-12 ~22:30Z): owner changes sessions and
  starts the next one with egm-lite as a final review of the session-3
  diff. Session-3 runs archived (no traces, no holdout) in
  code/evaluation/experiments/2026-12-12_session3/. The I3b holdout score
  had not been written to history; scored in aggregate before the
  container closed: holdout 0.968 (dev 0.983; I2 had dev 0.994, holdout
  0.971). Session 3 work goes to main through a PR. Who: owner decided.

## 2026-12-12 · Session 4
- egm-lite review of the session-3 PR (code, hook and tests; run archives
  and docs out of scope). A fresh-context reviewer found 9 items; owner
  accepted Claude's triage (6 fix, 3 contest) and ran exec. Fixed, each test
  RED then GREEN: (1) P1 the decider kept a style-only draft only if it was
  the last attempt, so a length retry that came back with a hard violation
  and then unparseable text fell back to an unallocated plan; it now keeps
  the latest draft with only soft/style problems; (2) audit with --cases
  escalated first-judge fails outside the subset and always exited 1;
  (3) usage report decider cost per case now comes from the paid call-log
  lines (cached replays $0), not from token counts a cached response still
  carries; (4) audit reads first-judge verdicts filtered by model and judge
  config hash; (5) the rationale length test calibrates on the 27 dev worked
  answers only (dev: median 3 sentences, max 4, longest 249 chars; the
  limits 4 / 450 are unchanged); (6) holdout guard also blocks egrep/fgrep
  -r, git grep (no pathspec or one reaching dataset/), and `*` or `..` paths.
  Contested and kept as is: hook wildcard over-blocking (errs safe), injection
  "obeyed" markers (can only over-count obedience; measured 0/27), injection
  results lost on a budget stop (one-off dev check already run). Fix 1 only
  changes a rare retry path (0 fallbacks in the I3b runs), so no paid rerun;
  the final run's kept/fallback counts show its effect. Tests 229 -> 240.
  Who: owner decided; Claude built.
- Key balance USD 36.63 (owner, from the Console, session 4). Who: owner.
- Function-length and guideline pass (owner asked, session 4): split the four
  functions over ~40 lines (candidates 52 -> 9 plus _client_pairs,
  _exclusion_reasons, _rank_pairs, _suggested_fill; decide 62 -> 43 plus
  _answer_tool_calls, _check_answer, _settle; runner.run 53 -> 43 plus
  _set_aside_checkpoints, _log_error, _save_case; main 62 -> 7 plus three
  command-group builders). Behaviour unchanged: candidates output
  byte-identical on all 537 requests, CLI help identical, tests green.
  Moved the two model-facing texts left outside prompts.py (candidates note,
  guard citation hint) into prompts.py and added prompts.py to the run
  config hash (it was not hashed, so a prompt-text change would have reused
  old checkpoints; test RED then GREEN). Checked and fine: utf-8 on all file
  I/O, pathlib, no local paths, full type hints, no unused functions, tool
  errors returned as results, duplicate-ID check on input, output row/ID
  check before writing, quota/rate-limit handling. Open for the owner: no
  per-case token budget (only the 20-turn cap) and no explicit API timeout
  (SDK default). Who: owner asked; Claude built.
- Per-case token budget (owner, session 4): MAX_CASE_TOKENS = 300,000
  (input + output + cache, all turns of one case; I3b Sonnet runs used
  median 32k, max 101k). Reaching it ends the loop: the latest soft/style
  draft is kept if there is one, else a flagged fallback with reason
  "token budget". Test RED then GREEN. API timeout left at the SDK default
  (10 min), to be noted in the README. Who: owner chose; Claude built.
- Dry run (owner approved, session 4): Sonnet decider on 10 scored cases
  (6 cost_per_outcome, 2 net_value, 2 max_confirmed_outcomes, none from the
  shadow set), Haiku judge, Opus audit of 3, usage report. Found a crash:
  the model sent check_plan's allocations as a JSON string with trailing
  junk; the handler iterated the string and raised AttributeError, which
  ToolBox.call did not catch, so the case died instead of getting a tool
  error. Fix (test RED then GREEN): check_plan rejects a non-array with a
  clear ToolError, and ToolBox.call returns any tool exception to the model
  as an error result (guideline: tool errors are results, never raised).
  Rerun: 10/10 plans, 0 flagged, 3 retries (rationale_too_long), output
  check OK; Haiku 5 pass / 5 partial, Opus 2 pass / 1 partial on its 3.
  Dry-run spend $0.65 (incl. the first attempt). Who: owner approved;
  Claude ran and fixed.
- E3 calibration write-up: code/evaluation/calibration.md (evaluator
  layers, dev-only calibration on 103 broken plans, judge model comparison,
  setup C trial, dry run, case_04, limits). Numbers copied from the measured
  entries above. Who: owner approved; Claude wrote.
- X4 secret scan (owner approved, session 4): code/package.py +
  `main.py package --run <dir>`: stages code/ (no caches) plus the run's
  traces as evaluation/traces into submission-stage/, scans every text file
  for Anthropic-key patterns, the live key's value, private keys, email
  addresses and .env files, and writes code.zip only when clean. Findings
  name file, line and kind, never the text. 7 tests RED then GREEN. A scan
  of code/ found only pytest's cache (excluded from staging). Who: owner
  approved; Claude built.
- Final run (owner approved overnight, session 4): decider code 396e323,
  Sonnet 5.5, 500 scored requests, run dir runs/final. 500/500 plans,
  0 flagged, 0 fallbacks, 0 errors; 188 cases with a retry (195
  rationale_too_long, 20 unsupported_reason, 1 schema), all recovered;
  $15.73, 17 min. output.csv passes the writer check and an independent
  contract check (header, 500 unique IDs, compact JSON arrays, LF, UTF-8);
  4 plans fund nothing, each with a reasoned rationale. Resume check: the
  same command again made 0 calls and rebuilt a byte-identical output.csv.
  Evaluation: Haiku judged 500 ($1.16): pass 164, partial 325, fail 11.
  Opus audited the 11 fails + 30 random ($3.08): confirmed 8/11 fails,
  1/30 false pass (95% interval 1-17%), overall agreement 23/41. Final
  verdicts: pass 178, partial 313, fail 9. One code-check failure:
  case_642 funds ad_191 although its misrouting audit is pending; the
  request itself gives the breakdown (0 of 98 adjudicated, 2 unresolved,
  denominator 100) and requires the worst case <= 2%, which is exactly 2%.
  The decider logged it as a request_rule deviation with the exact quote;
  the evaluator's code check and Opus treat any pending report as
  unfundable. Also found: the judge never sees deviations_from_suggestion
  (popped before the plan schema), so Opus wrongly says the change was not
  logged. Both left for the owner; output not changed. Usage report now
  lists the provider, an all-stages totals row, total tokens and the
  average tokens and cost per request (test RED then GREEN): total $19.97,
  2,463 calls, 47.6k tokens and $0.040 per request. Who: owner approved;
  Claude ran.
- case_642 kept as it is (2026-12-13). The decider applied the request's own
  worst-case rule and logged it as a request_rule deviation; the evaluator's
  code check and the Opus audit still fail the case. Options were to keep it
  (documented in README and interview brief) or to have the decider state
  request rules in the rationale and rerun all 500 cases (about $16, nearly
  all remaining key budget). Kept: one case of 500, already explained, and a
  rerun would leave no margin. The judge also keeps seeing only the submitted
  output, not deviations_from_suggestion, so our scores track what official
  graders see. Who: owner decided; Claude recorded.
- Judge evidence fix and full re-judge (2026-12-13, owner approved). The owner
  asked what happened in the nine fails; five were "made-up engagement
  numbers". A free code scan of the 19 engagement plans found all 18 figures
  in the data (delivery_report.interactions): compact_performance in
  evaluation/judge.py dropped the interactions and video_starts columns, so
  the judge never saw them. Fixed test-first (51d04d4); judge.py is in the
  judge config hash, so all 500 were re-judged (Haiku $1.17) and re-audited
  (Opus, 13 fails + 30 random, $3.56). Final 195 pass, 299 partial, 6 fail;
  Opus confirmed 4/13 Haiku fails, 2/30 false passes (95% 2-21%). Old
  verdicts and call logs kept in place (filtered out by hash); the usage
  report counts both passes: $24.70. Measured judge noise: 134/500 Haiku
  verdicts moved between pass and partial. output.csv unchanged. Who: owner
  decided; Claude built, ran and measured.
