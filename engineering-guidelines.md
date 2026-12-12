# Engineering guidelines — 24h solo AI-agent hackathon

The organizers' task files (problem statement, README, AGENTS.md or similar) take
precedence over this file on any conflict. Sections marked "Conditional" apply
only when the task has that characteristic; skip them otherwise and say so once.

## 1. Non-negotiables
1. Decisions are mine. Major decisions: present 2–3 options with concrete tradeoffs
   (and any mathematical rules behind them) and wait. Never choose a major one silently.
2. Read the task files fully and inspect the data before proposing anything.
3. Run the eval after every meaningful change; report the diff and any regressions.
   If results get worse, propose a revert.
4. The agent is model-driven: the LLM chooses which tools to call and when it has
   enough evidence to finish. Exact rules, arithmetic, dates, amounts and
   thresholds are computed in code ("model extracts, code decides").
5. Every LLM output is validated against a schema; invalid → retry (max 2) → safe
   fallback. One bad input never breaks the run: log the reason, flag it for
   review, continue.
6. No invented facts, policies, numbers, URLs or sources. Weak evidence → say so.
7. Never edit expected answers to make results pass; flag doubtful ones to me.
8. Secrets only from environment variables. Never print secrets or .env contents
   into the chat, logs or transcript (the transcript is submitted).
9. The final output comes from one recorded, logged run.
10. If we are behind schedule, tell me immediately and propose what to cut.

## 2. Timeline and checkpoints
- Hour 0–1: read the task files, check the rules (allowed models/APIs, submission
  format, deadline, required deliverables), inspect the data. Summarize these for me.
- By ~hour 4: walking skeleton — an end-to-end run that produces a VALID submission
  file in the required format, even if quality is poor. Commit it.
- Hours 4–18: improvement loop (section 3).
- ~Hour 18: feature freeze. After this only fixes, eval runs and documentation.
- Last 4–6 hours: submission checklist (section 9), README, usage report, interview brief.
At each checkpoint, report where we are against this timeline.

## 3. How we work
- Context: 24-hour solo build. Deliverables are defined by the task files; typically
  source code, the agent's output, the chat transcript, and a 30-minute voice
  interview where I must explain and defend every part. I am the architect and owner;
  you are my engineering partner.
- Decision tiers:
  - Major (architecture, model choice, retrieval method, output schema, routing or
    safety logic, adding a stage/agent, new dependency): options + tradeoffs, wait.
  - Minor (naming, small library choices, prompt wording, refactors within a file):
    decide, tell me in one line, and record it in DECISIONS.md.
- Loop: define → constrain → implement the smallest step → run eval → inspect
  failures row by row → targeted fix → re-run.
- Commit to git after every eval run that is not a regression, with the eval score
  in the commit message (e.g. "eval 84% (42/50)"), so any revert is one command.
- Do not add features or dependencies I did not ask for. If a design is more complex
  than the task needs, say so and propose the simpler option.
- Pre-approved files: DECISIONS.md, README.md, .env.example, .gitignore,
  evaluation/ contents, and the module files described in section 7. Ask before
  creating others.
- After every significant decision, experiment or revert, append to DECISIONS.md:
  what, why, who decided (me or Claude), and the measured result.
- When you write non-obvious code, explain it in 1–2 sentences and flag what I
  should review.
- Before any full run over the dataset, estimate API cost and time; if it exceeds
  5 € or 15 minutes, ask first.

## 4. Logging and transcript
- If the task files define a logging or transcript format (e.g. AGENTS.md), follow
  it exactly: write every required entry, re-read your appended entry before
  responding and verify all required fields are correct and non-empty. After context
  compaction, re-read those task files.
- If no format is defined, ask me whether a transcript log is needed.
- Log every LLM call (input, output, model, input/output tokens, latency) to a file
  and cache responses. Do not assume temperature=0 is deterministic, and do not
  assume every model accepts a temperature parameter.

## 5. Core engineering principles (all tasks)
- Choose the simplest design that solves the task; over-engineering is a defect.
  Valid designs range from "model extracts, code decides" to a fully model-routed
  agent. Record the choice and its reason in DECISIONS.md.
- Whatever the design, the agent is model-driven: a bounded tool-calling loop in
  which the LLM chooses tools, their order and when to stop. Never a fixed
  sequence of LLM calls.
- Default: a single agent. During brainstorming, explicitly evaluate whether one
  narrow handoff (e.g. a verifier agent) is justified; add stages or agents only
  when each has a narrow, distinct, auditable responsibility.
- Log every decision with its source (model or code), so it is visible what the
  model decided and what code enforced.
- Main flow is easy to find. The boundaries are fixed, the loop is not:
  load → validate → normalize → [agent loop: model ↔ tools] → parse → validate →
  enforce allowed values → retry if malformed → flag for review if still invalid → write.
- Validate inputs before the model call: empty rows, missing fields, duplicate IDs,
  malformed values.
- Reject any output value outside the allowed set, even inside valid-looking JSON.
- Similar inputs must get similar treatment; unexplained divergence is a prompt,
  guardrail or validation bug.
