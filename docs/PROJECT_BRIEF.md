# Project brief — read this at the start of every session

Owner's standing instructions for this hackathon build. Order of precedence on any
conflict: organizer files (problem_statement.md, README.md, AGENTS.md, SUBMISSION.md)
→ engineering-guidelines.md → this file → BACKLOG.md.

## Session start checklist
1. Read AGENTS.md, engineering-guidelines.md, problem_statement.md, this file,
   docs/BACKLOG.md and DECISIONS.md.
2. Append a SESSION START entry to `log.txt` (repo root, gitignored, append-only,
   format in AGENTS.md). Append one entry per user turn and re-read it after writing.
   Note: `log.txt` is not in git. In a fresh cloud container it will not exist;
   create it and note in the entry that earlier sessions' entries live in the
   earlier container / exported traces.
   **When the owner says they are changing sessions, send them `log.txt` as a file
   (SendUserFile) before the session ends.**
3. Check the latest eval scoreboard (`code/evaluation/history/`) before changing anything.
4. Pick the next item from docs/BACKLOG.md, mark it in progress.
5. Holdout discipline: per-case analysis only through `code/evaluation/devonly.py`; holdout is read
   in aggregate (`main.py score --split holdout`). The PreToolUse hook in `.claude/hooks/holdout_guard.py`
   enforces this; don't work around it. Never hardcode holdout case IDs.
6. Open owner request: **after Task 12, report numbers on how the F-S prompt fix succeeded**
   (see BACKLOG 5c, F-S). The owner must also choose whether to keep or revert F-S.

## What we are building
A marketing budget-allocation tool for an agency's existing clients. Each client
has a fixed budget, a primary metric to improve, and a limit on a secondary metric.
For each request (500 scored, 37 samples with worked answers) produce one plan:
which ad variants to fund, in which scopes, how much; creative keep/edit/make
recommendations; completed-A/B findings or proposed tests (with cost/timing when
asked); evidence references; rationale. Unsupported spend stays unallocated with
an explanation of what would change the plan.

Two separate parts (architecture option A, chosen by the owner 2026-12-12):
- **Decider agent** — retrieves the brief, queries performance, inspects creatives
  (copy, images, video), uses completed comparisons or proposes tests, writes the plan.
- **Evaluator agent** — independently inspects what evidence the decider retrieved,
  whether comparisons support the claims, and whether the decision stayed within
  eligibility, budget, caps and the secondary limit. One verdict per scored case.
  The evaluator must be **completely separate** so it is not "in love with its own
  decisions": its own prompt, no access to the decider's reasoning/prompt, only the
  decider's trace + output and its own read-only calls to the shared tools.
- **Shared deterministic tools** (cutoff-aware data access and calculations) are
  used by both agents. Model decides, code computes.

## Metrics the owner wants tracked (also for future projects)
- Hallucination count per run, by type (cited source not retrieved / not existing,
  metric value not matching tool output, invalid ad/scope ID, ineligible allocation).
- Retry count per case and per run (schema retries, guard-triggered retries), and
  cases flagged for review after retries.
- Both shown in every eval scoreboard and diff, and in the final usage/eval reports.

## Hard requirements
- Read the provided CSV / SQLite files and local media files.
- Produce `output.csv` (repo root) with the exact schema in problem_statement.md;
  each `_json` cell is a compact array of objects (dataset/output_json.md).
- Include an evaluation workflow (evaluation/evaluation.md + usage_report.md in code.zip).
- No hardcoded test labels or file-/case-specific answers. Logic must generalize.
- Evidence only up to `as_of` (reporting cutoff).

## Working style the owner asked for
- Plan → Build → Review → Repeat. It does not need to be right first time; try
  approaches, measure, revert if worse.
- Continual testing: CI plus regression evals. After **every** change, show whether
  it moved results better or worse (scoreboard diff vs. previous run, per field).
- Take hallucination risk and escalation logic seriously (cite only records that
  exist and were retrieved; numbers computed in code; clear escalation reasons).
- Response quality counts, not just schema validity (rationale, findings, briefs).
- Major decisions: owner decides from 2–3 options with tradeoffs.
- Work in English for the whole project: replies to the owner, code, docs, prompts, commits.

## API key and cost
- Use the existing Anthropic key from the environment (variable
  `BUYORWAIT_ANTHROPIC_API_KEY`; never print it). The owner must load money onto it
  before any paid call. **Remind the owner to top it up once the cost estimate is
  agreed**, and do not make paid calls before they confirm.
- **Hard cost cap: USD 100 total for the whole project** (owner, 2026-12-12). Never
  exceed it; track spend from the call log; budget guard stops runs at their cap.
