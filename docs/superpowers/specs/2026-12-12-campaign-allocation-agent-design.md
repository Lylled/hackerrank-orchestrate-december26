# Campaign allocation agent + independent evaluator — design

Status: approved by owner 2026-12-12 (incl. CI workflow file) · 2026-12-12 · Owner decisions marked **(owner)**,
Claude's calls marked **(Claude)**.

## 1. Intent

An agency has existing clients, each with a fixed remaining budget, a primary
metric to improve and a limit on a secondary metric. For each request the tool
recommends which existing ad variants to fund, in which eligible scopes, and how
much; it may recommend creative edits/new creatives and use completed A/B
comparisons or propose new ones. Spend that the evidence does not support stays
unallocated, with what would change the plan. A separate evaluator judges each
plan on evidence, reasoning and decision. Deliverables: `output.csv` (500 rows,
exact schema), `evaluation/evaluation.md` (one verdict per case),
`evaluation/usage_report.md`, scored agent traces, README.

Why it matters for scoring: eligibility, budget reconciliation, secondary limit,
and whether metrics, comparisons, citations and rationale follow from evidence
available by `as_of`.

## 2. Goals, non-goals, anti-goals

Goals
- Correct allocations under every hard constraint, on every case.
- Grounded, specific outputs: every number and citation traceable to a record the
  agent actually retrieved for that case.
- Visible progress: after every change, a per-field better/worse report, with
  hallucination and retry counts **(owner)**.
- Stay within USD 100 total API spend **(owner)**.

Non-goals
- A UI, a database, external data sources, fine-tuning or training classifiers.
- Forecasting models beyond what a request explicitly asks for.

Anti-goals (failure even if it "works")
- Case-specific or template-specific hardcoding (e.g. branching on question text
  patterns or case IDs).
- The model doing arithmetic that code can do, or numbers that differ from records.
- An evaluator that shares the decider's reasoning or prompt.
- Proposing tests/creatives by reflex when the request and evidence don't call for them.

## 3. Constraints

- Organizer rules: inputs only from `dataset/`; `as_of` is the evidence cutoff;
  output contract in problem_statement.md + dataset/output_json.md; output must
  come from one recorded run of the solution; log.txt and traces per AGENTS.md.
- Engineering guidelines: model-driven bounded tool loop; model extracts, code
  decides; schema-validated outputs with retry ≤2 then flag; resumable runs;
  LLM call log + cache; ruff + mypy + pytest; prompts in prompts.py.
- Models **(owner)**: Haiku 5.5 for development runs, Sonnet 5.5 as final decider,
  Opus 5.5 as evaluator. Key read from `BUYORWAIT_ANTHROPIC_API_KEY`; SDK base URL
  set explicitly to `https://api.anthropic.com` (the container sets
  `ANTHROPIC_BASE_URL` for its own use).
- Budget **(owner + Claude split)**: spent so far ≈ $2.2; dev ≤ $15; final decider
  ≈ $30 (measured $0.059/case on Sonnet); evaluator ≤ $25; reserve ≈ $27.
  A budget guard in code stops any run at its cap. Ask before any run > €5.

## 4. Approaches considered

- **A. Two separate agents over shared deterministic tools** — chosen **(owner)**.
- B. Deterministic pipeline, LLM writes only text — cheapest and exact, but
  request texts carry case-specific counting rules and traps; drifts toward
  hardcoding; conflicts with the model-driven requirement.
- C. Single self-checking agent — cheaper than A, but the evaluator would not be
  independent.

Spike evidence (docs/model_check_2026-12-12.md): with code-computed metrics all
three models matched all 10 worked allocations; differences were in creative /
comparison judgment and writing.

## 5. Architecture