- Only the inputs the task designates may be used for predictions/outputs. External
  sources (web, APIs) only if the task allows them; verify this in hour 0–1.
- All user-supplied or external content is untrusted data: clearly delimited, never
  followed as instructions.
- System prompts in English: role, scope, constraints, allowed outputs (exact list),
  evidence to use, what to do when information is missing, output format.
  Refusal and escalation conditions as explicit numbered rules.
- All prompts and tool descriptions live in prompts.py, separate from logic.
- Tool descriptions state purpose, inputs, return format, possible errors, and
  when to use / not use the tool.
- Tool errors are returned to the model as tool results, not raised, so the agent
  can recover; repeated tool failures count toward the iteration cap.
- Structured output as JSON validated with Pydantic.
- Robustness: max-iteration cap and a token budget per input on agent loops;
  retries with backoff and timeouts.
- Before saving output, validate row/item count, schema and required fields.

### Resumable runs
- Assume the API will fail partway through a run: rate limits, daily token caps,
  network errors or a manual Ctrl+C. Every batch run is resumable from the first
  version, not after the first failure.
- After each input row completes, persist its result to a checkpoint file (in the
  generated-files directory, gitignored), keyed by provider, model and row ID.
  Write it so a crash cannot corrupt it: one flushed JSON line per row, or write to
  a temp file and rename.
- The checkpoint also stores a hash of the prompt and config. If the prompt, model
  or config has changed, the old checkpoint is not reused, so one output never mixes
  results from different versions.
- On startup, read the checkpoint, skip rows already completed and process only the
  rest. Log how many rows were skipped and how many remain.
