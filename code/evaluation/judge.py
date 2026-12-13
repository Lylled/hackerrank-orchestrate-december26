"""Evaluator layer 2: an LLM judge, fully separate from the decider.

It gets its own system prompt, the request, an evidence bundle it reads itself from the store, the decider's tool
calls (names and inputs only, never the decider's text or prompt), the code checks and the plan. It may call a few
read-only tools. Code then applies the checks: a failed check forces its dimension to fail ("model extracts, code
decides"), and the overall verdict is the worst dimension.
"""

from __future__ import annotations

import json
import time
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError

from decider import parse_answer
from evaluation.checks import BUNDLE_TOOLS, CHECK_DIMENSION, evidence_box, trace_ids
from llm import LLM, cost
from prompts import JUDGE_RETRY, JUDGE_SYSTEM, JUDGE_USER
from schemas import Plan
from store import Request
from tools import ID_PATTERN, ToolBox

JUDGE_TOOLS = ("view_creative", "get_video_segments", "calc_metrics")
MAX_TOOL_TURNS = 4
MAX_RETRIES = 2
RANK = {"pass": 0, "partial": 1, "fail": 2, "needs_review": 3}
Grade = Literal["pass", "partial", "fail"]


class Dimension(BaseModel):
    verdict: Grade
    reasons: list[str] = Field(default_factory=list)


class JudgeAnswer(BaseModel):
    evidence: Dimension
    reasoning: Dimension
    decision: Dimension
    summary: str = ""


class Verdict(BaseModel):
    case_id: str
    evidence: Dimension | None
    reasoning: Dimension | None
    decision: Dimension | None
    overall: Literal["pass", "partial", "fail", "needs_review"]
    summary: str
    overrides: list[str] = Field(default_factory=list)
    checks: list[dict[str, Any]] = Field(default_factory=list)
    tool_calls: list[dict[str, Any]] = Field(default_factory=list)
    retries: int = 0
    usage: dict[str, int] = Field(default_factory=dict)
    cost_usd: float = 0.0
    seconds: float = 0.0


def _scope_label(scope: dict[str, Any] | None) -> str:
    keys = ("country", "region", "audience", "platform", "age_band", "language")
    return "/".join(str(scope.get(k)) for k in keys) if scope else "?"


def _reports(reports: dict[str, Any], kind: str) -> list[str]:
    out = []
    for name, rep in reports.items():
        value = rep.get("count") if kind == "outcome" else f"{rep.get('numerator')}/{rep.get('denominator')}"
        definition = str(rep.get("measurement_definition") or "")[:140]
        out.append(f"{name} {rep['report_id']} {value} {rep['status']} ({definition})")
    return out


def compact_performance(result: str) -> str:
    """One line per delivery with every report ID, count, status and definition; pooled pairs unchanged."""
    data = json.loads(result)
    lines = []
    for d in data.get("deliveries", []):
        who = "PEER " if d.get("is_peer") else ""
        lines.append(f"{who}{d['delivery_id']} {d['ad_id']} {d['scope_id']} [{_scope_label(d.get('scope'))}] "
                     f"{d.get('delivery_date')} spend ${d['spend_usd']} impr {d.get('impressions')} clicks "
                     f"{d.get('clicks')} interactions {d.get('interactions')} video_starts {d.get('video_starts')} | "
                     + "; ".join(_reports(d.get("outcome_events") or {}, "outcome")
                                 + _reports(d.get("secondary_metrics") or {}, "secondary")))
    pairs = json.dumps(data.get("by_ad_scope", []), separators=(",", ":"))
    return "deliveries:\n" + "\n".join(lines) + f"\nby_ad_scope (client ad x scope, pooled):\n{pairs}"


def bundle_text(box: ToolBox) -> str:
    results = {e["tool"]: e["result"] for e in box.trace if e["tool"] in BUNDLE_TOOLS}
    for name, text in results.items():  # compact separators; the request is sent separately
        data = json.loads(text)
        if name == "get_case_brief":
            data = {"campaign_brief": data.get("campaign_brief")}
        if name == "get_candidates":  # its evidence IDs repeat the compact performance lines
            for entry in data.get("ranked", []) + data.get("excluded", []):
                entry.pop("evidence", None)
        results[name] = json.dumps(data, separators=(",", ":"), ensure_ascii=False)
    if "get_performance" in results:
        results["get_performance"] = compact_performance(results["get_performance"])
    return "\n".join(f"[{name}]\n{results[name]}" for name in BUNDLE_TOOLS if name in results)


def calls_text(trace: list[dict[str, Any]]) -> str:
    """The decider's tool calls only: name, input and how many record IDs came back. No answers, no guard notes."""
    lines = [f"- {e['tool']} {json.dumps(e.get('input') or {})} -> {len(set(ID_PATTERN.findall(str(e['result']))))} IDs"
             for e in trace if e.get("type") == "tool"]
    return "\n".join(lines) + f"\n({len(trace_ids(trace))} distinct record IDs retrieved)" if lines else "(none)"


