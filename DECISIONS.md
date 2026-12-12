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
