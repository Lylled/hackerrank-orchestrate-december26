from calculators import allowed_caps, cost_per_outcome, estimate_test_cost, meets_limit, net_value, pooled, rate_pct
from config import DATA_DIR
from store import Store, load_requests


def _store(case_id: str) -> Store:
    req = next(r for r in load_requests(DATA_DIR / "sample_marketing_requests.csv") if r.case_id == case_id)
    return Store(req)


def test_cpa_case01() -> None:
    assert cost_per_outcome(72.0, 12, "confirmed") == {"value": 6.0, "status": "confirmed",
                                                       "numerator": None, "denominator": 12}


def test_zero_outcomes_unavailable() -> None:
    result = cost_per_outcome(50.0, 0, "confirmed")
    assert result["value"] is None and result["status"] == "unavailable"


def test_pending_outcomes_have_no_value() -> None:
    result = cost_per_outcome(50.0, None, "pending")
    assert result["value"] is None and result["status"] == "pending"


def test_rate_rounding() -> None:
    assert rate_pct(1, 30, "confirmed")["value"] == 3.33


def test_rate_zero_denominator() -> None:
    result = rate_pct(0, 0, "confirmed")
    assert result["value"] is None and result["status"] == "unavailable"


def test_rate_at_limit_passes() -> None:
    assert meets_limit(89.0, ">=", 89) is True
    assert meets_limit(10.0, "<=", 10) is True
    assert meets_limit(10.01, "<=", 10) is False
    assert meets_limit(None, "<=", 10) is None


def test_pooled_two_deliveries() -> None:
    result = pooled(_store("case_01"), ["delivery_01", "delivery_03"], "first_fulfilled_attributed_app_order",
                    "seven_day_uninstall_rate")
    assert result["spend_usd"] == 162.0 and result["outcomes"] == 27
    assert result["cost_per_outcome"]["value"] == 6.0
    assert result["secondary"]["numerator"] == 4 and result["secondary"]["denominator"] == 55


def test_pooled_pending_part_marks_pending() -> None:
    result = pooled(_store("case_01"), ["delivery_02", "delivery_04"], "first_fulfilled_attributed_app_order",
                    "seven_day_uninstall_rate")
    assert result["secondary"]["status"] == "pending" and result["secondary"]["value"] is None


def test_caps_case01() -> None:
    caps = allowed_caps(_store("case_01"))
    assert caps[("ad_12", "scope_110")] == 55.0
    assert caps[("ad_13", "scope_110")] == 70.0
    assert caps[("ad_13", "scope_29")] == 110.0
    assert not any(ad == "ad_17" for ad, _ in caps)


def test_ineligible_scope_has_no_cap() -> None:
    store = _store("case_02")
    ineligible = {s["scope_id"] for s in store.scopes() if not s["eligible"]}
    assert ineligible and not any(scope in ineligible for _, scope in allowed_caps(store))


def test_net_value() -> None:
    assert net_value(10, 22.0, 125.0, None) == 95.0
    assert net_value(10, 22.0, 125.0, 2.0) == 75.0


def test_test_cost_case636() -> None:
    assert estimate_test_cost([25, 25], 0, 60, None, None) == {"estimated_cost_usd": 50.0, "available_for_test_usd": 60.0,
                                                      "fits_budget": True}


def test_test_cost_deadline() -> None:
    result = estimate_test_cost([40, 40], 10, 60, "2026-12-20", "2026-12-19")
    assert result["estimated_cost_usd"] == 90.0 and result["fits_budget"] is False and result["fits_deadline"] is False