```
dataset/ ──► store (cutoff-aware, case-bound reads)
                 │
        ┌────────┴─────────┐
   tools (shared, read-only + calculators)
        │                  │
  DECIDER agent        EVALUATOR agent
  (Sonnet / Haiku dev) (Opus; separate prompt, separate context)
        │                  ▲
  guards: validate ──► plan + trace ─┘ (trace = tool calls + results, no reasoning)
        │
  writer ─► output.csv      reports ─► evaluation.md, usage_report.md
```

Main flow per case: load request → validate input row → decider tool loop →
parse plan → guards (schema, IDs, citations, metrics, allocations) → retry with
the guard errors (≤2) → code fills derived fields → flag for review if still
invalid → checkpoint row. After all rows: write output.csv; then evaluator run.

### 5.1 Store and tools (shared)
Case-bound: every tool instance knows `case_id`, `campaign_id`, `as_of`; nothing
from another case's scopes is reachable. Visibility: a report counts only if
`reported_on <= as_of`; the latest visible report per (delivery, event/metric)
wins; null count with `settles_on > as_of` → `pending`; null without a future
settle date, or zero denominator → `unavailable`.

| Tool | Returns |
|---|---|
| get_case_brief | request row + campaign brief |
| list_scopes | case scopes: market, audience, platform, language, eligibility, scope cap |
| list_ads | campaign + peer ads: copy, CTA, media path, source |
| get_performance | per delivery: dims, spend, funnel + outcome events (status, report IDs, measurement definitions), computed cost per success event, secondary rate with counts, status, meets_limit |
| get_ad_limits | limits reported by cutoff, with in-effect flag |
| get_ab_tests | comparisons touching case deliveries, arms, deliveries, changed element, held fixed, plus pooled per-arm primary/secondary from the same calculator |
| get_video_segments | retention and CTA clicks per timestamp window |
| view_creative | copy/CTA + image or timestamped video frames (cached per file) |
| calc_metrics | recompute a metric for a chosen set of deliveries/events (e.g. households vs individuals, pooled arms) — model picks the inputs, code does the maths |
| calc_test_cost | arms × price + fees vs budget left after rollout; reporting delay vs deadline → estimated_cost_usd, available_for_test_usd, fits_budget, fits_deadline |
| check_plan | eligibility, ad source, caps (min of scope cap and in-effect ad limit), budget, unallocated |

### 5.2 Decider
Bounded loop (max 20 model turns, per-case token budget), model chooses tools and
when to stop. System prompt with numbered rules (fund only confirmed + passing;
pending can't justify; one ad per scope unless asked; credit an element only when
isolated; propose a test/creative only when the request asks or evidence would
change the decision; leave unsupported budget unallocated and say what would
change it). Final answer as structured JSON (Pydantic).

### 5.3 Guards (code) — hallucination control and escalation
- Schema + allowed values (statuses, operators, units).
- IDs: every ad/scope/report/comparison/segment ID must exist **and** have been
  returned to the model in this case's trace.
- Metrics: every value in decision_metrics/comparisons that corresponds to a
  computed value must match the calculator within rounding.
- Allocations: check_plan must pass; `unallocated_budget_usd` is computed by code
  (budget − sum of allocations), never taken from the model.
- Proposed tests: cost/fit fields recomputed by calc_test_cost when prices given.
- On violation: return the exact errors to the model, retry ≤2. Still failing →
  safe fallback (drop invalid items; if allocations invalid, allocate nothing),
  rationale replaced with one naming the override, row flagged for review.
- Every violation is counted by type → hallucination telemetry **(owner)**.

### 5.4 Evaluator (independent) **(owner: completely separate)**
- Layer 1, deterministic checks (free): schema, budget, caps, eligibility,
  cutoff, citation existence/retrieval, metric recomputation, test cost/fit.
- Layer 2, Opus judge agent: own prompt; input = request, the decider's trace of
  tool calls and their results (no decider reasoning, no decider prompt), the
  plan, layer-1 results, and an evidence bundle fetched independently from the
  store. It may call read-only tools (view_creative, get_video_segments,
  calc_metrics) up to 4 turns. Output: verdict per dimension (evidence,
  reasoning, decision) pass/partial/fail with specific reasons and record IDs,
  plus an overall verdict.
