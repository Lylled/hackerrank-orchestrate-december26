"""Deterministic calculations. The model chooses inputs; code computes every number."""

from __future__ import annotations

from typing import Any, TypedDict

from store import Store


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
