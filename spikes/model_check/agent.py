"""SPIKE (throwaway): minimal decider loop used only to compare models on cost and quality."""
from __future__ import annotations

import json
import os
import re
import time
from typing import Any

import anthropic

from data_tools import CaseTools

PRICES = {  # USD per million tokens: input, output, cache write, cache read
    "claude-opus-5-5": (4.0, 20.0, 5.0, 0.20),
    "claude-sonnet-5-5": (2.0, 10.0, 2.5, 0.10),
    "claude-haiku-5-5": (0.10, 0.50, 0.125, 0.01),
}

SYSTEM = """You are a media-planning analyst for a marketing agency. For one client request you decide which
existing campaign ads to fund, in which eligible scopes, and how much; you may recommend creative edits and
completed-comparison findings or a proposed A/B test. Use only evidence returned by your tools; tools already
hide data published after the request's as_of cutoff. Never invent IDs, numbers or sources.

Rules:
1. Fund only ads with ad_source 'campaign' in scopes with eligible=1. Never exceed the scope cap, any ad limit in
   effect at the cutoff, or the budget. Prefer one ad per scope unless the request says otherwise.
2. Fund an ad in a scope only if its primary result is confirmed and its secondary metric meets the limit with a
   confirmed value. Pending or unavailable secondary results cannot justify funding.
3. Optimise the request's objective: cost_per_outcome -> lowest cost per qualifying outcome; net_value -> highest
   value net of costs using values given in the request; max_confirmed_outcomes -> most qualifying outcomes.
4. Read the request text carefully: it may redefine what counts (e.g. households vs individuals) or add extra rules.
5. Use completed A/B comparisons to say what they support; credit a specific element only if the comparison
   isolates it. Propose a future test when more evidence would change the decision; include cost and timing
   fields when the request gives test prices or dates.
6. Inspect creatives (view_creative) when a creative detail could change what you fund or test; cite timestamps,
   image details or exact copy.
7. Budget you cannot support stays unallocated; say what evidence would change that.
8. Call check_plan on your allocations before answering.

Final answer: one JSON object in a ```json fenced block with keys allocations_json, unallocated_budget_usd,
decision_metrics_json, creative_recommendations_json, comparisons_json, evidence_refs_json, rationale.
Shapes (all *_json are arrays of objects):
allocations_json: [{"ad_variant_id":"ad_12","scope":{"scope_id":"scope_110"},"allocation_usd":55}]
decision_metrics_json: [{"ad_variant_id":"ad_12","scope":{"scope_id":"scope_110"},
  "primary":{"name":"cost_per_outcome","value":9.0,"unit":"USD","status":"confirmed"},
  "secondary":{"name":"<metric>","value":4.0,"unit":"percent","status":"confirmed","operator":"<=","limit":10,
  "meets_limit":true}}]   status in confirmed|pending|unavailable|partial_window|projected
creative_recommendations_json: [{"ad_variant_id":"ad_13","element":"video opening","reference":"00:03-00:04",
  "proposed_change":"...","reason":"...","source_id":"video-segment_02"}]
comparisons_json: analyzed: {"status":"analyzed","comparison_id":"ab-test_01","arms":["arm_01","arm_02"],
  "varied":[...],"held_fixed":[...],"finding":"..."}; proposed: {"status":"proposed","comparison_id":null,
  "arms":[...],"varied":[...],"held_fixed":[...],"decision_rule":"..."} plus estimated_cost_usd,
  available_for_test_usd, fits_budget, fits_deadline when prices/dates are given.
evidence_refs_json: [{"source_id":"secondary-report_02","detail":"what it supports"}]
rationale: 1-3 sentences on how the plan fits goal, budget and secondary limit."""

TOOLS = [
    {"name": "get_case_brief", "description": "Request row (question, as_of, budget, objective, success_event, "
     "secondary metric/limit) and the campaign brief.", "input_schema": {"type": "object", "properties": {}}},
    {"name": "list_scopes", "description": "This case's scopes: market, audience, platform, language, eligibility "
     "and scope spend cap.", "input_schema": {"type": "object", "properties": {}}},
    {"name": "list_ads", "description": "Campaign and peer ads: copy, CTA, media path, ad_source.",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "get_delivery_performance", "description": "Every delivery of this case's scopes and of peer ads, with "
     "latest outcome and secondary reports visible at the cutoff, computed cost per success event and secondary "
     "rate with meets_limit.", "input_schema": {"type": "object", "properties": {}}},
    {"name": "get_ad_limits", "description": "Ad-specific spend/capacity limits for this case's scopes reported by "
     "the cutoff.", "input_schema": {"type": "object", "properties": {}}},
    {"name": "get_ab_tests", "description": "Completed A/B comparisons involving this case's deliveries: arms, "
     "deliveries, changed element, held fixed.", "input_schema": {"type": "object", "properties": {}}},
    {"name": "get_video_segments", "description": "Per-timestamp playback retention and CTA clicks for a video "
     "delivery.", "input_schema": {"type": "object", "properties": {"delivery_id": {"type": "string"}},
                                   "required": ["delivery_id"]}},
    {"name": "view_creative", "description": "Ad copy/CTA plus the image or timestamped video frames.",
     "input_schema": {"type": "object", "properties": {"ad_id": {"type": "string"}}, "required": ["ad_id"]}},
    {"name": "check_plan", "description": "Validate allocations against eligibility, caps, ad limits and budget.",
     "input_schema": {"type": "object", "properties": {"allocations": {"type": "array", "items": {"type": "object"}}},
                      "required": ["allocations"]}},
]

