from pathlib import Path

import pytest

from config import DATA_DIR
from store import Store, load_requests


def _req(case_id: str):
    return next(r for r in load_requests(DATA_DIR / "sample_marketing_requests.csv") if r.case_id == case_id)


def test_case01_visible_reports() -> None:
    store = Store(_req("case_01"))
    sec = store.secondary_reports("delivery_04")["seven_day_uninstall_rate"]
    assert sec["status"] == "pending"
    assert sec["settles_on"] == "2026-06-08"
    assert sec["report_id"] != "secondary-report_05"


def test_confirmed_outcome_report() -> None:
    out = Store(_req("case_01")).outcome_reports("delivery_01")["first_fulfilled_attributed_app_order"]
    assert out["count"] == 12 and out["status"] == "confirmed"


def test_report_on_cutoff_is_visible() -> None:
    limits = Store(_req("case_01")).ad_limits()
    assert [lim["limit_id"] for lim in limits] == ["ad-limit_01"]
    assert limits[0]["in_effect"] is True


def test_scopes_are_case_bound() -> None:
    assert {s["scope_id"] for s in Store(_req("case_01")).scopes()} == {"scope_29", "scope_110"}


def test_peer_deliveries_flagged() -> None:
    deliveries = Store(_req("case_01")).deliveries()
    peer = [d for d in deliveries if d["ad_id"] == "ad_17"]
    assert peer and all(d["is_peer"] for d in peer)
    assert all(not d["is_peer"] for d in deliveries if d["ad_id"] in {"ad_12", "ad_13"})


def test_brief_found() -> None:
    assert "campaign_03" in Store(_req("case_01")).brief()


def test_duplicate_case_ids_rejected(tmp_path: Path) -> None:
    src = (DATA_DIR / "sample_marketing_requests.csv").read_text(encoding="utf-8").splitlines()
    (tmp_path / "dup.csv").write_text("\n".join([src[0], src[1], src[1]]) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate"):
        load_requests(tmp_path / "dup.csv")


def test_scored_requests_load() -> None:
    reqs = load_requests(DATA_DIR / "marketing_requests.csv")
    assert len(reqs) == 500 and all(r.budget_usd > 0 for r in reqs)
