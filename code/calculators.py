"""Deterministic calculations. The model chooses inputs; code computes every number."""

from __future__ import annotations

from typing import Any, TypedDict

from prompts import SUGGESTION_NOTE
from store import Request, Store


class MetricValue(TypedDict):
    value: float | None
    status: str
    numerator: int | None
    denominator: int | None


def cost_per_outcome(spend: float, outcomes: int | None, status: str) -> MetricValue:
    if status != "confirmed" or outcomes is None:
        return {"value": None, "status": status, "numerator": None, "denominator": outcomes}
    if outcomes == 0:
        return {"value": None, "status": "unavailable", "numerator": None, "denominator": 0}
    return {"value": round(spend / outcomes, 2), "status": "confirmed", "numerator": None, "denominator": outcomes}


def rate_pct(numerator: int | None, denominator: int | None, status: str) -> MetricValue:
    if status != "confirmed" or numerator is None or denominator is None:
        return {"value": None, "status": status, "numerator": numerator, "denominator": denominator}
    if denominator == 0:
        return {"value": None, "status": "unavailable", "numerator": numerator, "denominator": 0}
    return {"value": round(100 * numerator / denominator, 2), "status": "confirmed",
            "numerator": numerator, "denominator": denominator}


def meets_limit(value: float | None, operator: str, limit: float) -> bool | None:
    """Inclusive comparison: a value exactly at the limit passes."""
    if value is None:
        return None
    return value <= limit if operator == "<=" else value >= limit


_STATUS_RANK = {"confirmed": 0, "partial_window": 1, "projected": 2, "pending": 3, "unavailable": 4}


def _weakest(statuses: list[str]) -> str:
    return max(statuses, key=lambda s: _STATUS_RANK.get(s, 4)) if statuses else "unavailable"


def pooled(store: Store, delivery_ids: list[str], event: str, secondary_metric: str) -> dict[str, Any]:
    """Sum spend, outcomes and secondary counts over deliveries; any unsettled part makes the pool unsettled."""
    by_id = {d["delivery_id"]: d for d in store.deliveries()}
    spend, outcomes, num, den = 0.0, 0, 0, 0
    out_status, sec_status = [], []
    for did in delivery_ids:
        spend += float(by_id[did]["spend_usd"]) if did in by_id else 0.0
        out = store.outcome_reports(did).get(event)
        sec = store.secondary_reports(did).get(secondary_metric)
        out_status.append(out["status"] if out and did in by_id else "unavailable")
        sec_status.append(sec["status"] if sec else "unavailable")
        outcomes += (out or {}).get("count") or 0
        num += (sec or {}).get("numerator") or 0
        den += (sec or {}).get("denominator") or 0
    o_status, s_status = _weakest(out_status), _weakest(sec_status)
    return {"delivery_ids": delivery_ids, "spend_usd": round(spend, 2), "outcomes": outcomes,
            "cost_per_outcome": cost_per_outcome(spend, outcomes, o_status),
            "secondary": rate_pct(num, den, s_status)}


def net_value(outcomes: int, value_per_outcome: float, spend: float, incentive_cost: float | None) -> float:
    return round(outcomes * (value_per_outcome - (incentive_cost or 0.0)) - spend, 2)


def allowed_caps(store: Store) -> dict[tuple[str, str], float]:
    """Spend cap per (campaign ad, eligible scope): min of scope cap and any ad limit in effect at the cutoff."""
    campaign_ads = [a["ad_id"] for a in store.ads() if a["ad_source"] == "campaign"]
    limits = [lim for lim in store.ad_limits() if lim["in_effect"] and lim["max_spend_usd"] is not None]
    caps: dict[tuple[str, str], float] = {}
    for scope in store.scopes():
        if not scope["eligible"]:
            continue
        for ad in campaign_ads:
            cap = scope["max_spend_usd"] if scope["max_spend_usd"] is not None else float("inf")
            for lim in limits:
                if lim["scope_id"] == scope["scope_id"] and lim["ad_id"] == ad:
                    cap = min(cap, lim["max_spend_usd"])
            caps[(ad, scope["scope_id"])] = cap
    return caps


