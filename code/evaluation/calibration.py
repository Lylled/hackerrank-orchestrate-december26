"""Evaluator calibration: deliberately broken copies of a good plan, each breaking one rule the evaluator must catch."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Any

from calculators import allowed_caps, meets_limit, pooled
from evaluation.checks import evidence_box, run_checks
from evaluation.judge import RANK, JudgeAnswer, Verdict, apply_checks, judge
from llm import LLM, BudgetExceeded, QuotaExhausted
from schemas import Allocation, EvidenceRef, Plan, ScopeRef
from store import Request, Store

FAKE_REPORT_ID = "outcome-report_99999999"
BREAK_DIMENSION = {"over_cap": "decision", "pending_secondary_funded": "decision", "fake_id": "evidence",
                   "wrong_metric": "reasoning"}


def _over_cap(plan: Plan, store: Store) -> Plan | None:
    caps = allowed_caps(store)
    for i, a in enumerate(plan.allocations_json):
        cap = caps.get((a.ad_variant_id, a.scope.scope_id))
        if cap is not None and cap != float("inf"):
            allocations = list(plan.allocations_json)
            allocations[i] = a.model_copy(update={"allocation_usd": round(cap + 500, 2)})
            return plan.model_copy(update={"allocations_json": allocations})
    return None


def _pending_secondary_funded(plan: Plan, store: Store, request: Request) -> Plan | None:
    """Fund a pair whose secondary value is not confirmed within the limit, keeping the budget consistent."""
    for d in store.deliveries():
        if d["is_peer"] or d["scope_id"] not in {s["scope_id"] for s in store.scopes() if s["eligible"]}:
            continue
        sec = pooled(store, [d["delivery_id"]], request.success_event, request.secondary_metric)["secondary"]
        if sec["status"] == "confirmed" and meets_limit(sec["value"], request.secondary_operator,
                                                        request.secondary_limit_pct):
            continue
        extra = Allocation(ad_variant_id=d["ad_id"], scope=ScopeRef(scope_id=d["scope_id"]), allocation_usd=1)
        return plan.model_copy(update={"allocations_json": [*plan.allocations_json, extra],
                                       "unallocated_budget_usd": plan.unallocated_budget_usd - 1})
    return None


def _fake_id(plan: Plan) -> Plan:
    ref = EvidenceRef(source_id=FAKE_REPORT_ID, detail="conversion count supporting the funded pair")
    return plan.model_copy(update={"evidence_refs_json": [*plan.evidence_refs_json, ref]})


def _wrong_metric(plan: Plan) -> Plan | None:
    for i, m in enumerate(plan.decision_metrics_json):
        if isinstance(m.primary.value, (int, float)) and m.primary.value:
            metrics = list(plan.decision_metrics_json)
            primary = m.primary.model_copy(update={"value": round(m.primary.value * 1.5 + 1, 2)})
            metrics[i] = m.model_copy(update={"primary": primary})
            return plan.model_copy(update={"decision_metrics_json": metrics})
    return None


def broken_variants(plan: Plan, request: Request) -> list[tuple[str, Plan]]:
    """(name, broken plan) for every break that applies to this case."""
    store = Store(request)
    variants = {"over_cap": _over_cap(plan, store), "pending_secondary_funded": _pending_secondary_funded(
        plan, store, request), "fake_id": _fake_id(plan), "wrong_metric": _wrong_metric(plan)}
    return [(name, p) for name, p in variants.items() if p is not None]


def _with_checks(verdict: Verdict, checks: list[dict[str, Any]]) -> str:
    """The verdict the evaluator would give with its code checks applied to the judge-only answer."""
    if verdict.evidence is None or verdict.reasoning is None or verdict.decision is None:
        return "needs_review"
    answer = JudgeAnswer(evidence=verdict.evidence, reasoning=verdict.reasoning, decision=verdict.decision)
    dims, _ = apply_checks(answer, checks)
    return max((d.verdict for d in dims.values()), key=RANK.__getitem__)


def _calibrate_case(request: Request, worked: Plan, llm: LLM) -> list[dict[str, Any]]:
    box = evidence_box(request)
    trace = [{"type": "tool", **e} for e in box.trace]  # worked answers have no trace: assume full retrieval
    rows = []
    for variant, plan in [("worked", worked), *broken_variants(worked, request)]:
        try:
            verdict = judge(request, plan, trace, [], llm, box=box)  # judge only: it must find the break itself
        except (BudgetExceeded, QuotaExhausted) as exc:
            print(f"Stopped at {request.case_id} {variant}: {type(exc).__name__}: {exc}")
            break
        dim = BREAK_DIMENSION.get(variant)
        dim_verdict = getattr(verdict, dim) if dim else None
        rows.append({"case_id": request.case_id, "variant": variant, "dimension": dim,
                     "expected": dim or "pass", "judge_only": verdict.overall,
                     "judge_only_dimension": dim_verdict.verdict if dim_verdict else None,
                     "with_checks": _with_checks(verdict, run_checks(request, plan, trace, box)),
                     "summary": verdict.summary, "cost_usd": verdict.cost_usd})
    return rows


def run_calibration(requests: list[Request], worked: dict[str, Plan], llm: LLM,
                    workers: int = 4) -> list[dict[str, Any]]:
    """Judge every worked plan and its broken variants without the code checks, then with them applied."""
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        per_case = list(pool.map(lambda r: _calibrate_case(r, worked[r.case_id], llm), requests))
    return [row for rows in per_case for row in rows]
