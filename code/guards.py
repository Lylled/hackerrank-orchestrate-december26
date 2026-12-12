"""Code guards on a model's plan: hallucination control, hard constraints, safe fallback.

Each check_* function is public so the evaluator can reuse it. Violation types are fixed and
counted as telemetry: schema, nonexistent_id (fabricated record ID), non_record_source (tool name,
calculation, description or placeholder where a record ID belongs), unretrieved_id, metric_mismatch,
invalid_allocation, test_cost_mismatch, missing_rationale, unsupported_reason (a departure from the code's
suggested allocation without a reason from the closed list that the data confirms).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError

from calculators import allocation_errors, allowed_caps, candidates, meets_limit, objective_metric, pooled
from schemas import DecisionMetric, EvidenceRef, MetricBlock, Plan, ScopeRef, SecondaryBlock
from store import Request, all_source_ids
from tools import ID_PATTERN, ToolBox

MIN_RATIONALE_CHARS = 40
TOLERANCE = 0.02
_KNOWN_IDS: set[str] = set()


@dataclass(frozen=True)
class Violation:
    type: str
    detail: str


def known_ids(request: Request) -> set[str]:
    if not _KNOWN_IDS:
        _KNOWN_IDS.update(all_source_ids())
    return _KNOWN_IDS | {request.case_id, request.campaign_id}


def check(plan_json: dict[str, Any], request: Request, toolbox: ToolBox) -> tuple[Plan | None, list[Violation]]:
    data = dict(plan_json)
    deviations = data.pop("deviations_from_suggestion", None) or []
    data.setdefault("unallocated_budget_usd", 0)  # always recomputed by finalize()
    rationale = data.get("rationale")
    if not isinstance(rationale, str) or len(rationale.strip()) < MIN_RATIONALE_CHARS:
        data["rationale"] = "placeholder rationale long enough to validate the remaining fields"
        short = [Violation("missing_rationale", f"rationale must explain the plan in at least {MIN_RATIONALE_CHARS} "
                                                "characters, citing the deciding evidence")]
    else:
        short = []
    try:
        plan = Plan.model_validate(data)
    except ValidationError as exc:
        return None, [Violation("schema", f"{'.'.join(map(str, e['loc']))}: {e['msg']}") for e in exc.errors()]
    violations = [*short, *check_ids(plan, request, toolbox.retrieved_ids), *check_metrics(plan, request, toolbox),
                  *check_allocations(plan, toolbox), *check_test_costs(plan, request),
                  *check_deviations(plan, deviations, request, toolbox), *check_rationale_length(plan.rationale)]
    return plan, violations


# Anchored to the 27 dev worked answers (median 3 sentences, at most 4, longest 249 characters) with headroom for
# multi-part requests; holdout answers are never used to set or test this rule.
MAX_RATIONALE_SENTENCES = 4
MAX_RATIONALE_CHARS = 450


def check_rationale_length(rationale: str) -> list[Violation]:
    """Style rule: the rationale is a brief client-facing answer. Sentences end at . ! or ? followed by a space."""
    sentences = [s for s in re.split(r"(?<=[.!?])\s+", rationale.strip()) if s]
    if len(sentences) <= MAX_RATIONALE_SENTENCES and len(rationale) <= MAX_RATIONALE_CHARS:
        return []
    return [Violation("rationale_too_long",
                      f"rationale has {len(sentences)} sentences and {len(rationale)} characters; keep it to at most "
                      f"3 sentences: the decision with its deciding numbers, how it fits the budget and limit, and "
                      f"what would change any unallocated part")]


def _structured_ids(plan: Plan) -> list[str]:
    ids: list[str | None] = []
    for a in plan.allocations_json:
        ids += [a.ad_variant_id, a.scope.scope_id]
    for m in plan.decision_metrics_json:
        ids += [m.ad_variant_id, m.scope.scope_id]
    for c in plan.creative_recommendations_json:
        ids += [c.ad_variant_id, (c.model_extra or {}).get("source_id")]
    for comp in plan.comparisons_json:
        ids.append(comp.comparison_id)
        if comp.status == "analyzed":
            ids += comp.arms
    ids += [e.source_id for e in plan.evidence_refs_json]
    return [i for i in ids if isinstance(i, str)]


SOURCE_HINT = ("source_id must be exactly one record ID as a tool returned it (for example outcome-report_90012 or "
               "ab-test_90003); put tool names, calculations and explanations in detail or the rationale")


def check_ids(plan: Plan, request: Request, retrieved: set[str]) -> list[Violation]:
    known = known_ids(request)
    structured = set(_structured_ids(plan))
    proposed_arm_ids = {a for c in plan.comparisons_json if c.status == "proposed" for a in c.arms
                        if ID_PATTERN.fullmatch(a)}
    shaped = {i for i in structured if ID_PATTERN.fullmatch(i)}
    text_ids = set(ID_PATTERN.findall(json.dumps(plan.model_dump(mode="json")))) - proposed_arm_ids
    violations = [Violation("non_record_source", f"'{i}' is not a record ID: {SOURCE_HINT}")
                  for i in sorted(structured - shaped)]
    mentioned = shaped | text_ids
    violations += [Violation("nonexistent_id", f"{i} does not exist in the dataset") for i in sorted(mentioned)
                   if i not in known]
    violations += [Violation("unretrieved_id", f"{i} was cited but never returned by a tool in this case")
                   for i in sorted(mentioned) if i in known and i not in retrieved]
    for comp in plan.comparisons_json:
        if comp.status == "analyzed" and comp.comparison_id is None:
            violations.append(Violation("non_record_source", "an analyzed comparison needs the ab-test ID returned "
                                        "by get_ab_tests; if no completed comparison exists, leave it out"))
    for arm in sorted(proposed_arm_ids):
        violations.append(Violation("non_record_source", f"proposed test arm '{arm}' looks like a recorded arm; "
                                    "describe new arms in words (for example 'current copy')"))
    return violations


def _expected_pair(request: Request, toolbox: ToolBox, ad: str, scope: str) -> dict[str, Any] | None:
    ids = [d["delivery_id"] for d in toolbox.store.deliveries()
           if d["ad_id"] == ad and d["scope_id"] == scope and not d["is_peer"]]
    return pooled(toolbox.store, ids, request.success_event, request.secondary_metric) if ids else None


def _differs(got: float | int | None, expected: float | None) -> bool:
    if got is None or expected is None:
        return got is not expected
    return abs(float(got) - expected) > TOLERANCE


def check_metrics(plan: Plan, request: Request, toolbox: ToolBox) -> list[Violation]:
    violations: list[Violation] = []
    for m in plan.decision_metrics_json:
        pair = f"{m.ad_variant_id} in {m.scope.scope_id}"
        expected = _expected_pair(request, toolbox, m.ad_variant_id, m.scope.scope_id)
        if expected is None:
            if m.primary.value is not None or m.secondary.value is not None:
                violations.append(Violation("metric_mismatch", f"{pair}: no delivery data, values must be null"))
            continue
        primary, sec = objective_metric(expected, request), expected["secondary"]
        if m.primary.name == primary["name"] and _differs(m.primary.value, primary["value"]):
            violations.append(Violation("metric_mismatch", f"{pair}: primary {m.primary.name} {m.primary.value} != "
                                                           f"computed {primary['value']} ({primary['status']})"))
        if m.secondary.name == request.secondary_metric:
            limit_ok = meets_limit(sec["value"], request.secondary_operator, request.secondary_limit_pct)
            if _differs(m.secondary.value, sec["value"]) or m.secondary.status != sec["status"]:
                violations.append(Violation("metric_mismatch", f"{pair}: secondary {m.secondary.value} "
                                            f"({m.secondary.status}) != computed {sec['value']} ({sec['status']})"))
            elif m.secondary.meets_limit is not limit_ok:
                violations.append(Violation("metric_mismatch", f"{pair}: meets_limit {m.secondary.meets_limit} "
                                                               f"!= computed {limit_ok}"))
    return violations


def check_allocations(plan: Plan, toolbox: ToolBox) -> list[Violation]:
    raw = [a.model_dump(mode="json") for a in plan.allocations_json]
    return [Violation("invalid_allocation", e) for e in allocation_errors(toolbox.store, raw)]


def _allocated(plan: Plan) -> float:
    return round(sum(a.allocation_usd for a in plan.allocations_json), 2)


def check_test_costs(plan: Plan, request: Request) -> list[Violation]:
    available = round(request.budget_usd - _allocated(plan), 2)
    violations: list[Violation] = []
    for comp in plan.comparisons_json:
        extra = comp.model_extra or {}
        if comp.status != "proposed" or "estimated_cost_usd" not in extra:
            continue
        if extra.get("available_for_test_usd") is not None and _differs(extra["available_for_test_usd"], available):
            got = extra["available_for_test_usd"]
            violations.append(Violation("test_cost_mismatch",
                                        f"available_for_test_usd {got} != budget left after rollout {available}"))
        fits = isinstance(extra["estimated_cost_usd"], (int, float)) and extra["estimated_cost_usd"] <= available
        if extra.get("fits_budget") is not None and extra["fits_budget"] is not fits:
            violations.append(Violation("test_cost_mismatch", f"fits_budget {extra['fits_budget']} != {fits}"))
    return violations


def finalize(plan: Plan, request: Request, toolbox: ToolBox | None = None) -> Plan:
    """Code-owned fields: unallocated budget and the test-budget fields derived from it; with a toolbox also the
    decision metrics (every client pair in an eligible scope) and the provenance of those metrics in the evidence,
    the ad behind each creative recommendation, and no citations of ineligible scopes (the rationale explains those;
    worked answers never cite them)."""
    available = round(request.budget_usd - _allocated(plan), 2)
    comparisons = []
    for comp in plan.comparisons_json:
        extra = comp.model_extra or {}
        if comp.status == "proposed" and isinstance(extra.get("estimated_cost_usd"), (int, float)):
            comp = comp.model_copy(update={"available_for_test_usd": available,
                                           "fits_budget": extra["estimated_cost_usd"] <= available})
        comparisons.append(comp)
    update: dict[str, Any] = {"unallocated_budget_usd": available, "comparisons_json": comparisons}
    if toolbox is not None:
        metrics = computed_metrics(request, toolbox)
        update["decision_metrics_json"] = metrics
        merged = _merge_refs(plan.evidence_refs_json, provenance_refs(plan, request, toolbox, metrics)
                             + creative_ad_refs(plan, toolbox))
        ineligible = {s["scope_id"] for s in toolbox.store.scopes() if not s["eligible"]}
        update["evidence_refs_json"] = [r for r in merged if r.source_id not in ineligible]
    return plan.model_copy(update=update)


def creative_ad_refs(plan: Plan, toolbox: ToolBox) -> list[EvidenceRef]:
    """The ad record behind each creative recommendation, only if the model retrieved it in this case."""
    ads = dict.fromkeys(c.ad_variant_id for c in plan.creative_recommendations_json)
    return [EvidenceRef(source_id=ad, detail=f"{ad}: the creative the recommendation changes")
            for ad in ads if ad in toolbox.retrieved_ids]


def _merge_refs(model_refs: list[EvidenceRef], code_refs: list[EvidenceRef]) -> list[EvidenceRef]:
    merged, seen = list(model_refs), {r.source_id for r in model_refs}
    for ref in code_refs:
        if ref.source_id not in seen:
            merged.append(ref)
            seen.add(ref.source_id)
    return merged


def provenance_refs(plan: Plan, request: Request, toolbox: ToolBox, metrics: list[DecisionMetric]) -> list[EvidenceRef]:
    """The records the computed metrics rest on: the request, every reported pair's outcome and secondary reports,
    and the funded pairs' deliveries and scopes."""
    store = toolbox.store
    reported = {(m.ad_variant_id, m.scope.scope_id) for m in metrics}
    funded = {(a.ad_variant_id, a.scope.scope_id) for a in plan.allocations_json}
    refs = [EvidenceRef(source_id=request.case_id, detail="the request: budget, objective, secondary limit, cutoff")]
    for d in sorted(store.deliveries(), key=lambda d: d["delivery_id"]):
        pair = (d["ad_id"], d["scope_id"])
        if d["is_peer"] or pair not in reported:
            continue
        where = f"{d['ad_id']} in {d['scope_id']}"
        out = store.outcome_reports(d["delivery_id"]).get(request.success_event)
        sec = store.secondary_reports(d["delivery_id"]).get(request.secondary_metric)
        if out:
            refs.append(EvidenceRef(source_id=out["report_id"], detail=f"{request.success_event} for {where}: "
                                                                       f"{out['count']} ({out['status']})"))
        if sec:
            refs.append(EvidenceRef(source_id=sec["report_id"], detail=f"{request.secondary_metric} counts for "
                                                                       f"{where} ({sec['status']})"))
        if pair in funded:
            refs.append(EvidenceRef(source_id=d["delivery_id"], detail=f"delivery of funded {where}: "
                                                                       f"${d['spend_usd']} spend"))
    for scope in sorted({s for _, s in funded}):
        refs.append(EvidenceRef(source_id=scope, detail="eligible scope funded in this plan, with its spend cap"))
    return refs


