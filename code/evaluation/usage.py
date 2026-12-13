"""usage_report.md from a run's call logs (code/llm.py writes one JSON line per model call): calls, tokens and cost
per stage and model, plus the decider's retry and guard-violation telemetry. Sealed (holdout) calls and cases count
toward the totals only; no case is named in the report.
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from pathlib import Path

from evaluation.scorer import load_results
from sealing import SEALED

TOKENS = ("input", "output", "cache_write", "cache_read")


def _calls(folder: Path) -> list[dict]:
    lines: list[dict] = []
    for path in (folder / "calls.jsonl", folder / SEALED / "calls.jsonl"):
        if path.exists():
            lines += [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]
    return lines


def _stages(run_dir: Path) -> list[tuple[str, Path]]:
    stages = [("decider", run_dir)]
    for sub in sorted(p for p in run_dir.iterdir() if p.is_dir() and p.name.startswith("eval_")):
        stages.append((f"{'audit' if sub.name.endswith('_audit') else 'judge'} ({sub.name})", sub))
    return stages


def _usage_table(run_dir: Path) -> tuple[list[str], float, Counter[str]]:
    lines = ["| stage | model | calls | cached replays | input | output | cache write | cache read | cost |",
             "|---|---|---|---|---|---|---|---|---|"]
    total, overall = 0.0, Counter[str]()
    for stage, folder in _stages(run_dir):
        per_model: dict[str, Counter[str]] = defaultdict(Counter)
        cost: Counter[str] = Counter()
        for call in _calls(folder):
            m = call["model"]
            per_model[m]["calls"] += 1
            per_model[m]["cached"] += bool(call.get("cached"))
            per_model[m].update({k: call["usage"].get(k, 0) for k in TOKENS})
            cost[m] += call.get("cost_usd", 0.0)
        for m in sorted(per_model):
            c = per_model[m]
            lines.append(f"| {stage} | {m} | {c['calls']} | {c['cached']} | "
                         + " | ".join(str(c[k]) for k in TOKENS) + f" | ${cost[m]:.4f} |")
            total += cost[m]
            overall.update(c)
    lines.append(f"| all stages | all models | {overall['calls']} | {overall['cached']} | "
                 + " | ".join(str(overall[k]) for k in TOKENS) + f" | ${total:.4f} |")
    return lines, round(total, 4), overall


def _telemetry(run_dir: Path) -> list[str]:
    results = list(load_results(run_dir).values())
    violations = Counter(v.type for r in results for v in r.violations)
    lines = ["| measure | count |", "|---|---|",
             f"| cases | {len(results)} |",
             f"| cases with a retry | {sum(r.retries > 0 for r in results)} |",
             f"| retries | {sum(r.retries for r in results)} |",
             f"| flagged for review | {sum(r.flagged for r in results)} |",
             f"| fallback plans | {sum(any(e.get('type') == 'fallback' for e in r.trace) for r in results)} |",
             "", "Guard violations by type, each sent back to the model. Hallucination types: nonexistent_id, "
             "unretrieved_id, non_record_source, metric_mismatch, invalid_allocation, test_cost_mismatch, "
             "unsupported_reason; format and style: schema, missing_rationale, rationale_too_long.", "",
             "| type | count |", "|---|---|"]
    lines += [f"| {t} | {n} |" for t, n in sorted(violations.items())] or ["| none | 0 |"]
    decider_cost = sum(call.get("cost_usd", 0.0) for call in _calls(run_dir))  # paid calls; cached replays are $0
    if results:
        lines += ["", f"Decider cost per case: ${decider_cost / len(results):.4f} over {len(results)} cases."]
    return lines


def _totals(overall: Counter[str], total: float, requests: int) -> list[str]:
    tokens = sum(overall[k] for k in TOKENS)
    lines = [f"Total tokens: {tokens} (" + ", ".join(f"{k.replace('_', ' ')} {overall[k]}" for k in TOKENS) + ")."]
    if requests:
        lines.append(f"Average per request: {tokens / requests:.0f} tokens, ${total / requests:.4f} "
                     f"over {requests} requests.")
    return lines


def usage_report(run_dir: Path, cap_usd: float) -> str:
    table, total, overall = _usage_table(run_dir)
    requests = len(load_results(run_dir))
    lines = [f"# Usage report: {run_dir.name}", "",
             "Built from the per-call logs that code/llm.py writes for every model call (tokens as reported by the "
             "API; cost from the prices in code/config.py). Cached replays cost nothing.", "",
             "Provider: Anthropic (Messages API).", "",
             *table, "", f"**Total: ${total:.4f}** for this run, of the USD {cap_usd:.0f} project cap.", "",
             *_totals(overall, total, requests), "",
             "## Retries and guard violations (decider)", "", *_telemetry(run_dir)]
    return "\n".join(lines) + "\n"
