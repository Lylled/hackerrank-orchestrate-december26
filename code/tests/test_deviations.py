"""Fix B: departures from the code's suggested allocation need a reason from a closed list, checked against data."""

from typing import Any

from test_guards import _box, _req, _sample_json, _types

from guards import check


def _check(case_id: str, data: dict[str, Any]) -> set[str]:
    return _types(check(data, _req(case_id), _box(case_id))[1])


def test_matching_suggestion_needs_no_reason() -> None:
    assert _check("case_01", _sample_json("case_01")) == set()


def test_unexplained_departure_flagged() -> None:
    data = _sample_json("case_27")
    data["allocations_json"][0]["allocation_usd"] = 52
    assert _check("case_27", data) == {"unsupported_reason"}


def test_request_rule_needs_a_real_quote() -> None:
    data = _sample_json("case_16")  # funds a second ad in a scope because the request asks for it
    data["deviations_from_suggestion"] = [{"ad_variant_id": "ad_70", "scope_id": "scope_93", "reason": "request_rule",
                                           "quote": "the other London booking"}]
    assert _check("case_16", data) == set()
    data["deviations_from_suggestion"][0]["quote"] = "the client prefers two ads per market"
    assert _check("case_16", data) == {"unsupported_reason"}


def test_pending_evidence_must_cite_a_pending_report() -> None:
    data = _sample_json("case_19")
    data["allocations_json"] = []
    data["deviations_from_suggestion"] = [{"ad_variant_id": "ad_82", "scope_id": "scope_74",
                                           "reason": "pending_evidence", "source_id": "secondary-report_338"}]
    assert "unsupported_reason" not in _check("case_19", data)
    confirmed = next(e["source_id"] for e in _sample_json("case_19")["evidence_refs_json"]
                     if e["source_id"].startswith("outcome-report_"))
    data["deviations_from_suggestion"][0]["source_id"] = confirmed
    assert "unsupported_reason" in _check("case_19", data)


def test_unknown_reason_code_flagged() -> None:
    data = _sample_json("case_27")
    data["allocations_json"][0]["allocation_usd"] = 52
    data["deviations_from_suggestion"] = [{"ad_variant_id": data["allocations_json"][0]["ad_variant_id"],
                                           "scope_id": data["allocations_json"][0]["scope"]["scope_id"],
                                           "reason": "keep_a_safety_margin"}]
    assert _check("case_27", data) == {"unsupported_reason"}


def test_budget_used_reason_is_checked() -> None:
    data = _sample_json("case_27")
    data["allocations_json"][0]["allocation_usd"] = 52
    data["deviations_from_suggestion"] = [{"ad_variant_id": data["allocations_json"][0]["ad_variant_id"],
                                           "scope_id": data["allocations_json"][0]["scope"]["scope_id"],
                                           "reason": "budget_used"}]
    assert _check("case_27", data) == {"unsupported_reason"}  # budget is not used up, so the reason is false
