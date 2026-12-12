import csv
from typing import Any

from config import DATA_DIR
from guards import check, fallback, finalize
from store import Request, load_requests
from tools import ToolBox

FULL_RETRIEVAL = ["get_case_brief", "list_scopes", "list_ads", "get_performance", "get_ad_limits", "get_ab_tests"]


def _req(case_id: str) -> Request:
    return next(r for r in load_requests(DATA_DIR / "sample_marketing_requests.csv") if r.case_id == case_id)


def _box(case_id: str) -> ToolBox:
    box = ToolBox(_req(case_id))
    for name in FULL_RETRIEVAL:
        box.call(name, {})
    for d in box.store.deliveries():
        box.call("get_video_segments", {"delivery_id": d["delivery_id"]})
    return box


def _sample_json(case_id: str) -> dict[str, Any]:
    import json
    with (DATA_DIR / "sample_output.csv").open(encoding="utf-8", newline="") as fh:
        row = next(r for r in csv.DictReader(fh) if r["case_id"] == case_id)
    data: dict[str, Any] = {k: json.loads(v) for k, v in row.items() if k.endswith("_json")}
    data["unallocated_budget_usd"] = json.loads(row["unallocated_budget_usd"])
    data["rationale"] = row["rationale"]
    return data


def _types(violations: list[Any]) -> set[str]:
    return {v.type for v in violations}


def test_worked_plan_has_no_violations() -> None:
    plan, violations = check(_sample_json("case_01"), _req("case_01"), _box("case_01"))
    assert plan is not None and violations == []


def test_unretrieved_id_flagged() -> None:
    box = ToolBox(_req("case_01"))
    box.call("get_case_brief", {})
    _, violations = check(_sample_json("case_01"), _req("case_01"), box)
    assert "unretrieved_id" in _types(violations)


def test_nonexistent_id_flagged() -> None:
    data = _sample_json("case_01")
    data["comparisons_json"][0]["comparison_id"] = "none_available"
    data["evidence_refs_json"].append({"source_id": "outcome-report_999999", "detail": "made up"})
    _, violations = check(data, _req("case_01"), _box("case_01"))
    # fix C: a record-shaped ID that does not exist is fabricated; a placeholder word is a non-record source
    assert sorted(v.type for v in violations) == ["non_record_source", "nonexistent_id"]


def test_metric_mismatch() -> None:
    data = _sample_json("case_01")
    data["decision_metrics_json"][0]["primary"]["value"] = 5.0
    _, violations = check(data, _req("case_01"), _box("case_01"))
    assert _types(violations) == {"metric_mismatch"}


def test_meets_limit_mismatch() -> None:
    data = _sample_json("case_01")
    data["decision_metrics_json"][0]["secondary"]["meets_limit"] = True
    _, violations = check(data, _req("case_01"), _box("case_01"))
    assert _types(violations) == {"metric_mismatch"}


def test_over_cap_allocation() -> None:
    data = _sample_json("case_01")
    data["allocations_json"][0]["allocation_usd"] = 70
    _, violations = check(data, _req("case_01"), _box("case_01"))
    assert "invalid_allocation" in _types(violations)


def test_string_number_rejected() -> None:
    data = _sample_json("case_01")
    data["allocations_json"][0]["allocation_usd"] = "55"
    plan, violations = check(data, _req("case_01"), _box("case_01"))
    assert plan is None and _types(violations) == {"schema"}


def test_short_rationale_flagged() -> None:
    data = _sample_json("case_01")
    data["rationale"] = "Fund it."
    _, violations = check(data, _req("case_01"), _box("case_01"))
    assert _types(violations) == {"missing_rationale"}


def test_test_cost_inconsistency_flagged() -> None:
    data = _sample_json("case_636")
    data["comparisons_json"][0]["available_for_test_usd"] = 100
    _, violations = check(data, _req("case_636"), _box("case_636"))
    assert "test_cost_mismatch" in _types(violations)


