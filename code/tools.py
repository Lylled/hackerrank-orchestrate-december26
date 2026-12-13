"""Shared, case-bound tool registry used by the decider and the evaluator.

Tools never raise: bad input or unknown tools come back as {"error": ...} so the model can recover.
Every source ID that appears in a tool result is recorded in retrieved_ids (used by the citation guard).
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from collections.abc import Callable
from typing import Any

from calculators import (
    allocation_errors,
    candidates,
    cost_per_outcome,
    estimate_test_cost,
    meets_limit,
    objective_metric,
    pooled,
    rate_pct,
)
from media import creative_blocks
from prompts import TOOL_DESCRIPTIONS
from store import Request, Store, query

ID_PATTERN = re.compile(r"\b(?:ad|scope|delivery|outcome-report|secondary-report|ad-limit|ab-test|arm|"
                        r"video-segment|case|campaign)_\d+\b")

_NO_INPUT: dict[str, Any] = {"type": "object", "properties": {}, "additionalProperties": False}
_SCHEMAS: dict[str, dict[str, Any]] = {
    "get_case_brief": _NO_INPUT, "list_scopes": _NO_INPUT, "list_ads": _NO_INPUT, "get_performance": _NO_INPUT,
    "get_ad_limits": _NO_INPUT, "get_ab_tests": _NO_INPUT, "get_candidates": _NO_INPUT,
    "get_video_segments": {"type": "object", "properties": {"delivery_id": {"type": "string"}},
                           "required": ["delivery_id"]},
    "view_creative": {"type": "object", "properties": {"ad_id": {"type": "string"}}, "required": ["ad_id"]},
    "calc_metrics": {"type": "object", "properties": {
        "delivery_ids": {"type": "array", "items": {"type": "string"}}, "event": {"type": "string"},
        "secondary_metric": {"type": "string"}}, "required": ["delivery_ids"]},
    "calc_test_cost": {"type": "object", "properties": {
        "arm_prices": {"type": "array", "items": {"type": "number"}}, "fees": {"type": "number"},
        "budget_after_rollout": {"type": "number"}, "ready_by": {"type": "string"}, "deadline": {"type": "string"}},
        "required": ["arm_prices", "budget_after_rollout"]},
    "check_plan": {"type": "object", "properties": {"allocations": {"type": "array", "items": {"type": "object"}}},
                   "required": ["allocations"]},
}


class ToolError(Exception):
    """Raised inside a tool for bad input; returned to the model as an error result."""


class ToolBox:
    def __init__(self, request: Request, allowed: set[str] | None = None):
        self.request = request
        self.store = Store(request)
        self.allowed = set(_SCHEMAS) if allowed is None else allowed & set(_SCHEMAS)
        self.retrieved_ids: set[str] = set()
        self.trace: list[dict[str, Any]] = []
        self._handlers: dict[str, Callable[[dict[str, Any]], Any]] = {
            "get_case_brief": lambda a: {"request": request.model_dump(), "campaign_brief": self.store.brief()},
            "list_scopes": lambda a: self.store.scopes(),
            "list_ads": lambda a: self.store.ads(),
            "get_performance": lambda a: self._performance(),
            "get_ad_limits": lambda a: self.store.ad_limits(),
            "get_ab_tests": lambda a: self._ab_tests(),
            "get_candidates": lambda a: candidates(self.store),
            "get_video_segments": lambda a: self.store.video_segments(self._own_delivery(a.get("delivery_id"))),
            "view_creative": lambda a: self._creative(a.get("ad_id")),
            "calc_metrics": self._calc_metrics,
            "calc_test_cost": self._calc_test_cost,
            "check_plan": self._check_plan,
        }

    def schemas(self) -> list[dict[str, Any]]:
        return [{"name": n, "description": TOOL_DESCRIPTIONS[n], "input_schema": s}
                for n, s in _SCHEMAS.items() if n in self.allowed]

    def call(self, name: str, args: dict[str, Any]) -> str | list[dict[str, Any]]:
        try:
            if name not in self.allowed:
                raise ToolError(f"unknown or unavailable tool '{name}'")
            result = self._handlers[name](args or {})
        except Exception as exc:  # any tool failure goes back to the model as a result, never crashes the case
            result = {"error": f"{type(exc).__name__}: {exc}"}
        if isinstance(result, list) and result and isinstance(result[0], dict) and "type" in result[0]:
            text = " ".join(b.get("text", "") for b in result if b.get("type") == "text")
            self._record(name, args, text)
            return result
        text = json.dumps(result, default=str, ensure_ascii=False)
        self._record(name, args, text)
        return text

    def _record(self, name: str, args: dict[str, Any], text: str) -> None:
        self.retrieved_ids.update(ID_PATTERN.findall(text))
        self.trace.append({"tool": name, "input": args, "result": text})

    # ---- handlers ----------------------------------------------------------
    def _own_delivery(self, delivery_id: Any) -> str:
        if not isinstance(delivery_id, str) or delivery_id not in {d["delivery_id"] for d in self.store.deliveries()}:
            raise ToolError(f"delivery_id {delivery_id!r} is not a delivery of this case")
        return delivery_id

    def _delivery_view(self, delivery: dict[str, Any]) -> dict[str, Any]:
        req, did = self.request, delivery["delivery_id"]
        outcomes = self.store.outcome_reports(did)
        secondary = self.store.secondary_reports(did)
        primary = outcomes.get(req.success_event)
        sec = secondary.get(req.secondary_metric)
        sec_value = rate_pct(sec["numerator"], sec["denominator"], sec["status"]) if sec else None
        return {**delivery, "outcome_events": outcomes, "secondary_metrics": secondary,
                "cost_per_success_event": cost_per_outcome(delivery["spend_usd"], primary["count"], primary["status"])
                if primary else None,
                "secondary_rate": sec_value,
                "meets_limit": meets_limit(sec_value["value"], req.secondary_operator, req.secondary_limit_pct)
                if sec_value else None}

    def _performance(self) -> dict[str, Any]:
        deliveries = self.store.deliveries()
        scopes = {s["scope_id"]: s for s in query("case_scopes", "select * from case_scopes")}
        views = [{**self._delivery_view(d), "scope": scopes.get(d["scope_id"])} for d in deliveries]
        groups: dict[tuple[str, str], list[str]] = defaultdict(list)
        for d in deliveries:
            if not d["is_peer"]:
                groups[(d["ad_id"], d["scope_id"])].append(d["delivery_id"])
        return {"deliveries": views, "by_ad_scope": [self._pair(ad, scope, ids) for (ad, scope), ids in groups.items()]}

    def _pair(self, ad: str, scope: str, delivery_ids: list[str]) -> dict[str, Any]:
        req = self.request
        pool = pooled(self.store, delivery_ids, req.success_event, req.secondary_metric)
        sec = pool["secondary"]
        return {"ad_id": ad, "scope_id": scope, "delivery_ids": delivery_ids, "spend_usd": pool["spend_usd"],
                "qualifying_outcomes": pool["outcomes"], "primary": objective_metric(pool, req),
                "cost_per_outcome": pool["cost_per_outcome"],
                "secondary": {**sec, "meets_limit": meets_limit(sec["value"], req.secondary_operator,
                                                                req.secondary_limit_pct)}}

    def _ab_tests(self) -> list[dict[str, Any]]:
        rows = self.store.ab_tests()
        arms: dict[tuple[str, str], list[str]] = defaultdict(list)
        for row in rows:
            arms[(row["comparison_id"], row["arm_id"])].append(row["delivery_id"])
        own = {d["delivery_id"] for d in self.store.deliveries()}
        summaries = [{"comparison_id": c, "arm_id": a, "delivery_ids": ids,
                      **(self._pair_result(ids) if set(ids) <= own else {"note": "arm outside this case's scopes"})}
                     for (c, a), ids in arms.items()]
        return [{"assignments": rows, "arm_results": summaries}] if rows else []

    def _pair_result(self, delivery_ids: list[str]) -> dict[str, Any]:
        pair = self._pair("", "", delivery_ids)
        return {k: pair[k] for k in ("spend_usd", "qualifying_outcomes", "primary", "secondary")}

    def _creative(self, ad_id: Any) -> list[dict[str, Any]]:
        ads = {a["ad_id"]: a for a in self.store.ads()}
        if ad_id not in ads:
            raise ToolError(f"ad_id {ad_id!r} is not an ad of this campaign")
        ad = ads[ad_id]
        meta = {k: ad[k] for k in ("ad_id", "ad_source", "brand", "ad_copy", "cta", "media_path")}
        return [{"type": "text", "text": json.dumps(meta, ensure_ascii=False)}, *creative_blocks(ad["media_path"])]

    def _calc_metrics(self, args: dict[str, Any]) -> dict[str, Any]:
        ids = [self._own_delivery(d) for d in args["delivery_ids"]]
        req = self.request
        result = pooled(self.store, ids, args.get("event") or req.success_event,
                        args.get("secondary_metric") or req.secondary_metric)
        result["secondary"]["meets_limit"] = meets_limit(result["secondary"]["value"], req.secondary_operator,
                                                         req.secondary_limit_pct)
        return result

    def _calc_test_cost(self, args: dict[str, Any]) -> dict[str, Any]:
        return estimate_test_cost([float(p) for p in args["arm_prices"]], float(args.get("fees") or 0),
                                  float(args["budget_after_rollout"]), args.get("ready_by"), args.get("deadline"))

    def _check_plan(self, args: dict[str, Any]) -> dict[str, Any]:
        allocations = args["allocations"]
        if not isinstance(allocations, list) or not all(isinstance(a, dict) for a in allocations):
            raise ToolError("allocations must be a JSON array of objects "
                            "[{ad_variant_id, scope: {scope_id}, allocation_usd}], not a string")
        errors = allocation_errors(self.store, allocations)
        amounts = [a.get("allocation_usd") for a in allocations]
        total = sum(x for x in amounts if isinstance(x, (int, float)))
        return {"ok": not errors, "errors": errors,
                "unallocated_budget_usd": round(self.request.budget_usd - total, 2)}
