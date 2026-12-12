"""Fix A: objective-aware primary metric and the ranked candidate list with a suggested fill."""

import json
from typing import Any

from calculators import candidates, objective_metric, pooled
from config import DATA_DIR
from store import Request, Store, load_requests
from tools import ToolBox


def test_candidates_warn_about_text_rules() -> None:
    """Prompt fix (shadow run): the suggestion is metrics-only, so it says which request rules it cannot see."""
    note = candidates(Store(_req("case_01")))["note"].lower()
    for words in ("request", "brief", "reservation", "creative", "deviations_from_suggestion"):
        assert words in note
    # F-S v2: only an explicit rule justifies leaving the suggestion; a passing description of an ad is not one.
    assert "explicit" in note and "not a restriction" in note and "otherwise use the suggestion" in note


def test_prompt_asks_for_both_pairs_of_a_swap() -> None:
    import prompts
    text = " ".join(prompts.DECIDER_SYSTEM.split()).lower()
    assert "swap" in text and "both" in text and "dropped" in text and "added" in text


def _req(case_id: str) -> Request:
    return next(r for r in load_requests(DATA_DIR / "sample_marketing_requests.csv") if r.case_id == case_id)


def _pool(case_id: str, ad: str, scope: str) -> dict[str, Any]:
    req = _req(case_id)
    store = Store(req)
    ids = [d["delivery_id"] for d in store.deliveries() if d["ad_id"] == ad and d["scope_id"] == scope]
    return pooled(store, ids, req.success_event, req.secondary_metric)


def _suggested(case_id: str) -> list[tuple[str, str, float]]:
    result = candidates(Store(_req(case_id)))
    return sorted((a["ad_variant_id"], a["scope"]["scope_id"], a["allocation_usd"])
                  for a in result["suggested_allocations"])


def test_net_value_primary() -> None:
    metric = objective_metric(_pool("case_12", "ad_51", "scope_46"), _req("case_12"))
    assert metric == {"name": "net_value", "value": 436.0, "unit": "USD", "status": "confirmed"}


def test_max_confirmed_outcomes_primary() -> None:
    metric = objective_metric(_pool("case_03", "ad_08", "scope_115"), _req("case_03"))
    assert metric == {"name": "max_confirmed_outcomes", "value": 17, "unit": "count", "status": "confirmed"}


def test_cost_per_outcome_primary() -> None:
    metric = objective_metric(_pool("case_01", "ad_12", "scope_110"), _req("case_01"))
    assert metric["name"] == "cost_per_outcome" and metric["unit"] == "USD" and metric["status"] == "confirmed"


def test_suggestion_fills_caps_in_efficiency_order() -> None:
    # net value per dollar ranks scope_101 ($329 on $61) above scope_46 ($343 on $73); budget 125 leaves 50 for it
    assert _suggested("case_12") == [("ad_53", "scope_101", 75.0), ("ad_53", "scope_46", 50.0)]


def test_suggestion_funds_up_to_cap_not_past_spend() -> None:
    assert _suggested("case_17") == [("ad_71", "scope_63", 59.0), ("ad_73", "scope_114", 69.0)]


def test_excluded_pairs_have_reasons() -> None:
    result = candidates(Store(_req("case_19")))
    reasons = {(e["ad_id"], e["scope_id"]): e["reasons"] for e in result["excluded"]}
    assert any(x.startswith("secondary_not_confirmed") for r in reasons.values() for x in r)
    assert all(r for r in reasons.values())
    ranked = {(c["ad_id"], c["scope_id"]) for c in result["ranked"]}
    assert not ranked & set(reasons)


def test_budget_and_room_reported() -> None:
    result = candidates(Store(_req("case_12")))
    assert result["unallocated_after_suggestion"] == 0.0
    assert result["scope_room_after_suggestion"]["scope_46"] == 39.0


def test_get_candidates_tool_passes_check_plan() -> None:
    box = ToolBox(_req("case_27"))
    result = json.loads(str(box.call("get_candidates", {})))
    check = json.loads(str(box.call("check_plan", {"allocations": result["suggested_allocations"]})))
    assert check["ok"] is True
    assert "ad_124" in box.retrieved_ids


def test_by_ad_scope_primary_follows_objective() -> None:
    perf = json.loads(str(ToolBox(_req("case_12")).call("get_performance", {})))
    pair = next(p for p in perf["by_ad_scope"] if (p["ad_id"], p["scope_id"]) == ("ad_51", "scope_46"))
    assert pair["primary"]["name"] == "net_value" and pair["primary"]["value"] == 436.0
    assert pair["cost_per_outcome"]["value"] == 3.05


def test_candidates_return_the_records_behind_each_pair() -> None:
    """Fix A (evaluator finding): every report and delivery behind a pair's numbers is returned to the model."""
    for case_id in ("case_01", "case_02", "case_03"):
        store = Store(_req(case_id))
        text = json.dumps(candidates(store))
        req = store.request
        for d in store.deliveries():
            if d["is_peer"]:
                continue
            assert d["delivery_id"] in text
            out = store.outcome_reports(d["delivery_id"]).get(req.success_event)
            sec = store.secondary_reports(d["delivery_id"]).get(req.secondary_metric)
            for rep in (out, sec):
                if rep:
                    assert rep["report_id"] in text, (case_id, rep["report_id"])


def test_code_added_citations_pass_the_evaluator_after_get_candidates_only() -> None:
    """A plan finalized by code cites only records the model received, even without get_performance."""
    from evaluation.checks import run_checks
    from guards import finalize
    from schemas import Plan

    for case_id in ("case_01", "case_02", "case_03"):
        req = _req(case_id)
        box = ToolBox(req)
        for name in ("get_case_brief", "list_scopes", "get_candidates"):
            box.call(name, {})
        suggested = json.loads(box.trace[-1]["result"])["suggested_allocations"]
        plan = Plan(allocations_json=suggested, unallocated_budget_usd=0, decision_metrics_json=[],
                    creative_recommendations_json=[], comparisons_json=[], evidence_refs_json=[],
                    rationale="Fund the suggested pairs; they are the cheapest confirmed pairs within the limit.")
        plan = finalize(plan, req, box)
        results = run_checks(req, plan, [{"type": "tool", **e} for e in box.trace])
        citations = next(r for r in results if r["check"] == "citations")
        assert citations["passed"], (case_id, citations["detail"])
