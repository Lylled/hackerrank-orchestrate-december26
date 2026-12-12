import json
from pathlib import Path
from typing import Any

import pytest
from test_guards import _box, _sample_json

from config import DATA_DIR
from decider import CaseResult
from guards import Violation
from llm import BudgetExceeded, QuotaExhausted
from runner import config_hash, run
from store import Request, load_requests
from writer import plan_to_row

SAMPLE = DATA_DIR / "sample_marketing_requests.csv"


def _requests(n: int = 4) -> list[Request]:
    return load_requests(SAMPLE)[:n]


class FakeDecide:
    """Returns the worked sample plan for each case; can fail on the k-th call."""

    def __init__(self, fail_on: int | None = None, error: type[Exception] = BudgetExceeded):
        self.calls: list[str] = []
        self.fail_on, self.error = fail_on, error

    def __call__(self, request: Request, llm: Any, max_turns: int = 20) -> CaseResult:
        self.calls.append(request.case_id)
        if self.fail_on is not None and len(self.calls) >= self.fail_on:
            raise self.error("stop")
        from guards import check, finalize
        plan, violations = check(_sample_json(request.case_id), request, _box(request.case_id))
        assert plan is not None
        return CaseResult(case_id=request.case_id, plan=finalize(plan, request), flagged=False,
                          violations=violations + [Violation("unretrieved_id", "example")], retries=1, turns=3,
                          trace=[{"type": "tool", "tool": "list_scopes", "input": {}, "result": "[]"}],
                          usage={"calls": 3, "input": 10, "output": 5, "cache_write": 0, "cache_read": 0},
                          cost_usd=0.01, seconds=0.1)


def _rows(results: list[CaseResult]) -> list[list[str]]:
    return [plan_to_row(r.case_id, r.plan) for r in results]


def _run(tmp: Path, decide: FakeDecide, model: str = "claude-haiku-5-5", **kw: Any) -> list[CaseResult]:
    return run(_requests(), model, tmp, max_usd=1.0, workers=1, decide_fn=decide, llm=object(), **kw)


def test_resume_skips_done(tmp_path: Path) -> None:
    clean = _run(tmp_path / "clean", FakeDecide())
    first = _run(tmp_path / "run", FakeDecide(fail_on=3))
    assert [r.case_id for r in first] == [r.case_id for r in clean[:2]]
    again = FakeDecide()
    resumed = _run(tmp_path / "run", again)
    assert len(again.calls) == 2
    assert _rows(resumed) == _rows(clean)
    lines = (tmp_path / "run" / "checkpoint.jsonl").read_text().splitlines()
    assert len({json.loads(line)["case_id"] for line in lines}) == len(lines) == 4
    assert resumed[0].violations[-1] == Violation("unretrieved_id", "example")


def test_config_change_invalidates(tmp_path: Path) -> None:
    assert config_hash("claude-haiku-5-5") != config_hash("claude-sonnet-5-5")
    _run(tmp_path, FakeDecide())
    other = FakeDecide()
    _run(tmp_path, other, model="claude-sonnet-5-5")
    assert len(other.calls) == 4


def test_no_resume_reruns_everything(tmp_path: Path) -> None:
    _run(tmp_path, FakeDecide())
    again = FakeDecide()
    _run(tmp_path, again, resume=False)
    assert len(again.calls) == 4


def test_quota_stop_keeps_done_rows(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    done = _run(tmp_path, FakeDecide(fail_on=3, error=QuotaExhausted))
    assert len(done) == 2
    assert "2 done, 2 remaining" in capsys.readouterr().out
    traces = sorted(p.name for p in (tmp_path / "traces").iterdir())
    assert traces == [f"{r.case_id}.jsonl" for r in done]


def test_case_crash_is_recorded_not_fatal(tmp_path: Path) -> None:
    done = _run(tmp_path, FakeDecide(fail_on=4, error=RuntimeError))
    assert len(done) == 3
    errors = (tmp_path / "errors.jsonl").read_text().splitlines()
    assert json.loads(errors[0])["error"].startswith("RuntimeError")


def test_config_hash_covers_every_model_facing_text() -> None:
    """Tool notes and guard hints live in prompts.py; a change to any of them must invalidate old checkpoints."""
    from runner import _HASHED_SOURCES
    assert "prompts.py" in _HASHED_SOURCES