def _user_message(request: Request, plan: Plan, trace: list[dict[str, Any]], checks: list[dict[str, Any]],
                  box: ToolBox) -> str:
    return JUDGE_USER.format(case_id=request.case_id, request=request.model_dump_json(), bundle=bundle_text(box),
                             calls=calls_text(trace), checks=json.dumps(checks),
                             plan=plan.model_dump_json())


def _add_usage(total: dict[str, int], message: Any) -> None:
    u = message.usage
    for key, value in (("calls", 1), ("input", u.input_tokens), ("output", u.output_tokens),
                       ("cache_write", getattr(u, "cache_creation_input_tokens", 0) or 0),
                       ("cache_read", getattr(u, "cache_read_input_tokens", 0) or 0)):
        total[key] = total.get(key, 0) + value


def _parse(text: str) -> tuple[JudgeAnswer | None, str]:
    data, error = parse_answer(text)
    if data is None:
        return None, error
    try:
        return JudgeAnswer.model_validate(data), ""
    except ValidationError as exc:
        return None, "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())


def apply_checks(answer: JudgeAnswer, checks: list[dict[str, Any]]) -> tuple[dict[str, Dimension], list[str]]:
    """A failed code check forces its dimension to fail; the judge cannot argue a code fact away."""
    dims = {name: getattr(answer, name).model_copy(deep=True) for name in ("evidence", "reasoning", "decision")}
    overrides = []
    for c in checks:
        if c["passed"]:
            continue
        dim = dims[CHECK_DIMENSION[c["check"]]]
        dim.reasons.append(f"code check {c['check']} failed: {c['detail']}")
        if dim.verdict != "fail":
            overrides.append(f"{CHECK_DIMENSION[c['check']]}: {dim.verdict} -> fail (code check {c['check']})")
            dim.verdict = "fail"
    return dims, overrides


def _tool_turn(message: Any, box: ToolBox, used: list[dict[str, Any]]) -> list[dict[str, Any]]:
    results = []
    for b in message.content:
        if b.type != "tool_use":
            continue
        if len(used) >= MAX_TOOL_TURNS:
            output: Any = json.dumps({"error": "tool budget used up; answer now with the JSON verdict"})
        else:
            output = box.call(b.name, dict(b.input or {}))
            used.append({"tool": b.name, "input": dict(b.input or {})})
        results.append({"type": "tool_result", "tool_use_id": b.id, "content": output})
    return results


def _converse(request: Request, messages: list[dict[str, Any]], llm: LLM, box: ToolBox,
              state: dict[str, Any]) -> JudgeAnswer | None:
    while True:
        message = llm.create(JUDGE_SYSTEM, messages, box.schemas(), tag=request.case_id)
        _add_usage(state["usage"], message)
        messages.append({"role": "assistant",
                         "content": [b.model_dump(mode="json", exclude_none=True) for b in message.content]})
        if any(b.type == "tool_use" for b in message.content):  # every call gets a tool_result
            if state["tool_turns"] > MAX_TOOL_TURNS + 1:
                return None  # still calling tools after the budget-used errors: a person reviews this case
            state["tool_turns"] += 1
            messages.append({"role": "user", "content": _tool_turn(message, box, state["tool_calls"])})
            continue
        answer, problem = _parse("".join(b.text for b in message.content if b.type == "text"))
        if answer is not None or state["retries"] >= MAX_RETRIES:
            return answer
        state["retries"] += 1
        messages.append({"role": "user", "content": JUDGE_RETRY.format(problem=problem)})


def judge(request: Request, plan: Plan, trace: list[dict[str, Any]], checks: list[dict[str, Any]], llm: LLM,
          box: ToolBox | None = None) -> Verdict:
    start = time.time()
    box = box or evidence_box(request)
    tools = ToolBox(request, allowed=set(JUDGE_TOOLS))
    state: dict[str, Any] = {"usage": {}, "tool_calls": [], "tool_turns": 0, "retries": 0}
    messages = [{"role": "user", "content": _user_message(request, plan, trace, checks, box)}]
    answer = _converse(request, messages, llm, tools, state)
    common = {"case_id": request.case_id, "checks": checks, "tool_calls": state["tool_calls"],
              "retries": state["retries"], "usage": state["usage"],
              "cost_usd": round(cost(llm.model, state["usage"]), 6), "seconds": round(time.time() - start, 2)}
    if answer is None:
        return Verdict(evidence=None, reasoning=None, decision=None, overall="needs_review",
                       summary="The judge gave no parsable verdict after retries; a person must review this case.",
                       **common)
    dims, overrides = apply_checks(answer, checks)
    overall = max((d.verdict for d in dims.values()), key=RANK.__getitem__)
    return Verdict(evidence=dims["evidence"], reasoning=dims["reasoning"], decision=dims["decision"],
                   overall=overall, summary=answer.summary, overrides=overrides, **common)
