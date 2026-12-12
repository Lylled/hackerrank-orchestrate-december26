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
3. Check the latest eval scoreboard (`code/evaluation/history/`) before changing anything.
4. Pick the next item from docs/BACKLOG.md, mark it in progress.

## What we are building
A marketing budget-allocation tool for an agency's existing clients. Each client
has a fixed budget, a primary metric to improve, and a limit on a secondary metric.
For each request (500 scored, 37 samples with worked answers) produce one plan:
which ad variants to fund, in which scopes, how much; creative keep/edit/make
recommendations; completed-A/B findings or proposed tests (with cost/timing when
asked); evidence references; rationale. Unsupported spend stays unallocated with
an explanation of what would change the plan.

Two separate parts:
- **Decider agent** — retrieves the brief, queries performance, inspects creatives
  (copy, images, video), uses completed comparisons or proposes tests, writes the plan.
- **Evaluator agent** — independently inspects what evidence the decider retrieved,
  whether comparisons support the claims, and whether the decision stayed within
  eligibility, budget, caps and the secondary limit. One verdict per scored case.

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
- Replies to the owner in standard written Finnish; code, docs, prompts, commits in English.

## API cost constraint
To be agreed after the architecture is chosen — see DECISIONS.md once set.
