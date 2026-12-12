"""Evaluator layer 1: deterministic checks on a plan and the decider's trace."""

import csv
import json
from typing import Any

from config import DATA_DIR
from evaluation.calibration import broken_variants
from evaluation.checks import CHECKS, run_checks
from evaluation.devonly import dev_ids
from schemas import Comparison, EvidenceRef, Plan
from store import Request, all_source_ids, load_requests
from tools import ToolBox

FULL_RETRIEVAL = ["get_case_brief", "list_scopes", "list_ads", "get_performance", "get_ad_limits", "get_ab_tests"]


def _req(case_id: str) -> Request:
    return next(r for r in load_requests(DATA_DIR / "sample_marketing_requests.csv") if r.case_id == case_id)


def _worked(case_id: str) -> Plan:
    with (DATA_DIR / "sample_output.csv").open(encoding="utf-8", newline="") as fh:
        row = next(r for r in csv.DictReader(fh) if r["case_id"] == case_id)
    data: dict[str, Any] = {k: json.loads(v) for k, v in row.items() if k.endswith("_json")}
    data["unallocated_budget_usd"] = json.loads(row["unallocated_budget_usd"])
    data["rationale"] = row["rationale"]
    return Plan.model_validate(data)


def _trace(request: Request, tools: list[str] = FULL_RETRIEVAL) -> list[dict[str, Any]]:
    box = ToolBox(request)
    for name in tools:
        box.call(name, {})
    for d in box.store.deliveries():
        box.call("get_video_segments", {"delivery_id": d["delivery_id"]})
    return [{"type": "tool", **e} for e in box.trace]


def _failed(results: list[dict[str, Any]]) -> set[str]:
    return {r["check"] for r in results if not r["passed"]}


def test_checks_pass_on_sample_case01() -> None:
    request = _req("case_01")
    results = run_checks(request, _worked("case_01"), _trace(request))
    assert {r["check"] for r in results} == set(CHECKS)
    assert _failed(results) == set(), results


def test_worked_dev_plans_pass_all_checks() -> None:
    failures = {}
    for case_id in dev_ids():
        request = _req(case_id)
        failed = _failed(run_checks(request, _worked(case_id), _trace(request)))
        if failed:
            failures[case_id] = failed
    assert failures == {}


def test_checks_catch_each_broken_variant() -> None:
    expected = {"over_cap": "allocations", "pending_secondary_funded": "secondary_limit", "fake_id": "citations",
                "wrong_metric": "metrics"}
    seen: set[str] = set()
    for case_id in dev_ids():
        request = _req(case_id)
        trace = _trace(request)
        for name, plan in broken_variants(_worked(case_id), request):
            assert expected[name] in _failed(run_checks(request, plan, trace)), (case_id, name)
            seen.add(name)
    assert seen == set(expected)


def test_unretrieved_citation_fails_citations() -> None:
    request = _req("case_01")
    results = run_checks(request, _worked("case_01"), _trace(request, ["get_case_brief"]))
    assert "citations" in _failed(results)


def test_record_outside_case_or_after_cutoff_fails_cutoff() -> None:
    request = _req("case_01")
    trace = _trace(request)
    visible = {i for e in trace for i in __import__("tools").ID_PATTERN.findall(e["result"])}
    outsider = sorted(i for i in all_source_ids() if i.startswith("outcome-report_") and i not in visible)[0]
    plan = _worked("case_01")
    plan = plan.model_copy(update={"evidence_refs_json": [*plan.evidence_refs_json,
                                                          EvidenceRef(source_id=outsider, detail="x")]})
    trace.append({"type": "tool", "tool": "fake", "input": {}, "result": outsider})  # retrieved, but not visible
    assert "cutoff" in _failed(run_checks(request, plan, trace))


def test_analyzed_comparison_must_be_a_case_ab_test() -> None:
    request = _req("case_01")
    plan = _worked("case_01")
    bogus = Comparison(status="analyzed", comparison_id="case_01", arms=[], varied=["copy"], held_fixed=[])
    plan = plan.model_copy(update={"comparisons_json": [*plan.comparisons_json, bogus]})
    assert "comparisons" in _failed(run_checks(request, plan, _trace(request)))


def test_wrong_unallocated_budget_fails_budget() -> None:
    request = _req("case_01")
    plan = _worked("case_01").model_copy(update={"unallocated_budget_usd": 12345})
    assert "budget" in _failed(run_checks(request, plan, _trace(request)))


def test_calibration_rows_cover_worked_and_broken_plans_judge_only() -> None:
    from test_decider import ScriptedLLM
    from test_judge import _verdict

    from evaluation.calibration import run_calibration

    llm = ScriptedLLM(repeat=_verdict())
    rows = run_calibration([_req("case_01")], {"case_01": _worked("case_01")}, llm, workers=1)  # type: ignore[arg-type]
    variants = {r["variant"] for r in rows}
    assert "worked" in variants and len(variants) == len(rows) >= 3
    assert all(r["expected"] == ("pass" if r["variant"] == "worked" else r["dimension"]) for r in rows)
    assert all('"passed": false' not in json.dumps(req["messages"]) for req in llm.requests)  # judge-only
    worked = next(r for r in rows if r["variant"] == "worked")
    assert worked["judge_only"] == "pass" and worked["with_checks"] == "pass"
    broken = next(r for r in rows if r["variant"] == "fake_id")
    assert broken["judge_only"] == "pass" and broken["with_checks"] == "fail"  # code catches what the judge missed


def test_calibration_keeps_finished_rows_when_the_spend_cap_stops_it() -> None:
    from test_decider import ScriptedLLM
    from test_judge import _verdict

    from evaluation.calibration import run_calibration
    from llm import BudgetExceeded

    class CappedLLM(ScriptedLLM):
        def create(self, *args: Any, **kwargs: Any) -> Any:
            if len(self.requests) >= 2:
                raise BudgetExceeded("cap")
            return super().create(*args, **kwargs)

    rows = run_calibration([_req("case_01")], {"case_01": _worked("case_01")}, CappedLLM(repeat=_verdict()),  # type: ignore[arg-type]
                           workers=1)
    assert [r["variant"] for r in rows][:1] == ["worked"] and len(rows) == 2
