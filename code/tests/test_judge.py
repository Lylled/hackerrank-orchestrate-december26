"""Evaluator layer 2: the LLM judge, run against a scripted model (no API spend)."""

import json
from typing import Any

from anthropic.types import TextBlock, ToolUseBlock
from test_checks import _req, _trace, _worked
from test_decider import ScriptedLLM, _msg

import prompts
from evaluation.checks import CHECKS
from evaluation.judge import JUDGE_TOOLS, MAX_TOOL_TURNS, judge

PASS = {"verdict": "pass", "reasons": ["ad_01 in scope_01 is the cheapest confirmed pair"]}


def _verdict(**dims: dict[str, Any]) -> Any:
    body = {"evidence": PASS, "reasoning": PASS, "decision": PASS, "summary": "Sound plan.", **dims}
    return _msg([TextBlock(type="text", text=f"```json\n{json.dumps(body)}\n```")], "end_turn")


def _checks(failed: str | None = None) -> list[dict[str, Any]]:
    return [{"check": c, "passed": c != failed, "detail": "broken" if c == failed else "ok"} for c in CHECKS]


def _run(llm: ScriptedLLM, checks: list[dict[str, Any]] | None = None, trace: list[dict[str, Any]] | None = None):
    request = _req("case_01")
    return judge(request, _worked("case_01"), trace if trace is not None else _trace(request),
                 checks or _checks(), llm)  # type: ignore[arg-type]


def test_pass_verdict() -> None:
    llm = ScriptedLLM([_verdict()])
    v = _run(llm)
    assert (v.evidence.verdict, v.reasoning.verdict, v.decision.verdict, v.overall) == ("pass",) * 4
    assert v.overrides == [] and v.case_id == "case_01" and v.cost_usd > 0
    assert llm.requests[0]["system"] == prompts.JUDGE_SYSTEM


def test_failed_check_forces_its_dimension_to_fail() -> None:
    v = _run(ScriptedLLM([_verdict()]), checks=_checks("allocations"))
    assert v.decision.verdict == "fail" and v.evidence.verdict == "pass" and v.overall == "fail"
    assert any("allocations" in o for o in v.overrides)
    assert any("code check allocations failed" in r for r in v.decision.reasons)


def test_overall_is_worst_dimension() -> None:
    v = _run(ScriptedLLM([_verdict(reasoning={"verdict": "partial", "reasons": ["finding is vague"]})]))
    assert v.overall == "partial"


def test_judge_never_sees_decider_reasoning_or_prompt() -> None:
    trace = [*_trace(_req("case_01")), {"type": "answer", "text": "SECRET-DECIDER-REASONING"},
             {"type": "guard", "violations": [{"type": "schema", "detail": "SECRET-GUARD"}]}]
    llm = ScriptedLLM([_verdict()])
    _run(llm, trace=trace)
    sent = json.dumps(llm.requests[0], default=str)
    assert "SECRET-DECIDER-REASONING" not in sent and "SECRET-GUARD" not in sent
    assert prompts.DECIDER_SYSTEM[:80] not in sent
    assert "get_performance" in sent  # the analyst's tool calls are listed


def test_only_read_only_tools_are_offered_and_used() -> None:
    call = ToolUseBlock(type="tool_use", id="t1", name="view_creative", input={"ad_id": "ad_nope"})
    llm = ScriptedLLM([_msg([call], "tool_use"), _verdict()])
    v = _run(llm)
    assert {t["name"] for t in llm.requests[0]["tools"]} == set(JUDGE_TOOLS)
    assert llm.requests[1]["messages"][-1]["content"][0]["type"] == "tool_result"
    assert v.tool_calls == [{"tool": "view_creative", "input": {"ad_id": "ad_nope"}}]


def test_tool_turn_cap_then_answer() -> None:
    call = ToolUseBlock(type="tool_use", id="t1", name="calc_metrics", input={"delivery_ids": []})
    llm = ScriptedLLM([_msg([call], "tool_use")] * (MAX_TOOL_TURNS + 1) + [_verdict()])
    v = _run(llm)
    assert v.overall == "pass" and len(v.tool_calls) == MAX_TOOL_TURNS
    assert "error" in json.dumps(llm.requests[-1]["messages"][-1]["content"])


def test_unparseable_verdict_retries_then_needs_review() -> None:
    bad = _msg([TextBlock(type="text", text="I think it is fine.")], "end_turn")
    llm = ScriptedLLM(repeat=bad)
    v = _run(llm)
    assert v.overall == "needs_review" and v.retries == 2 and len(llm.requests) == 3
    assert prompts.JUDGE_RETRY.split("\n")[0] in json.dumps(llm.requests[-1]["messages"][-1])


def test_unknown_verdict_value_is_a_schema_error() -> None:
    llm = ScriptedLLM([_verdict(decision={"verdict": "great", "reasons": []}), _verdict()])
    v = _run(llm)
    assert v.retries == 1 and v.overall == "pass"


def test_compact_bundle_keeps_every_record_id_and_halves_the_size() -> None:
    from evaluation.checks import evidence_box
    from evaluation.judge import bundle_text
    from tools import ID_PATTERN

    box = evidence_box(_req("case_03"))
    full = next(e["result"] for e in box.trace if e["tool"] == "get_performance")
    text = bundle_text(box)
    assert set(ID_PATTERN.findall(full)) <= set(ID_PATTERN.findall(text))
    full_bundle = sum(len(e["result"]) for e in box.trace if e["tool"] != "get_video_segments")
    assert len(text) < 0.5 * full_bundle


def test_every_judge_tool_call_gets_a_tool_result_and_endless_calls_end_in_review() -> None:
    call = ToolUseBlock(type="tool_use", id="t1", name="calc_metrics", input={"delivery_ids": []})
    llm = ScriptedLLM(repeat=_msg([call], "tool_use"))
    v = _run(llm)
    assert v.overall == "needs_review"
    for req in llm.requests[1:]:
        assert req["messages"][-1]["content"][0]["type"] == "tool_result"


def test_compact_performance_keeps_interactions_and_video_starts() -> None:
    # The decider sees every delivery_report column; the judge must too, or it calls real figures made up.
    from evaluation.judge import compact_performance

    delivery = {"delivery_id": "delivery_1", "ad_id": "ad_1", "scope_id": "scope_1", "delivery_date": "2026-05-26",
                "spend_usd": 486.43, "impressions": 32242, "clicks": 1134, "interactions": 1554,
                "video_starts": 9876, "outcome_events": {}, "secondary_metrics": {}}
    line = compact_performance(json.dumps({"deliveries": [delivery], "by_ad_scope": []}))
    assert "interactions 1554" in line
    assert "video_starts 9876" in line
