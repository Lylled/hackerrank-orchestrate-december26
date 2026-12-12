"""Evaluator layer 1: deterministic checks of one plan against the store and the decider's tool trace.

Independent of the decider: it rebuilds the case's evidence from the store with its own ToolBox, reads only the
tool calls and results in the decider's trace (never its reasoning) and reuses the guards' pure check functions.
Each check returns {check, passed, detail}; CHECK_DIMENSION maps it to the judge dimension it can force to fail.
"""

from __future__ import annotations

import json
from typing import Any

from calculators import meets_limit, pooled
from guards import check_allocations, check_ids, check_metrics, check_test_costs
from schemas import Plan
from store import Request
from tools import ID_PATTERN, ToolBox

CHECK_DIMENSION = {
    "citations": "evidence", "cutoff": "evidence",
    "metrics": "reasoning", "test_costs": "reasoning", "comparisons": "reasoning",
    "budget": "decision", "allocations": "decision", "secondary_limit": "decision",
}
CHECKS = tuple(CHECK_DIMENSION)
BUNDLE_TOOLS = ("get_case_brief", "list_scopes", "list_ads", "get_performance", "get_ad_limits", "get_ab_tests",
                "get_candidates")
TOLERANCE = 0.5


def evidence_box(request: Request) -> ToolBox:
    """The evaluator's own read of everything visible for this case at its cutoff."""
    box = ToolBox(request)
    for name in BUNDLE_TOOLS:
        box.call(name, {})
    for d in box.store.deliveries():
        box.call("get_video_segments", {"delivery_id": d["delivery_id"]})
    return box


def trace_ids(trace: list[dict[str, Any]]) -> set[str]:
    return {i for e in trace if e.get("type") == "tool" for i in ID_PATTERN.findall(str(e.get("result", "")))}


def _result(name: str, problems: list[str]) -> dict[str, Any]:
    return {"check": name, "passed": not problems, "detail": "; ".join(problems[:5]) or "ok"}


def check_budget(request: Request, plan: Plan) -> list[str]:
    allocated = round(sum(a.allocation_usd for a in plan.allocations_json), 2)
    problems = []
    if allocated > request.budget_usd + TOLERANCE:
        problems.append(f"allocations ${allocated:g} exceed the budget ${request.budget_usd:g}")
    if abs(request.budget_usd - allocated - plan.unallocated_budget_usd) > TOLERANCE:
        problems.append(f"unallocated ${plan.unallocated_budget_usd:g} != budget - allocations "
                        f"${request.budget_usd - allocated:g}")
    return problems


def check_secondary_limit(request: Request, plan: Plan, box: ToolBox) -> list[str]:
    """Every funded pair has a confirmed primary result and a confirmed secondary value within the limit."""
    problems = []
    for a in plan.allocations_json:
        if a.allocation_usd <= 0:
            continue
        pair = f"{a.ad_variant_id} in {a.scope.scope_id}"
        ids = [d["delivery_id"] for d in box.store.deliveries()
               if d["ad_id"] == a.ad_variant_id and d["scope_id"] == a.scope.scope_id and not d["is_peer"]]
        if not ids:
            problems.append(f"{pair} is funded without delivery evidence")
            continue
        pool = pooled(box.store, ids, request.success_event, request.secondary_metric)
        sec = pool["secondary"]
        if sec["status"] != "confirmed" or not meets_limit(sec["value"], request.secondary_operator,
                                                           request.secondary_limit_pct):
            problems.append(f"{pair} is funded but its {request.secondary_metric} is {sec['value']} "
                            f"({sec['status']}), limit {request.secondary_operator} {request.secondary_limit_pct}")
        primary_status = pool["cost_per_outcome"]["status"]
        if primary_status != "confirmed":
            problems.append(f"{pair} is funded but its {request.success_event} result is {primary_status}")
    return problems


def check_comparisons(plan: Plan, box: ToolBox) -> list[str]:
    """An analyzed comparison names an A/B test of this case and only that test's arms."""
    tests: dict[str, set[str]] = {}
    for row in box.store.ab_tests():
        tests.setdefault(row["comparison_id"], set()).add(row["arm_id"])
    problems = []
    for comp in plan.comparisons_json:
        if comp.status != "analyzed":
            continue
        if comp.comparison_id not in tests:
            problems.append(f"analyzed comparison {comp.comparison_id} is not an A/B test of this case")
        elif not set(comp.arms) <= tests[comp.comparison_id]:
            problems.append(f"{comp.comparison_id}: arms {sorted(set(comp.arms) - tests[comp.comparison_id])} "
                            "are not arms of that test")
    return problems


def check_cutoff(request: Request, plan: Plan, box: ToolBox) -> list[str]:
    """Every record ID the plan mentions is visible for this case at its cutoff (right campaign, right date)."""
    visible = box.retrieved_ids | {request.case_id, request.campaign_id}
    mentioned = set(ID_PATTERN.findall(json.dumps(plan.model_dump(mode="json"))))
    proposed = {a for c in plan.comparisons_json if c.status == "proposed" for a in c.arms}
    return [f"{i} is not visible for this case at {request.as_of}" for i in sorted(mentioned - visible - proposed)]


def run_checks(request: Request, plan: Plan, trace: list[dict[str, Any]],
               box: ToolBox | None = None) -> list[dict[str, Any]]:
    box = box or evidence_box(request)
    retrieved = trace_ids(trace)
    found = {
        "citations": [v.detail for v in check_ids(plan, request, retrieved)],
        "cutoff": check_cutoff(request, plan, box),
        "metrics": [v.detail for v in check_metrics(plan, request, box)],
        "test_costs": [v.detail for v in check_test_costs(plan, request)],
        "comparisons": check_comparisons(plan, box),
        "budget": check_budget(request, plan),
        "allocations": [v.detail for v in check_allocations(plan, box)],
        "secondary_limit": check_secondary_limit(request, plan, box),
    }
    assert set(found) == set(CHECKS)
    return [_result(name, found[name]) for name in CHECKS]

