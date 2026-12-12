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