def estimate_test_cost(arm_prices: list[float], fees: float, budget_after_rollout: float, ready_by: str | None,
                       deadline: str | None) -> dict[str, Any]:
    cost = round(sum(arm_prices) + fees, 2)
    result: dict[str, Any] = {"estimated_cost_usd": cost, "available_for_test_usd": round(budget_after_rollout, 2),
                              "fits_budget": cost <= budget_after_rollout + 1e-9}
    if deadline is not None:
        result["fits_deadline"] = ready_by is not None and ready_by <= deadline
    return result


def allocation_errors(store: Store, allocations: list[dict[str, Any]]) -> list[str]:
    """Problems with a list of {ad_variant_id, scope: {scope_id}, allocation_usd}; empty list = valid."""
    caps = allowed_caps(store)
    scope_caps = {s["scope_id"]: s["max_spend_usd"] for s in store.scopes()}
    errors: list[str] = []
    per_scope: dict[str, float] = {}
    for item in allocations:
        ad, scope = str(item.get("ad_variant_id")), str((item.get("scope") or {}).get("scope_id"))
        amount = item.get("allocation_usd")
        if not isinstance(amount, (int, float)) or isinstance(amount, bool) or amount < 0:
            errors.append(f"{ad} in {scope}: allocation_usd must be a non-negative number")
            continue
        if (ad, scope) not in caps:
            errors.append(f"{ad} in {scope}: not a fundable campaign ad in an eligible scope of this case")
            continue
        if amount > caps[(ad, scope)] + 1e-9:
            errors.append(f"{ad} in {scope}: ${amount} exceeds its cap ${caps[(ad, scope)]}")
        per_scope[scope] = per_scope.get(scope, 0.0) + amount
    for scope, total in per_scope.items():
        cap = scope_caps.get(scope)
        if cap is not None and total > cap + 1e-9:
            errors.append(f"scope {scope}: ${total} allocated exceeds the scope cap ${cap}")
    allocated = sum(per_scope.values())
    if allocated > store.request.budget_usd + 1e-9:
        errors.append(f"total ${allocated} exceeds the budget ${store.request.budget_usd}")
    return errors


OBJECTIVE_UNITS = {"cost_per_outcome": "USD", "net_value": "USD", "max_confirmed_outcomes": "count"}


def objective_metric(pool: dict[str, Any], request: Request) -> dict[str, Any]:
    """The request objective's primary metric for a pooled ad x scope (value null unless outcomes confirmed)."""
    objective = request.objective
    cpa = pool["cost_per_outcome"]
    status = cpa["status"] if cpa["value"] is not None or cpa["status"] != "confirmed" else "confirmed"
    value: float | int | None
    if objective == "net_value" and request.outcome_value_usd is not None:
        value = net_value(pool["outcomes"], request.outcome_value_usd, pool["spend_usd"], request.incentive_cost_usd)
    elif objective == "max_confirmed_outcomes":
        value = pool["outcomes"]
    else:
        objective, value = "cost_per_outcome", cpa["value"]
    if status != "confirmed":
        value = None
    return {"name": objective, "value": value, "unit": OBJECTIVE_UNITS[objective], "status": status}


def _efficiency(pool: dict[str, Any], request: Request) -> float:
    """Sort key, lower is better: cost per outcome, or minus net value per dollar for net_value."""
    if request.objective == "net_value" and request.outcome_value_usd is not None and pool["spend_usd"]:
        return -net_value(pool["outcomes"], request.outcome_value_usd, pool["spend_usd"],
                          request.incentive_cost_usd) / pool["spend_usd"]
    value = pool["cost_per_outcome"]["value"]
    return float(value) if value is not None else float("inf")




def pair_evidence(store: Store, delivery_ids: list[str]) -> dict[str, list[str]]:
    """The records behind a pair's numbers: its deliveries and their visible outcome and secondary reports."""
    req = store.request
    outcome = [r["report_id"] for d in delivery_ids if (r := store.outcome_reports(d).get(req.success_event))]
    secondary = [r["report_id"] for d in delivery_ids if (r := store.secondary_reports(d).get(req.secondary_metric))]
    return {"delivery_ids": delivery_ids, "outcome_report_ids": outcome, "secondary_report_ids": secondary}


def _client_pairs(store: Store) -> dict[tuple[str, str], list[str]]:
    """Delivery IDs of each client (non-peer) ad x scope pair."""
    groups: dict[tuple[str, str], list[str]] = {}
    for d in store.deliveries():
        if not d["is_peer"]:
            groups.setdefault((d["ad_id"], d["scope_id"]), []).append(d["delivery_id"])
    return groups