def computed_metrics(request: Request, toolbox: ToolBox) -> list[DecisionMetric]:
    """Decision metrics for every client ad x scope in an eligible scope, straight from the calculators."""
    eligible = {s["scope_id"] for s in toolbox.store.scopes() if s["eligible"]}
    pairs = sorted({(d["ad_id"], d["scope_id"]) for d in toolbox.store.deliveries()
                    if not d["is_peer"] and d["scope_id"] in eligible})
    metrics = []
    for ad, scope in pairs:
        pool = _expected_pair(request, toolbox, ad, scope)
        assert pool is not None
        primary, sec = objective_metric(pool, request), pool["secondary"]
        metrics.append(DecisionMetric(  # type: ignore[call-arg]  # extra fields allowed by schema
            ad_variant_id=ad, scope=ScopeRef(scope_id=scope), spend_usd=pool["spend_usd"],
            qualifying_outcomes=pool["outcomes"],
            primary=MetricBlock(**primary),
            secondary=SecondaryBlock(name=request.secondary_metric, value=sec["value"], unit="percent",
                                     status=sec["status"], operator=request.secondary_operator,  # type: ignore[arg-type]
                                     limit=request.secondary_limit_pct,
                                     meets_limit=meets_limit(sec["value"], request.secondary_operator,
                                                             request.secondary_limit_pct))))
    return metrics