REQUIRED = ["allocations_json", "unallocated_budget_usd", "decision_metrics_json", "creative_recommendations_json",
            "comparisons_json", "evidence_refs_json", "rationale"]


def _run_tool(tools: CaseTools, name: str, args: dict[str, Any]) -> Any:
    if name == "view_creative":
        return tools.view_creative(args["ad_id"])
    if name == "get_video_segments":
        return tools.get_video_segments(args["delivery_id"])
    if name == "check_plan":
        return tools.check_plan(args.get("allocations", []))
    return getattr(tools, name)()


def _parse_plan(text: str) -> tuple[dict[str, Any] | None, str]:
    m = re.search(r"```json\s*(\{.*\})\s*```", text, re.S)
    if not m:
        return None, "No ```json block found."
    try:
        plan = json.loads(m.group(1))
    except json.JSONDecodeError as e:
        return None, f"Invalid JSON: {e}"
    missing = [k for k in REQUIRED if k not in plan]
    return (None, f"Missing keys: {missing}") if missing else (plan, "")


def run_case(req: dict[str, str], model: str, max_turns: int = 20) -> dict[str, Any]:
    client = anthropic.Anthropic(api_key=os.environ["BUYORWAIT_ANTHROPIC_API_KEY"],
                                 base_url="https://api.anthropic.com")
    tools = CaseTools(req)
    messages: list[dict[str, Any]] = [{"role": "user", "content":
                                       f"Case {req['case_id']}. Investigate with your tools and answer:\n"
                                       f"{req['question']}"}]
    usage = {"calls": 0, "input": 0, "output": 0, "cache_write": 0, "cache_read": 0}
    trace, retries, schema_failures, plan = [], 0, 0, None
    t0 = time.time()
    for _turn in range(max_turns):
        _mark_cache(messages)
        with client.messages.stream(model=model, max_tokens=32000, system=SYSTEM, tools=TOOLS, messages=messages,
                                    output_config={"effort": "medium"}) as s:
            resp = s.get_final_message()
        u = resp.usage
        usage["calls"] += 1
        usage["input"] += u.input_tokens
        usage["output"] += u.output_tokens
        usage["cache_write"] += u.cache_creation_input_tokens or 0
        usage["cache_read"] += u.cache_read_input_tokens or 0
        messages.append({"role": "assistant", "content": resp.content})
        if resp.stop_reason == "tool_use":
            results = []
            for b in resp.content:
                if b.type != "tool_use":
                    continue
                try:
                    out = _run_tool(tools, b.name, b.input)
                    content = out if b.name == "view_creative" else json.dumps(out, default=str)
                    results.append({"type": "tool_result", "tool_use_id": b.id, "content": content})
                except Exception as e:  # tool errors go back to the model
                    results.append({"type": "tool_result", "tool_use_id": b.id, "is_error": True,
                                    "content": f"{type(e).__name__}: {e}"})
                trace.append({"tool": b.name, "input": b.input})
            messages.append({"role": "user", "content": results})
            continue
        text = "".join(b.text for b in resp.content if b.type == "text")
        plan, err = _parse_plan(text)
        if plan is not None:
            break
        schema_failures += 1
        if retries >= 2:
            break
        retries += 1
        messages.append({"role": "user", "content": f"Your answer was not valid: {err} Reply again with the "
                         "complete JSON object in a ```json block."})
    return {"case_id": req["case_id"], "model": model, "plan": plan, "trace": trace, "retries": retries,
            "schema_failures": schema_failures, "usage": usage, "cost_usd": cost(model, usage),
            "seconds": round(time.time() - t0, 1), "retrieved": sorted(tools.retrieved)}


def _mark_cache(messages: list[dict[str, Any]]) -> None:
    """Put one cache breakpoint on the newest user message (and drop older ones)."""
    for m in messages:
        if m["role"] == "user" and isinstance(m["content"], list):
            for blk in m["content"]:
                if isinstance(blk, dict):
                    blk.pop("cache_control", None)
    last = messages[-1]
    if isinstance(last["content"], str):
        last["content"] = [{"type": "text", "text": last["content"]}]
    last["content"][-1]["cache_control"] = {"type": "ephemeral"}


def cost(model: str, u: dict[str, int]) -> float:
    pi, po, pw, pr = PRICES[model]
    return round((u["input"] * pi + u["output"] * po + u["cache_write"] * pw + u["cache_read"] * pr) / 1e6, 4)