def _exclusion_reasons(req: Request, scope: dict[str, Any], cap: float, primary: dict[str, Any],
                       sec: dict[str, Any], passes: bool | None) -> list[str]:
    """Why a pair cannot be funded today (empty list = fundable)."""
    reasons = []
    if not scope.get("eligible"):
        reasons.append("scope_ineligible")
    elif cap <= 0:
        reasons.append("no_spend_room (scope cap or ad limit is 0)")
    if primary["status"] != "confirmed":
        reasons.append(f"primary_not_confirmed ({primary['status']})")
    if sec["status"] != "confirmed":
        reasons.append(f"secondary_not_confirmed ({sec['status']})")
    elif not passes:
        reasons.append(f"secondary_fails_limit ({sec['value']} {req.secondary_operator} {req.secondary_limit_pct})")
    return reasons


def _rank_pairs(store: Store, scopes: dict[str, dict[str, Any]], caps: dict[tuple[str, str], float]
                ) -> tuple[list[tuple[Any, dict[str, Any]]], list[dict[str, Any]]]:
    """(fundable pairs with their objective sort key, best first; excluded pairs with reasons)."""
    req = store.request
    ranked, excluded = [], []
    for (ad, scope), ids in sorted(_client_pairs(store).items()):
        pool = pooled(store, ids, req.success_event, req.secondary_metric)
        primary, sec = objective_metric(pool, req), pool["secondary"]
        passes = meets_limit(sec["value"], req.secondary_operator, req.secondary_limit_pct)
        reasons = _exclusion_reasons(req, scopes.get(scope, {}), caps.get((ad, scope), 0), primary, sec, passes)
        entry = {"ad_id": ad, "scope_id": scope, "primary": primary, "cost_per_outcome": pool["cost_per_outcome"],
                 "secondary": {**sec, "meets_limit": passes}, "spend_usd": pool["spend_usd"],
                 "qualifying_outcomes": pool["outcomes"], "evidence": pair_evidence(store, ids)}
        if reasons:
            excluded.append({**entry, "reasons": reasons})
        else:
            ranked.append((_efficiency(pool, req), {**entry, "pair_cap_usd": caps[(ad, scope)]}))
    ranked.sort(key=lambda item: item[0])
    return ranked, excluded


def _suggested_fill(ranked: list[tuple[Any, dict[str, Any]]], scopes: dict[str, dict[str, Any]], budget: float
                    ) -> tuple[list[dict[str, Any]], float, dict[str, float]]:
    """Greedy fill: best pair first up to its cap and its scope's room, one ad per scope, until the budget is used.
    Returns (allocations, budget left, room left per capped scope)."""
    left, room = float(budget), {s: float(v["max_spend_usd"]) for s, v in scopes.items()
                                 if v["eligible"] and v["max_spend_usd"] is not None}
    suggested, funded = [], set()
    for _, c in ranked:
        scope = c["scope_id"]
        amount = min(c["pair_cap_usd"], room.get(scope, c["pair_cap_usd"]), left)
        if scope in funded or amount <= 0:
            continue
        amount = round(amount, 2)
        suggested.append({"ad_variant_id": c["ad_id"], "scope": {"scope_id": scope},
                          "allocation_usd": int(amount) if amount == int(amount) else amount})
        funded.add(scope)
        left -= amount
        room[scope] = room.get(scope, amount) - amount
    return suggested, left, room


def candidates(store: Store) -> dict[str, Any]:
    """Fundable client ad x scope pairs ranked by the objective, exclusions with reasons, and a suggested fill:
    best pair first up to its cap, one ad per scope, until the budget runs out."""
    req = store.request
    scopes = {s["scope_id"]: s for s in store.scopes()}
    ranked, excluded = _rank_pairs(store, scopes, allowed_caps(store))
    suggested, left, room = _suggested_fill(ranked, scopes, req.budget_usd)
    return {"objective": req.objective, "budget_usd": req.budget_usd, "note": SUGGESTION_NOTE,
            "ranked": [dict(c, rank=i + 1) for i, (_, c) in enumerate(ranked)], "excluded": excluded,
            "suggested_allocations": suggested, "unallocated_after_suggestion": round(left, 2),
            "scope_room_after_suggestion": {s: round(v, 2) for s, v in room.items()}}