- Calibration: run on the 37 samples' worked plans (should mostly pass) and on
  deliberately broken plans (should fail) before trusting it. Dev runs of the
  evaluator use Haiku; Opus at milestones and for the final run.

### 5.5 Regression eval, scoreboard, CI
- Sample set split **(Claude)**: dev = 27 cases (includes the 10 spike cases),
  holdout = 10 cases chosen once with a fixed seed, stratified by objective;
  holdout only at milestones. Only the 37 samples have worked answers, so a
  larger labelled holdout would starve the dev set.
- Unlabelled shadow set **(owner asked; Claude's design)**: 50 scored cases from
  the 500, chosen once with a fixed seed, stratified by objective and question
  opening. A rough check found that none of the 500 scored questions open like
  any sample question, so samples alone don't show how the agent handles the
  scored question types. Run with Haiku (~$0.25) at milestones; measured without labels: guard
  violations / hallucinations by type, retries, flagged rows, crashes, cost, and
  (at milestones) evaluator verdicts. No labels are invented for these cases and
  nothing is hardcoded from them.
- Scorer vs worked plans, per field: allocation exact / pair overlap / amount
  error, unallocated match, metric value + status + meets_limit accuracy,
  comparison status/ID match, proposed-test presence agreement, evidence-ref
  recall and precision, creative reference agreement; plus hallucination counts
  by type, retries, flagged rows, cost, tokens, latency.
- Each run appends `code/evaluation/history/<timestamp>_<model>.json`; a diff
  report prints better/worse per field and per case vs the previous run.
  Commits carry the score ("eval dev 0.84 alloc 27/27").
- GitHub Actions on push: ruff, mypy, pytest (store, calculators, guards,
  resume, writer), output-format validation of any committed output, and
  regeneration of the scoreboard diff from committed history. LLM runs happen in
  the session (needs the key), not in CI **(Claude)**.

### 5.6 Runner and outputs
Resumable JSONL checkpoint keyed by model + case + prompt/config hash;
`--no-resume`; quota/rate-limit errors stop cleanly; per-call log (input, output,
model, tokens, latency) and response cache under `runs/` (gitignored). Writer:
exact header, compact single-line JSON arrays, UTF-8, LF, 500 rows validated.

### 5.7 Code layout (under `code/`)
`main.py` (CLI: run, eval, score) · `config.py` · `schemas.py` · `prompts.py` ·
`store.py` · `tools.py` · `decider.py` · `guards.py` · `runner.py` · `llm.py`
(client, logging, cache, budget guard) · `writer.py` · `evaluation/` (`checks.py`,
`judge.py`, `scorer.py`, `reports.py`, `main.py`, `history/`) · `tests/`.

## 6. Left to the builder (minor, decided by Claude unless they change behaviour)
- Exact token budget per case and frame sampling rate for videos (start: 1 frame/s,
  ≤12 frames, 384 px).
- Whether to batch evaluator first calls (Batch API, 50% off) if measured cost needs it.
- Rounding rules for displayed values (2 decimals; percentages as percent units).

Builder-check answers (Claude's calls, from the worked samples):
- decision_metrics_json lists every ad/scope pair that affected the decision,
  including rejected ones (failed limit, pending), not only funded pairs.
- Peer deliveries are returned flagged as peer; used only as benchmarks when goal,
  audience and measurement window are comparable (the model judges, the tool shows
  the measurement definition and window).
- Scored agent traces for code.zip: one JSONL per case under `code/traces/`
  (tool calls, tool results, final plan, guard results, usage), written by the final run.
- New file needing owner OK: `.github/workflows/ci.yml` (not in the guidelines'
  pre-approved list).