def test_unallocated_computed() -> None:
    data = _sample_json("case_01")
    data["unallocated_budget_usd"] = 0
    plan, _ = check(data, _req("case_01"), _box("case_01"))
    assert plan is not None and finalize(plan, _req("case_01")).unallocated_budget_usd == 15


def test_nothing_qualifies_fallback() -> None:
    req = _req("case_01")
    plan = fallback(req, [], None, _box("case_01"))
    assert plan.allocations_json == [] and plan.unallocated_budget_usd == req.budget_usd
    assert "Budget left unallocated" in plan.rationale
    assert {(m.ad_variant_id, m.scope.scope_id) for m in plan.decision_metrics_json} >= {("ad_13", "scope_110")}


def test_fallback_names_violation_types() -> None:
    data = _sample_json("case_01")
    data["allocations_json"][0]["allocation_usd"] = 70
    partial, violations = check(data, _req("case_01"), _box("case_01"))
    plan = fallback(_req("case_01"), violations, partial, _box("case_01"))
    assert plan.allocations_json == [] and "invalid_allocation" in plan.rationale


def _report_ids(case_id: str, pairs: set[tuple[str, str]]) -> set[str]:
    req, box = _req(case_id), _box(case_id)
    ids = set()
    for d in box.store.deliveries():
        if (d["ad_id"], d["scope_id"]) in pairs and not d["is_peer"]:
            for rep in (box.store.outcome_reports(d["delivery_id"]).get(req.success_event),
                        box.store.secondary_reports(d["delivery_id"]).get(req.secondary_metric)):
                if rep:
                    ids.add(rep["report_id"])
    return ids


def test_finalize_fills_decision_metrics_for_eligible_pairs() -> None:
    data = _sample_json("case_01")
    expected_pairs = {(m["ad_variant_id"], m["scope"]["scope_id"]) for m in data["decision_metrics_json"]}
    data["decision_metrics_json"] = []
    plan, violations = check(data, _req("case_01"), _box("case_01"))
    assert plan is not None and violations == []
    final = finalize(plan, _req("case_01"), _box("case_01"))
    assert {(m.ad_variant_id, m.scope.scope_id) for m in final.decision_metrics_json} == expected_pairs
    worked = {(m["ad_variant_id"], m["scope"]["scope_id"]): m for m in _sample_json("case_01")["decision_metrics_json"]}
    for m in final.decision_metrics_json:
        assert m.primary.value == worked[(m.ad_variant_id, m.scope.scope_id)]["primary"]["value"]


def test_finalize_adds_report_provenance_after_model_refs() -> None:
    data = _sample_json("case_01")
    data["evidence_refs_json"] = [{"source_id": "ab-test_01", "detail": "model's own citation"}]
    plan, _ = check(data, _req("case_01"), _box("case_01"))
    assert plan is not None
    final = finalize(plan, _req("case_01"), _box("case_01"))
    refs = [e.source_id for e in final.evidence_refs_json]
    assert refs[0] == "ab-test_01" and len(refs) == len(set(refs))
    pairs = {(m.ad_variant_id, m.scope.scope_id) for m in final.decision_metrics_json}
    assert _report_ids("case_01", pairs) | {"case_01"} <= set(refs)
    funded = {a.scope.scope_id for a in final.allocations_json}
    assert funded <= set(refs)


def _with_ref(source_id: str) -> list[Any]:
    data = _sample_json("case_01")
    data["evidence_refs_json"].append({"source_id": source_id, "detail": "x"})
    return check(data, _req("case_01"), _box("case_01"))[1]


def test_tool_name_as_source_is_non_record() -> None:
    violations = _with_ref("get_ad_limits")
    assert _types(violations) == {"non_record_source"}
    assert "record ID" in violations[0].detail


def test_description_in_source_id_is_non_record() -> None:
    assert _types(_with_ref("scope_29 max_spend_usd 0.0")) == {"non_record_source"}
    assert _types(_with_ref("calc_metrics (delivery_04)")) == {"non_record_source"}


def test_analyzed_comparison_without_id_is_non_record() -> None:
    data = _sample_json("case_01")
    data["comparisons_json"][0]["comparison_id"] = None
    assert _types(check(data, _req("case_01"), _box("case_01"))[1]) == {"non_record_source"}


