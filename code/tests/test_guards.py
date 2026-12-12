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
    assert sum(v.type == "nonexistent_id" for v in violations) == 2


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