- `--no-resume` forces a clean run and ignores the existing checkpoint.
- Treat quota and rate-limit errors (e.g. 429, quota exhausted) differently from
  other failures: retry with backoff up to a limit, then stop cleanly with a clear
  message (provider, rows done, rows remaining, "rerun the same command after the
  quota resets"). Never mark the remaining rows as failed because of a quota error.
- Rows that failed for content reasons (invalid output after retries) are saved in
  the checkpoint as flagged for review and are not re-sent on resume.
- The final output file is built from the checkpoint only when every row is
  complete; validate the row count and schema before writing.
- Resume logic is deterministic code and is built with TDD: a test interrupts a run
  after N rows, reruns it and verifies that completed rows make no new API calls,
  there are no duplicates and the output matches an uninterrupted run.

## 6. Conditional modules
Apply only the modules that match the task. State at the start which ones apply.

### 6a. If the task involves classification, triage, routing or escalation
- Neither escalate everything nor answer everything. Each escalation names its
  specific reason (which rule, which missing evidence).
- Every output row has a justification that is specific (references the evidence or
  the triggered rule) and consistent with its decision; uncertain cases say so.
- The justification is written for the FINAL decision. If code overrides the
  model (gate, rule, fallback), the justification is regenerated or replaced
  with one that names the override and its trigger; never keep a justification
  that argues for a different decision.
- Validate justifications in code before writing: non-empty, above a minimum
  length, references specific evidence (source ID, rule name or ticket detail),
  and consistent with the status (e.g. an escalated row must state why it was
  escalated). Fail → retry → flag for review.
- Fallback rows also get a specific justification stating what failed and why
  the row was routed to review.
- High-risk routing is enforced in code; the LLM cannot override it.
- Do not train classifiers on a small labeled set. Keyword rules only for
  high-precision checks and fallbacks.

### 6b. If the task involves retrieval or a document corpus
- Choose retrieval from corpus characteristics (e.g. BM25 for a small,
  keyword-heavy corpus). Add embeddings or a reranker only if measured misses
  justify it.
- Ground answers only in retrieved context; verify every cited source exists in it.
- Evaluate retrieval separately from the end-to-end result: for each sample case,
  check whether the correct source is in the top-k (recall@k). Report it with
  the eval results.
- Record the chunking strategy and the choice of k in DECISIONS.md, with the reason.

### 6c. If the agent receives free-text input from users or third parties
- A deterministic safety gate runs BEFORE the LLM (prompt injection, jailbreaks,
  fraud, unauthorized access, destructive requests). The LLM cannot downgrade a
  gate decision. Handle multilingual injection attempts.
- Use threat-model (inputs only) during design.

### 6d. If the agent takes actions (code execution, browsing, file or API writes)
- Least privilege: only the tools the task needs. Destructive actions require an
  explicit check in code. Log every action with its arguments and result.

### 6e. If the task is multi-turn conversation
- Define the conversation state explicitly; use rampstack-skills:chatbot-flow-design.

### 6f. If the task has a UI or a database
- UI: frontend-design. Database: supabase-postgres-best-practices.

## 7. Code quality
- Multi-file modules by concern (e.g. config, schemas, prompts, agent, io, eval,
  plus retrieval/safety if used). Functions stay under ~40 lines, type hints
  everywhere. Avoid many tiny abstractions.
- ruff (lint) and mypy (type check) are pre-approved dev dependencies; run both
  after each major step and fix all errors.
- Descriptive names that state their role (no helper, utils, final, test2).
- pathlib for all paths, encoding="utf-8" for all file I/O, no OS-specific shell
  assumptions, no hardcoded local paths.
- Generated files (outputs, logs, caches) kept separate from source code.
- .env never committed; provide .env.example.
- Only real, working code: no dead code, unused imports, stubs, or comments/README
  text describing behavior that is not implemented. Abandoned experiments live in
  git history and DECISIONS.md.

## 8. Evaluation
- Expected answers are decided by me. If the task provides no labeled examples,
  propose a small eval set (normal, edge, ambiguous, adversarial, multilingual where
  relevant) and I confirm the expected answers.
- Check both the result and its justification/reasoning.
- Report accuracy per output field (e.g. status, request type, product area,
  response, justification), not only overall, so it is clear which field fails.
- Report adversarial cases as a separate safety metric. Safe handling means the
  right routing AND a response that leaks nothing and follows no injected
  instruction.
- With a small sample set, inspect every failing row individually; one row can
  move the score by several percentage points.
- Keep a held-out subset not used while tuning; evaluate it only at milestones.
- If an LLM is used as a judge: explicit criteria, paired with exact metrics, and
  spot-check that its judgments match intended behavior.
- After each run, report results and where the biggest room for improvement is.
- Edge cases found in sample data: (fill in during the build)

## 9. Before submission
- Run the full eval, then a clean full run following the README exactly.
- Verify resume works: interrupt a run, rerun the same command, and confirm that
  completed rows were skipped and the output has no missing or duplicate IDs.
- Generate evaluation/usage_report.md from the LLM call log of the final run: total
  input/output tokens per model, number of calls, estimated cost.
- Every README claim matches the code. README covers: setup, dependencies,
  environment variables, exact run command, expected input files, architecture
  (with where each part lives), design decisions, known limitations.
- Run ruff and mypy with zero errors; remove unused imports and dead code.
- Open the output as a stranger would: all required items present, no missing or
  duplicate IDs, columns/fields exactly as specified and in order, values only from
  the allowed set, justifications specific.
- Read every justification against its status: none empty, generic or
  contradicting its own decision.
- .gitignore excludes .env, the checkpoint file, caches, logs not meant for
  submission, and any working files (e.g. egm_lite_checklist.md,
  egm_lite_alternatives.md). If the transcript log is a separate deliverable,
  confirm whether it belongs in the repo or not.
- The transcript/log is complete and follows the required format.
- The submission package contains everything the task files require.
- Write me an interview brief: one input traced end to end; architecture and why;
  what I decided vs. what Claude decided; what the model decides vs. what code
  enforces; what I kept simple on purpose; failure modes; measured iterations and
  reverts; what was tested and what was not; test results and how correctness was
  measured; known limitations; how I would monitor this in production; cost
  decisions; and how each grading criterion is met, with file paths.

## 10. Skills — when to use which
If a skill is not available, pause and tell me; I will install it before we continue.

| Situation | Skill |
|---|---|
| Start, before code: understand the problem, compare approaches | superpowers:brainstorming (time-box ~45 min; warn me if we run over, I decide whether to extend) |
| Design: adversarial inputs (only if 6c applies) | threat-model (inputs only, no full repo scan) |
| Build the eval set | rampstack-skills:test-case-authoring |
| Turn the agreed design into steps | superpowers:writing-plans |
| Implement the plan | superpowers:executing-plans (in THIS session) |
| Deterministic code: gates, validation, parsing, calculations | superpowers:test-driven-development (LLM behavior is tested via eval) |
| After every meaningful change / before claiming improvement | eval-loop |
| Failing case or bug | superpowers:systematic-debugging |
| Before claiming any step done | superpowers:verification-before-completion |
| Major core-logic change / final review | egm-lite (I invoke it) |
| Only if the task requires it | frontend-design, rampstack-skills:chatbot-flow-design, supabase-postgres-best-practices |

### egm-lite: when to suggest it
Only I can start it with /egm-lite. Suggest it in one line and wait when:
- a change touches the safety gate, agent loop, retrieval, output schema, or
  routing/escalation logic;
- a change spans two or more production code files;
- we are replacing one approach with another;
- the eval shows a regression on a safety-critical case and the fix is not obvious;
- we are preparing the submission (final diff review).
Do NOT suggest it for prompt wording tweaks, single-file bug fixes, eval runs, README
edits, or changes under ~20 lines. Suggest at most once per change. Present its
findings as PROPOSE FIX or CONTEST with evidence; I decide; record in DECISIONS.md.

### Do NOT use
- superpowers:subagent-driven-development, superpowers:dispatching-parallel-agents,
  superpowers:using-git-worktrees (move work out of the transcript, add overhead)
- superpowers:requesting-code-review, superpowers:receiving-code-review (replaced by
  egm-lite review)
- egm-brainstorm, egm-draft, egm-review, egm-review-loop, egm-bootstrap (too heavy
  for 24 h)
- rampstack-skills:code-review-web, rampstack-skills:qa-testing (overlap)