def fallback(request: Request, violations: list[Violation], partial: Plan | None, toolbox: ToolBox) -> Plan:
    """Safe plan after failed retries: keep allocations only if valid, metrics from code, no unverified claims."""
    keep = partial is not None and not check_allocations(partial, toolbox) and not any(
        v.type in ("invalid_allocation", "metric_mismatch") for v in violations)
    allocations = partial.allocations_json if keep and partial is not None else []
    types = sorted({v.type for v in violations}) or ["no valid plan produced"]
    known = known_ids(request)
    detail = "; ".join(v.detail for v in violations[:3]) or "the agent did not return a usable plan"
    # Never repeat a made-up ID into the output (it may come from untrusted text or the model's own invention).
    detail = ID_PATTERN.sub(lambda m: m.group(0) if m.group(0) in known else "an unknown record", detail)
    rationale = (f"Flagged for review: {', '.join(types)}. {detail}. Budget left unallocated until a reviewer "
                 "confirms which eligible ad and scope have a confirmed primary result and a secondary metric "
                 "within the limit.")
    plan = Plan(allocations_json=allocations, unallocated_budget_usd=0,
                decision_metrics_json=computed_metrics(request, toolbox), creative_recommendations_json=[],
                comparisons_json=[], evidence_refs_json=[], rationale=rationale)
    return finalize(plan, request, toolbox)


