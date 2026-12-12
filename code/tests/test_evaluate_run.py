"""Evaluator over a whole run: resumable verdict checkpoint, sealed holdout verdicts, evaluation.md report."""

import json
from pathlib import Path

from test_checks import _req, _trace, _worked
from test_decider import ScriptedLLM
from test_judge import _verdict

from decider import CaseResult
from evaluation.main import evaluate_run, load_verdicts, write_report
from runner import result_to_json

CASES = ["case_01", "case_02", "case_03"]
SEALED = frozenset({"case_02"})  # stands in for a holdout case


def _fake_run(run_dir: Path) -> None:
    for case_id in CASES:
        base = run_dir / "sealed" if case_id in SEALED else run_dir
        (base / "traces").mkdir(parents=True, exist_ok=True)
        trace = _trace(_req(case_id))
        (base / "traces" / f"{case_id}.jsonl").write_text("".join(json.dumps(e) + "\n" for e in trace),
                                                          encoding="utf-8")
        result = CaseResult(case_id=case_id, plan=_worked(case_id), flagged=False, violations=[], retries=0, turns=3)
        with (base / "checkpoint.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"model": "m", "case_id": case_id, "config_hash": "h", "ts": 1.0,
                                 "result": result_to_json(result)}) + "\n")


def _evaluate(tmp_path: Path, llm: ScriptedLLM) -> dict:
    return evaluate_run(tmp_path / "run", [_req(c) for c in CASES], llm, tmp_path / "run" / "eval",  # type: ignore[arg-type]
                        sealed=SEALED, workers=2)


def test_evaluates_every_case_and_resumes_without_new_calls(tmp_path: Path) -> None:
    _fake_run(tmp_path / "run")
    llm = ScriptedLLM(repeat=_verdict())
    verdicts = _evaluate(tmp_path, llm)
    assert sorted(verdicts) == CASES and len(llm.requests) == 3
    again = ScriptedLLM(repeat=_verdict())
    assert sorted(_evaluate(tmp_path, again)) == CASES and again.requests == []


def test_holdout_verdicts_are_sealed(tmp_path: Path) -> None:
    _fake_run(tmp_path / "run")
    _evaluate(tmp_path, ScriptedLLM(repeat=_verdict()))
    eval_dir = tmp_path / "run" / "eval"
    assert "case_02" not in (eval_dir / "verdicts.jsonl").read_text(encoding="utf-8")
    assert "case_02" in (eval_dir / "sealed" / "verdicts.jsonl").read_text(encoding="utf-8")
    assert sorted(load_verdicts(eval_dir)) == CASES


def test_report_has_one_verdict_per_open_case_and_holdout_in_aggregate(tmp_path: Path) -> None:
    _fake_run(tmp_path / "run")
    verdicts = _evaluate(tmp_path, ScriptedLLM(repeat=_verdict()))
    out = tmp_path / "evaluation.md"
    write_report(verdicts, out, sealed=SEALED, title="test run")
    text = out.read_text(encoding="utf-8")
    assert text.count("### case_01") == 1 and text.count("### case_03") == 1
    assert "case_02" not in text
    assert "Sealed holdout cases: 1 (pass 1)" in text
    assert "| pass | 2 |" in text
