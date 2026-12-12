"""Scores decider plans against the worked sample plans, keeps a history and diffs runs."""

from __future__ import annotations

import csv
import json
import re
import statistics
import subprocess
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from config import DATA_DIR, ROOT_DIR
from runner import result_from_json
from schemas import Plan
from sealing import SEALED
from writer import plan_from_row

HISTORY_DIR = ROOT_DIR / "code" / "evaluation" / "history"
# Fields where 1.0 is perfect; their mean is the headline score.
ACCURACY_FIELDS = ["alloc_exact", "alloc_pair_jaccard", "unallocated_match", "metric_pair_recall",
                   "metric_value_acc", "metric_status_acc", "meets_limit_acc", "comparison_match",
                   "test_proposed_agree", "evidence_recall", "evidence_precision", "creative_presence_agree"]
LOWER_IS_BETTER = {"alloc_amount_error_usd"}
NEUTRAL = {"v:rationale_chars_median"}  # shown for context; length is not a target


def expected_plans(path: Path = DATA_DIR / "sample_output.csv") -> dict[str, Plan]:
    with path.open(encoding="utf-8", newline="") as fh:
        return {row["case_id"]: plan_from_row(row) for row in csv.DictReader(fh)}


def _pair(item: Any) -> tuple[str, str]:
    return item.ad_variant_id, item.scope.scope_id


def _ratio(hit: int, total: int, empty: float = 1.0) -> float:
    return hit / total if total else empty


def _close(a: float | int | None, b: float | int | None, tol: float = 0.05) -> bool:
    return a is None and b is None or (a is not None and b is not None and abs(float(a) - float(b)) <= tol)


def score_case(plan: Plan, expected: Plan) -> dict[str, float]:
    got = {_pair(a): float(a.allocation_usd) for a in plan.allocations_json}
    exp = {_pair(a): float(a.allocation_usd) for a in expected.allocations_json}
    union = set(got) | set(exp)
    s: dict[str, float] = {
        "alloc_exact": float(set(got) == set(exp) and all(abs(got[k] - exp[k]) < 0.5 for k in exp)),
        "alloc_pair_jaccard": _ratio(len(set(got) & set(exp)), len(union)),
        "alloc_amount_error_usd": round(sum(abs(got.get(k, 0.0) - exp.get(k, 0.0)) for k in union), 2),
        "unallocated_match": float(_close(plan.unallocated_budget_usd, expected.unallocated_budget_usd, 0.5)),
    }
    gm = {_pair(m): m for m in plan.decision_metrics_json}
    em = {_pair(m): m for m in expected.decision_metrics_json}
    common = set(gm) & set(em)
    s["metric_pair_recall"] = _ratio(len(common), len(em))
    s["metric_value_acc"] = _ratio(sum(_close(gm[k].primary.value, em[k].primary.value) and
                                       _close(gm[k].secondary.value, em[k].secondary.value) for k in common),
                                   len(common), 0.0 if em else 1.0)
    s["metric_status_acc"] = _ratio(sum(gm[k].primary.status == em[k].primary.status and
                                        gm[k].secondary.status == em[k].secondary.status for k in common),
                                    len(common), 0.0 if em else 1.0)
    s["meets_limit_acc"] = _ratio(sum(gm[k].secondary.meets_limit == em[k].secondary.meets_limit for k in common),
                                  len(common), 0.0 if em else 1.0)
    ec = {(c.status, c.comparison_id) for c in expected.comparisons_json if c.status == "analyzed"}
    gc = {(c.status, c.comparison_id) for c in plan.comparisons_json if c.status == "analyzed"}
    s["comparison_match"] = _ratio(len(ec & gc), len(ec | gc))
    s["test_proposed_agree"] = float(any(c.status == "proposed" for c in plan.comparisons_json) ==
                                     any(c.status == "proposed" for c in expected.comparisons_json))
    eref = {r.source_id for r in expected.evidence_refs_json}
    gref = {r.source_id for r in plan.evidence_refs_json}
    s["evidence_recall"] = _ratio(len(eref & gref), len(eref))
    s["evidence_precision"] = _ratio(len(eref & gref), len(gref), 0.0 if eref else 1.0)
    s["creative_presence_agree"] = float(bool(plan.creative_recommendations_json) ==
                                         bool(expected.creative_recommendations_json))
    want, said = _numbers(expected.rationale), _numbers(plan.rationale)
    recall, precision = _ratio(len(want & said), len(want)), _ratio(len(want & said), len(said))
    s["rationale_fact_recall"] = recall
    # F1 rewards the deciding numbers and penalises number dumps; recall alone rises with length.
    s["rationale_fact_f1"] = 2 * recall * precision / (recall + precision) if recall + precision else 0.0
    return s