REASON_CODES = {
    "request_rule": "the request or brief requires it; give 'quote' copied word for word from it",
    "pending_evidence": "a better option's report is still pending; give 'source_id' of that pending report",
    "budget_used": "the budget is fully allocated",
    "cap_or_ad_limit": "the pair is funded exactly at its cap",
}


def _norm(text: str) -> str:
    text = text.lower().replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    return " ".join(text.split())


def _pending_report_ids(request: Request, toolbox: ToolBox) -> set[str]:
    ids = set()
    for d in toolbox.store.deliveries():
        for rep in (toolbox.store.outcome_reports(d["delivery_id"]).get(request.success_event),
                    toolbox.store.secondary_reports(d["delivery_id"]).get(request.secondary_metric)):
            if rep and rep["status"] == "pending":
                ids.add(rep["report_id"])
    return ids


def check_deviations(plan: Plan, deviations: Any, request: Request, toolbox: ToolBox) -> list[Violation]:
    """Every pair where the plan differs from candidates()' suggestion needs a reason the data confirms."""
    if not isinstance(deviations, list):
        return [Violation("unsupported_reason", "deviations_from_suggestion must be a list")]
    suggested = {(a["ad_variant_id"], a["scope"]["scope_id"]): float(a["allocation_usd"])
                 for a in candidates(toolbox.store)["suggested_allocations"]}
    planned = {(a.ad_variant_id, a.scope.scope_id): float(a.allocation_usd) for a in plan.allocations_json}
    reasons = {(str(d.get("ad_variant_id")), str(d.get("scope_id"))): d for d in deviations if isinstance(d, dict)}
    caps = allowed_caps(toolbox.store)
    total = sum(planned.values())
    source_text = _norm(request.question + " " + toolbox.store.brief())
    violations = []
    for pair in sorted(set(suggested) | set(planned)):
        got, want = planned.get(pair, 0.0), suggested.get(pair, 0.0)
        if abs(got - want) <= 0.5:
            continue
        where = f"{pair[0]} in {pair[1]} (${got:g} planned, ${want:g} suggested)"
        entry = reasons.get(pair)
        code = entry.get("reason") if entry else None
        if entry is None:
            problem = "differs from the suggestion without a listed reason"
        elif code not in REASON_CODES:
            problem = f"reason '{code}' is not one of {sorted(REASON_CODES)}"
        elif code == "request_rule" and (not isinstance(entry.get("quote"), str) or len(entry["quote"].strip()) < 8
                                         or _norm(entry["quote"]) not in source_text):
            problem = "request_rule needs a quote copied word for word from the request or brief"
        elif code == "pending_evidence" and (entry.get("source_id") not in _pending_report_ids(request, toolbox)
                                             or entry.get("source_id") not in toolbox.retrieved_ids):
            problem = "pending_evidence needs the source_id of a pending report you retrieved"
        elif code == "budget_used" and total < request.budget_usd - 0.5:
            problem = f"budget_used, but only ${total:g} of ${request.budget_usd:g} is allocated"
        elif code == "cap_or_ad_limit" and abs(got - caps.get(pair, -1.0)) > 0.5:
            problem = f"cap_or_ad_limit, but the pair's cap is ${caps.get(pair, 0.0):g}"
        else:
            continue
        violations.append(Violation("unsupported_reason", f"{where}: {problem}. Allowed reasons: " +
                                    "; ".join(f"{k} ({v})" for k, v in REASON_CODES.items())))
    return violations