def test_proposed_arms_must_be_words() -> None:
    data = _sample_json("case_636")
    proposed = next(c for c in data["comparisons_json"] if c["status"] == "proposed")
    proposed["arms"] = ["arm_01", "arm_02"]
    violations = check(data, _req("case_636"), _box("case_636"))[1]
    assert "non_record_source" in _types(violations)


def test_null_test_budget_fields_are_left_to_code() -> None:
    data = _sample_json("case_636")
    proposed = next(c for c in data["comparisons_json"] if c["status"] == "proposed")
    proposed["available_for_test_usd"] = None
    proposed["fits_budget"] = None
    plan, violations = check(data, _req("case_636"), _box("case_636"))
    assert violations == []
    assert plan is not None
    final = finalize(plan, _req("case_636"))
    fixed = next(c for c in final.comparisons_json if c.status == "proposed")
    assert isinstance((fixed.model_extra or {})["fits_budget"], bool)


def _ineligible_scope(case_id: str) -> str:
    return next(s["scope_id"] for s in _box(case_id).store.scopes() if not s["eligible"])


def test_finalize_drops_ineligible_scope_citations() -> None:
    """Worked answers never cite ineligible scopes (0 of 48 dev scope citations); the rationale explains them."""
    data = _sample_json("case_04")
    ineligible = _ineligible_scope("case_04")
    data["evidence_refs_json"].append({"source_id": ineligible, "detail": "excluded: not eligible"})
    plan, _ = check(data, _req("case_04"), _box("case_04"))
    assert plan is not None
    refs = {e.source_id for e in finalize(plan, _req("case_04"), _box("case_04")).evidence_refs_json}
    assert ineligible not in refs
    assert {a.scope.scope_id for a in plan.allocations_json} <= refs


def test_finalize_cites_ad_of_creative_recommendation_when_retrieved() -> None:
    data = _sample_json("case_01")
    ad = data["creative_recommendations_json"][0]["ad_variant_id"]
    data["evidence_refs_json"] = [r for r in data["evidence_refs_json"] if r["source_id"] != ad]
    plan, _ = check(data, _req("case_01"), _box("case_01"))
    assert plan is not None
    refs = [e.source_id for e in finalize(plan, _req("case_01"), _box("case_01")).evidence_refs_json]
    assert refs.count(ad) == 1


def test_finalize_skips_ad_the_model_never_retrieved() -> None:
    data = _sample_json("case_01")
    ad = data["creative_recommendations_json"][0]["ad_variant_id"]
    data["evidence_refs_json"] = [r for r in data["evidence_refs_json"] if r["source_id"] != ad]
    plan, _ = check(data, _req("case_01"), _box("case_01"))
    assert plan is not None
    bare = ToolBox(_req("case_01"))
    bare.call("list_scopes", {})
    assert ad not in {e.source_id for e in finalize(plan, _req("case_01"), bare).evidence_refs_json}


LONG_RATIONALE = ("Fund ad_13 in Seattle. It costs $3.10 per order. The uninstall rate is 4%. The limit is 14%. "
                  "Boston is closed. Nothing else qualifies.")


def test_long_rationale_is_a_style_violation() -> None:
    data = _sample_json("case_01")
    data["rationale"] = LONG_RATIONALE
    assert "rationale_too_long" in _types(check(data, _req("case_01"), _box("case_01"))[1])
    data["rationale"] = "x" * 451
    assert "rationale_too_long" in _types(check(data, _req("case_01"), _box("case_01"))[1])


def test_worked_rationales_are_not_too_long() -> None:
    """Calibration over the dev worked answers only (holdout labels never tune a guard): none breaks the length rule."""
    from evaluation.devonly import dev_ids
    from evaluation.scorer import expected_plans
    from guards import check_rationale_length
    every = expected_plans()
    plans = [every[c] for c in dev_ids()]
    assert len(plans) == 27 and sum(bool(check_rationale_length(p.rationale)) for p in plans) == 0