def _numbers(text: str) -> set[str]:
    """Numbers as written (1,200 -> 1200; a sentence-ending dot dropped): the facts a rationale states."""
    return {n.rstrip(".").replace(",", "") for n in re.findall(r"\d[\d,]*\.?\d*", text)}


def _entries(run_dir: Path) -> list[dict[str, Any]]:
    """Checkpoint entries, open ones first, then sealed (holdout) ones; the scorer reads both for aggregates."""
    entries: list[dict[str, Any]] = []
    for path in (run_dir / "checkpoint.jsonl", run_dir / SEALED / "checkpoint.jsonl"):
        if path.exists():
            entries += [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    return entries


def load_results(run_dir: Path) -> dict[str, Any]:
    """Latest checkpoint entry per case, restricted to the config of the newest open entry."""
    entries = _entries(run_dir)
    if not entries:
        return {}
    # Entries carry a write time; legacy entries without one fall back to file order.
    newest = max(enumerate(entries), key=lambda ie: (ie[1].get("ts", 0.0), ie[0]))[1]
    return {e["case_id"]: result_from_json(e["result"]) for e in entries
            if e["model"] == newest["model"] and e["config_hash"] == newest["config_hash"]}


def _git_commit() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT_DIR, capture_output=True,
                              text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


# Label-free rationale telemetry: a client-facing rationale names ads and markets, not internal records or tools.
RECORD_ID = re.compile(r"\b(?:scope|delivery|outcome-report|secondary-report|ab-test|ad-limit|video-segment)_\d+")
TOOL_NAME = re.compile(r"\b(?:get_\w+|list_\w+|calc_\w+|check_plan|view_creative|suggested_allocations)\b")


def _test_without_creative(plan: Plan) -> bool:
    """Label-free telemetry: a proposed test should name the creative change it tests (every worked answer does)."""
    proposed = any(getattr(c, "status", None) == "proposed" for c in plan.comparisons_json)
    return proposed and not plan.creative_recommendations_json


def summarize(run_dir: Path, split: str, case_ids: list[str], history_dir: Path | None = HISTORY_DIR,
              labelled: bool = True) -> dict[str, Any]:
    results = load_results(run_dir)
    entries = _entries(run_dir)
    model = max(entries, key=lambda e: e.get("ts", 0.0))["model"] if entries else "unknown"
    expected = expected_plans() if labelled else {}
    picked = [results[c] for c in case_ids if c in results]
    cases = {r.case_id: score_case(r.plan, expected[r.case_id]) for r in picked if r.case_id in expected}
    fields = sorted({f for s in cases.values() for f in s})
    means = {f: round(sum(s[f] for s in cases.values()) / len(cases), 4) for f in fields} if cases else {}
    usage = sum((Counter(r.usage) for r in picked), Counter())
    summary: dict[str, Any] = {
        "timestamp": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"), "commit": _git_commit(), "model": model,
        "split": split, "run_dir": str(run_dir), "n_cases": len(picked), "missing": len(case_ids) - len(picked),
        "headline": round(sum(means[f] for f in ACCURACY_FIELDS) / len(ACCURACY_FIELDS), 4) if cases else None,
        "fields": means, "flagged": sum(r.flagged for r in picked), "retries": sum(r.retries for r in picked),
        "violations_by_type": dict(sorted(Counter(v.type for r in picked for v in r.violations).items())),
        "cost_usd": round(sum(r.cost_usd for r in picked), 4), "usage": dict(usage),
        "seconds_mean": round(sum(r.seconds for r in picked) / len(picked), 1) if picked else 0.0,
        "tests_without_creative": sum(_test_without_creative(r.plan) for r in picked),
        "rationale_ids": sum(bool(RECORD_ID.search(r.plan.rationale)) for r in picked),
        "rationale_tool_names": sum(bool(TOOL_NAME.search(r.plan.rationale)) for r in picked),
        "rationale_chars_median": statistics.median(len(r.plan.rationale) for r in picked) if picked else 0}
    if split != "holdout":  # holdout history is aggregate-only: no per-case scores are ever written for it
        summary["cases"] = cases
    if history_dir is not None:
        history_dir.mkdir(parents=True, exist_ok=True)
        stamp = summary["timestamp"].replace(":", "").replace("-", "")
        name = f"{stamp}_{model.replace('/', '-')}_{split}.json"
        (history_dir / name).write_text(json.dumps(summary, indent=1) + "\n", encoding="utf-8")
    return summary


def _arrow(field: str, before: float, after: float) -> str:
    if abs(after - before) < 1e-9:
        return "="
    if field in NEUTRAL:
        return "·"
    better = after < before if field in LOWER_IS_BETTER or field.startswith("v:") else after > before
    return "▲" if better else "▼"


def diff(prev: dict[str, Any], cur: dict[str, Any], per_case: bool = True) -> str:
    lines = ["| field | before | after | |", "|---|---|---|---|"]
    rows: list[tuple[str, float, float]] = []
    if prev.get("headline") is not None and cur.get("headline") is not None:
        rows.append(("headline", prev["headline"], cur["headline"]))
    for f in sorted(set(prev.get("fields", {})) | set(cur.get("fields", {}))):
        rows.append((f, prev.get("fields", {}).get(f, 0.0), cur.get("fields", {}).get(f, 0.0)))
    pv, cv = prev.get("violations_by_type", {}), cur.get("violations_by_type", {})
    for t in sorted(set(pv) | set(cv)):
        rows.append((f"v:{t}", pv.get(t, 0), cv.get(t, 0)))
    for k in ("flagged", "retries", "cost_usd", "tests_without_creative", "rationale_ids", "rationale_tool_names",
              "rationale_chars_median"):
        rows.append((f"v:{k}", prev.get(k, 0), cur.get(k, 0)))
    for f, a, b in rows:
        lines.append(f"| {f} | {a:.3f} | {b:.3f} | {_arrow(f, a, b)} |")
    changed = []
    for case_id in sorted(set(prev.get("cases", {})) & set(cur.get("cases", {}))):
        a, b = prev["cases"][case_id], cur["cases"][case_id]
        moves = [f"{f} {a[f]:.2f}→{b[f]:.2f}" for f in sorted(set(a) & set(b)) if abs(a[f] - b[f]) > 1e-9]
        if moves:
            changed.append(f"- {case_id}: " + ", ".join(moves))
    if not per_case:
        return "\n".join(lines + ["", "Per-case changes hidden (holdout is read in aggregate only)."])
    return "\n".join(lines + ["", "Per-case changes:"] + (changed or ["- none"]))


def latest_history(split: str, history_dir: Path = HISTORY_DIR, before: str | None = None) -> dict[str, Any] | None:
    files = sorted(p for p in history_dir.glob(f"*_{split}.json") if before is None or p.name < before)
    return json.loads(files[-1].read_text(encoding="utf-8")) if files else None
