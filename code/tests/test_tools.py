import json
from typing import Any

from config import DATA_DIR
from media import creative_blocks
from store import load_requests
from tools import ToolBox


def _box(case_id: str, allowed: set[str] | None = None) -> ToolBox:
    req = next(r for r in load_requests(DATA_DIR / "sample_marketing_requests.csv") if r.case_id == case_id)
    return ToolBox(req, allowed)


def _json(result: object) -> Any:
    assert isinstance(result, str)
    return json.loads(result)


def test_unknown_tool_returns_error() -> None:
    assert "error" in _json(_box("case_01").call("drop_tables", {}))


def test_retrieved_ids_tracked() -> None:
    box = _box("case_01")
    box.call("get_performance", {})
    assert {"outcome-report_02", "secondary-report_04", "delivery_04", "ad_13", "scope_110"} <= box.retrieved_ids
    assert "secondary-report_05" not in box.retrieved_ids


def test_performance_has_computed_metrics() -> None:
    rows = _json(_box("case_01").call("get_performance", {}))
    assert isinstance(rows, dict)
    pair = next(p for p in rows["by_ad_scope"] if p["ad_id"] == "ad_13" and p["scope_id"] == "scope_110")
    assert pair["primary"]["value"] == 6.0
    assert pair["secondary"]["value"] == 12.0 and pair["secondary"]["meets_limit"] is False


def test_bad_args_return_error() -> None:
    box = _box("case_01")
    assert "error" in _json(box.call("view_creative", {"ad_id": "ad_999999"}))
    assert "error" in _json(box.call("get_video_segments", {}))


def test_other_case_delivery_rejected() -> None:
    assert "error" in _json(_box("case_01").call("get_video_segments", {"delivery_id": "delivery_30"}))


def test_allowed_subset() -> None:
    box = _box("case_01", {"view_creative"})
    assert [s["name"] for s in box.schemas()] == ["view_creative"]
    assert "error" in _json(box.call("get_performance", {}))


def test_check_plan_catches_over_cap() -> None:
    result = _json(_box("case_01").call("check_plan", {"allocations": [
        {"ad_variant_id": "ad_12", "scope": {"scope_id": "scope_110"}, "allocation_usd": 70}]}))
    assert isinstance(result, dict) and result["ok"] is False


def test_calc_test_cost_tool() -> None:
    result = _json(_box("case_636").call("calc_test_cost", {"arm_prices": [25, 25], "fees": 0,
                                                            "budget_after_rollout": 60}))
    assert isinstance(result, dict) and result["fits_budget"] is True


def test_trace_records_calls() -> None:
    box = _box("case_01")
    box.call("list_scopes", {})
    assert box.trace[0]["tool"] == "list_scopes" and "scope_29" in box.trace[0]["result"]


def test_video_frames_labelled() -> None:
    blocks = creative_blocks("media/starbucks/scheduled-pickup-1094349916323568.mp4")
    labels = [b["text"] for b in blocks if b["type"] == "text"]
    assert any(label == "Frame at 00:00" for label in labels)
    assert sum(b["type"] == "image" for b in blocks) >= 5


def test_carousel_paths_each_shown() -> None:
    paths = "\n".join(f"media/chagee/tiramisu-teas-1-1714832280077078-0{i}.jpg" for i in (1, 2, 3))
    blocks = creative_blocks(paths)
    assert sum(b["type"] == "image" for b in blocks) == 3


def test_creative_tool_returns_blocks() -> None:
    blocks = _box("case_01").call("view_creative", {"ad_id": "ad_12"})
    assert isinstance(blocks, list) and blocks[0]["type"] == "text"


def test_video_frame_error_is_skipped(tmp_path: Any, monkeypatch: Any) -> None:
    """Some ffmpeg builds fail (exit 234) instead of writing nothing when seeking to the video's last instant."""
    import subprocess

    import media
    real = media._ffmpeg

    def flaky(args: list[str]) -> None:
        if args[:2] == ["-ss", "10.0"]:
            raise subprocess.CalledProcessError(234, ["ffmpeg", *args])
        real(args)

    monkeypatch.setattr(media, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(media, "_ffmpeg", flaky)
    blocks = creative_blocks("media/starbucks/scheduled-pickup-1094349916323568.mp4")
    labels = [b["text"] for b in blocks if b["type"] == "text"]
    assert "Frame at 00:00" in labels and "Frame at 00:10" not in labels
    assert sum(b["type"] == "image" for b in blocks) >= 5


def test_malformed_check_plan_input_returns_error_not_crash() -> None:
    """Bug (dry run, scored case): the model sent allocations as a JSON string with trailing junk. The tool must
    answer with an error the model can act on; it crashed the case instead (AttributeError)."""
    box = _box("case_01")
    out = box.call("check_plan", {"allocations": '[{"ad_variant_id":"ad_09"}]</invoke>\n'})
    assert isinstance(out, str) and "error" in json.loads(out) and "array of objects" in json.loads(out)["error"]
