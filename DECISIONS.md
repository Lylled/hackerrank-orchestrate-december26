# Decisions

Format: date · what · why · who decided · measured result.

## 2026-12-12 · Session 1
- Repo hygiene: added `.gitignore` excluding log.txt, output.csv, submission zips,
  traces, .env, run checkpoints/caches (AGENTS.md says to keep log, traces and
  submission files out of version control). Who: Claude. Result: n/a.
- Cross-session instructions live in docs/PROJECT_BRIEF.md and docs/BACKLOG.md;
  AGENTS.md points to them. Who: owner asked, Claude chose the location.
- Proposed (pending owner decision): decider agent + independent evaluator agent,
  both over deterministic, cutoff-aware tools. See BACKLOG D1–D5.
