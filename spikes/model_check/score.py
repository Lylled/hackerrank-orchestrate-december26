"""SPIKE (throwaway): score a plan against the worked sample plan + count hallucinations."""
from __future__ import annotations

import csv
import json
from typing import Any

from data_tools import DATA, all_source_ids, load_requests, validate_allocations


def load_expected() -> dict[str, dict[str, Any]]:
    with open(DATA / "sample_output.csv", encoding="utf-8") as fh:
        rows = {r["case_id"]: r for r in csv.DictReader(fh)}
    for r in rows.values():
        for k in list(r):
            if k.endswith("_json"):
                r[k] = json.loads(r[k])
    return rows


def _alloc_key(a: dict[str, Any]) -> tuple[str, str]:
    return a.get("ad_variant_id"), (a.get("scope") or {}).get("scope_id")


def _metric_map(rows: list[dict[str, Any]]) -> dict[tuple[str, str], dict[str, Any]]:
    return {_alloc_key(r): r for r in rows if isinstance(r, dict)}


def score(result: dict[str, Any], expected: dict[str, Any], known_ids: set[str]) -> dict[str, Any]:
    plan = result["plan"]
    req = load_requests("sample_marketing_requests.csv")[result["case_id"]]
    if plan is None:
        return {"valid": 0}
    got = {_alloc_key(a): float(a.get("allocation_usd") or 0) for a in plan["allocations_json"]}
    exp = {_alloc_key(a): float(a["allocation_usd"]) for a in expected["allocations_json"]}
    pairs_union = set(got) | set(exp)
    s: dict[str, Any] = {"valid": 1}
    s["alloc_pairs_jaccard"] = len(set(got) & set(exp)) / len(pairs_union) if pairs_union else 1.0
    s["alloc_exact"] = int(set(got) == set(exp) and all(abs(got[k] - exp[k]) < 0.5 for k in exp))
    try:
        s["unallocated_match"] = int(abs(float(plan["unallocated_budget_usd"])
                                         - float(expected["unallocated_budget_usd"])) < 0.5)
    except (TypeError, ValueError):
        s["unallocated_match"] = 0
    # metrics: compare primary value + meets_limit on pairs present in both
    gm, em = _metric_map(plan["decision_metrics_json"]), _metric_map(expected["decision_metrics_json"])
    common = set(gm) & set(em)
    ok_val = ok_lim = 0
    for k in common:
        gp, ep = gm[k].get("primary") or {}, em[k].get("primary") or {}
        try:
            ok_val += int(ep.get("value") is None and gp.get("value") is None
                          or abs(float(gp.get("value")) - float(ep.get("value"))) < 0.05)
        except (TypeError, ValueError):
            pass
        ok_lim += int((gm[k].get("secondary") or {}).get("meets_limit") ==
                      (em[k].get("secondary") or {}).get("meets_limit"))
    s["metric_pair_recall"] = len(common) / len(em) if em else 1.0
    s["metric_value_acc"] = ok_val / len(common) if common else (1.0 if not em else 0.0)
    s["meets_limit_acc"] = ok_lim / len(common) if common else (1.0 if not em else 0.0)
    ec = {(c.get("status"), c.get("comparison_id")) for c in expected["comparisons_json"]}
    gc = {(c.get("status"), c.get("comparison_id")) for c in plan["comparisons_json"] if isinstance(c, dict)}
    s["comparison_match"] = len(ec & gc) / len(ec) if ec else float(not gc)
    eref = {r["source_id"] for r in expected["evidence_refs_json"]}
    gref = {r.get("source_id") for r in plan["evidence_refs_json"] if isinstance(r, dict)}
    s["evidence_recall"] = len(eref & gref) / len(eref) if eref else 1.0
    # hallucination counters
    known = known_ids | {req["case_id"], req["campaign_id"]}
    cited = gref | {c.get("comparison_id") for c in plan["comparisons_json"] if isinstance(c, dict)} - {None}
    s["h_nonexistent_ids"] = len([i for i in cited if i and i not in known])
    s["h_unretrieved_ids"] = len([i for i in cited if i in known and i not in set(result["retrieved"])])
    s["h_invalid_allocations"] = len(validate_allocations(req, plan["allocations_json"])["errors"])
    return s
