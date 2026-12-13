"""usage_report.md from a run's call logs: tokens and cost per stage and model, plus retry/hallucination telemetry."""

import json
from pathlib import Path

from test_checks import _worked

from decider import CaseResult
from evaluation.usage import usage_report
from guards import Violation
from runner import result_to_json


def _call(model: str, tag: str, inp: int, out: int, cost: float, cached: bool = False) -> str:
    return json.dumps({"ts": "t", "tag": tag, "model": model, "request_sha256": "x", "cached": cached,
                       "stop_reason": "end_turn", "cost_usd": cost, "seconds": 1.0, "output": [],
                       "usage": {"input": inp, "output": out, "cache_write": 10, "cache_read": 100}}) + "\n"


def _fake_run(root: Path) -> Path:
    run = root / "final"
    (run / "sealed").mkdir(parents=True)
    (run / "calls.jsonl").write_text(_call("claude-sonnet-5-5", "case_01", 5, 200, 0.02)
                                     + _call("claude-sonnet-5-5", "case_01", 5, 100, 0.01)
                                     + _call("claude-sonnet-5-5", "case_03", 5, 100, 0.0, cached=True),
                                     encoding="utf-8")
    (run / "sealed" / "calls.jsonl").write_text(_call("claude-sonnet-5-5", "case_02", 5, 100, 0.03),
                                                encoding="utf-8")
    (run / "eval_dev").mkdir()
    (run / "eval_dev" / "calls.jsonl").write_text(_call("claude-haiku-5-5", "case_01", 50, 20, 0.001),
                                                  encoding="utf-8")
    (run / "eval_evaluator_audit").mkdir()
    (run / "eval_evaluator_audit" / "calls.jsonl").write_text(_call("claude-opus-5-5", "case_01", 50, 20, 0.07),
                                                              encoding="utf-8")
    results = [CaseResult(case_id="case_01", plan=_worked("case_01"), flagged=False, retries=1, turns=4,
                          violations=[Violation("non_record_source", "x")]),
               CaseResult(case_id="case_03", plan=_worked("case_03"), flagged=True, retries=2, turns=6,
                          violations=[Violation("schema", "y"), Violation("schema", "z")])]
    with (run / "checkpoint.jsonl").open("w", encoding="utf-8") as fh:
        for r in results:
            fh.write(json.dumps({"model": "claude-sonnet-5-5", "case_id": r.case_id, "config_hash": "h",
                                 "ts": 1.0, "result": result_to_json(r)}) + "\n")
    return run


def test_usage_report_totals_per_stage_and_model(tmp_path: Path) -> None:
    text = usage_report(_fake_run(tmp_path), cap_usd=100)
    assert "| decider | claude-sonnet-5-5 | 4 | 1 | 20 | 500 | 40 | 400 | $0.0600 |" in text
    assert "| judge (eval_dev) | claude-haiku-5-5 | 1 | 0 | 50 | 20 | 10 | 100 | $0.0010 |" in text
    assert "| audit (eval_evaluator_audit) | claude-opus-5-5 | 1 | 0 |" in text
    assert "**Total: $0.1310**" in text and "of the USD 100 project cap" in text


def test_usage_report_has_retry_and_hallucination_telemetry(tmp_path: Path) -> None:
    text = usage_report(_fake_run(tmp_path), cap_usd=100)
    assert "| cases with a retry | 2 |" in text and "| retries | 3 |" in text
    assert "| flagged for review | 1 |" in text
    assert "| non_record_source | 1 |" in text and "| schema | 2 |" in text


def test_usage_report_never_names_sealed_cases(tmp_path: Path) -> None:
    assert "case_02" not in usage_report(_fake_run(tmp_path), cap_usd=100)


def test_decider_cost_per_case_comes_from_paid_calls(tmp_path: Path) -> None:
    """egm-lite finding 3: per-case cost must agree with the call log (cached replays $0), not with the token
    counts a cached response still carries."""
    text = usage_report(_fake_run(tmp_path), cap_usd=100)
    assert "Decider cost per case: $0.0300 over 2 cases." in text


def test_usage_report_has_provider_totals_and_per_request_averages(tmp_path: Path) -> None:
    """problem_statement.md: provider and model names, calls, input and output tokens, total tokens, average tokens
    per request, total and per-request cost, per-model breakdown and overall totals (requests = cases in the run)."""
    text = usage_report(_fake_run(tmp_path), cap_usd=100)
    assert "Provider: Anthropic" in text
    assert "| all stages | all models | 6 | 1 | 120 | 540 | 60 | 600 | $0.1310 |" in text
    assert "Total tokens: 1320 (input 120, output 540, cache write 60, cache read 600)" in text
    assert "Average per request: 660 tokens, $0.0655 over 2 requests." in text
