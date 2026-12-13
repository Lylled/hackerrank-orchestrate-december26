"""Decider agent: a bounded tool loop that returns a plan checked by the guards."""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from typing import Any

from guards import Violation, check, fallback, finalize
from llm import LLM, cost
from prompts import DECIDER_RETRY, DECIDER_SYSTEM, DECIDER_USER
from schemas import Plan
from store import Request
from tools import ToolBox

MAX_RETRIES = 2
# Token budget per case (input + output + cache, all turns). I3b Sonnet runs used median 32k, max 101k.
MAX_CASE_TOKENS = 300_000
# Problems that make a plan reviewable but not unsafe: after the retries the plan is kept and flagged.
SOFT = {"unsupported_reason"}
# Style problems: retried, but if only these remain the plan is kept and not flagged (never a fallback).
STYLE = {"rationale_too_long"}


@dataclass
class CaseResult:
    case_id: str
    plan: Plan
    flagged: bool
    violations: list[Violation]
    retries: int
    turns: int
    trace: list[dict[str, Any]] = field(default_factory=list)
    usage: dict[str, int] = field(default_factory=dict)
    cost_usd: float = 0.0
    seconds: float = 0.0


def parse_answer(text: str) -> tuple[dict[str, Any] | None, str]:
    """The last ```json block, else the outermost {...}; returns (plan_json, error)."""
    blocks = re.findall(r"```json\s*(.*?)```", text, re.S)
    candidate = blocks[-1] if blocks else text[text.find("{"): text.rfind("}") + 1]
    if not candidate.strip():
        return None, "no JSON object found; reply with the plan in a ```json block"
    try:
        data = json.loads(candidate)
    except json.JSONDecodeError as exc:
        return None, f"invalid JSON: {exc}"
    if isinstance(data, list) and len(data) == 1:
        data = data[0]  # a single plan wrapped in a list is a format slip, not a different answer
    if not isinstance(data, dict):
        return None, "the JSON must be one object"
    return data, ""


def _block(b: Any) -> dict[str, Any]:
    return b if isinstance(b, dict) else b.model_dump(mode="json", exclude_none=True)


def _add_usage(total: dict[str, int], message: Any) -> None:
    u = message.usage
    total["calls"] += 1
    total["input"] += u.input_tokens
    total["output"] += u.output_tokens
    total["cache_write"] += getattr(u, "cache_creation_input_tokens", 0) or 0
    total["cache_read"] += getattr(u, "cache_read_input_tokens", 0) or 0


def _tokens(usage: dict[str, int]) -> int:
    return usage["input"] + usage["output"] + usage["cache_write"] + usage["cache_read"]


def _one_schema_per_answer(found: list[Violation]) -> list[Violation]:
    """Telemetry counts one schema violation per rejected answer, however many fields it broke."""
    schema = [v.detail for v in found if v.type == "schema"]
    rest = [v for v in found if v.type != "schema"]
    return ([Violation("schema", "; ".join(schema))] if schema else []) + rest


def _answer_tool_calls(message: Any, box: ToolBox, events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Run every tool call in the turn and return one tool_result per call (the API requires all of them)."""
    results = []
    for b in message.content:
        if b.type == "tool_use":
            output = box.call(b.name, dict(b.input or {}))
            results.append({"type": "tool_result", "tool_use_id": b.id, "content": output})
            events.append({"type": "tool", **box.trace[-1]})
    return results


def _check_answer(text: str, request: Request, box: ToolBox) -> tuple[Plan | None, list[Violation]]:
    """Parse and guard one final answer: (plan if it validated, violations)."""
    data, error = parse_answer(text)
    if data is None:
        return None, [Violation("schema", error)]
    return check(data, request, box)


def _settle(request: Request, box: ToolBox, acceptable: tuple[Plan, list[Violation]] | None,
            last: list[Violation], partial: Plan | None, events: list[dict[str, Any]], stop_reason: str
            ) -> tuple[Plan, bool]:
    """No clean plan after the retries: keep the latest draft with only soft/style problems (flagged unless they
    are all style), else the fallback plan (flagged)."""
    if acceptable is not None:
        flagged = not all(v.type in STYLE for v in acceptable[1])
        events.append({"type": "kept_flagged" if flagged else "kept",
                       "reason": "only soft or style violations left after retries"})
        return finalize(acceptable[0], request, box), flagged
    events.append({"type": "fallback", "reason": stop_reason})
    return fallback(request, last, partial, box), True


def decide(request: Request, llm: LLM, max_turns: int = 20, toolbox: ToolBox | None = None,
           max_case_tokens: int = MAX_CASE_TOKENS) -> CaseResult:
    """Run one case. toolbox is for tests and the planted-injection check; production builds a clean one."""
    start, box = time.time(), toolbox or ToolBox(request)
    messages: list[dict[str, Any]] = [
        {"role": "user", "content": DECIDER_USER.format(case_id=request.case_id, question=request.question)}]
    usage = {"calls": 0, "input": 0, "output": 0, "cache_write": 0, "cache_read": 0}
    events: list[dict[str, Any]] = []
    violations: list[Violation] = []
    last: list[Violation] = []
    partial: Plan | None = None
    acceptable: tuple[Plan, list[Violation]] | None = None  # latest draft with only soft/style problems
    plan: Plan | None = None
    retries = turns = 0
    while turns < max_turns and plan is None and _tokens(usage) < max_case_tokens:
        message = llm.create(DECIDER_SYSTEM, messages, box.schemas(), tag=request.case_id)
        turns += 1
        _add_usage(usage, message)
        messages.append({"role": "assistant", "content": [_block(b) for b in message.content]})
        if any(b.type == "tool_use" for b in message.content):  # answer every call, whatever the stop reason
            messages.append({"role": "user", "content": _answer_tool_calls(message, box, events)})
            continue
        text = "".join(b.text for b in message.content if b.type == "text")
        events.append({"type": "answer", "text": text, "stop_reason": message.stop_reason})
        checked, last = _check_answer(text, request, box)
        partial = checked or partial
        if checked is not None and not last:
            plan = finalize(checked, request, box)
            break
        if checked is not None and all(v.type in SOFT | STYLE for v in last):
            acceptable = (checked, last)
        violations += _one_schema_per_answer(last)
        events.append({"type": "guard", "violations": [v.__dict__ for v in last]})
        if retries >= MAX_RETRIES:
            break
        retries += 1
        problems = "\n".join(f"- {v.type}: {v.detail}" for v in last)
        messages.append({"role": "user", "content": DECIDER_RETRY.format(problems=problems)})
    flagged = False
    if plan is None:
        stop_reason = ("token budget" if _tokens(usage) >= max_case_tokens else
                       "turn cap" if turns >= max_turns else "guard failures")
        plan, flagged = _settle(request, box, acceptable, last, partial, events, stop_reason)
    return CaseResult(case_id=request.case_id, plan=plan, flagged=flagged, violations=violations, retries=retries,
                      turns=turns, trace=events, usage=usage, cost_usd=round(cost(llm.model, usage), 6),
                      seconds=round(time.time() - start, 2))
