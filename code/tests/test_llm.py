import json
from pathlib import Path
from typing import Any

import anthropic
import httpx2 as httpx
import pytest
from anthropic.types import Message, TextBlock, Usage

from llm import LLM, BudgetExceeded, QuotaExhausted, cost


def _message(text: str = "ok", input_tokens: int = 1000, output_tokens: int = 100) -> Message:
    return Message(id="msg_1", type="message", role="assistant", model="claude-haiku-5-5",
                   content=[TextBlock(type="text", text=text)], stop_reason="end_turn", stop_sequence=None,
                   usage=Usage(input_tokens=input_tokens, output_tokens=output_tokens,
                               cache_creation_input_tokens=0, cache_read_input_tokens=0))


def _text(message: Message) -> str:
    block = message.content[0]
    assert isinstance(block, TextBlock)
    return block.text


def _status_error(cls: type, code: int, msg: str = "err") -> Exception:
    response = httpx.Response(code, request=httpx.Request("POST", "https://api.anthropic.com/v1/messages"))
    return cls(msg, response=response, body=None)


class _Stream:
    def __init__(self, outcome: Any):
        self.outcome = outcome

    def __enter__(self) -> "_Stream":
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def get_final_message(self) -> Message:
        return self.outcome


class FakeClient:
    def __init__(self, outcomes: list[Any]):
        self.outcomes = outcomes
        self.calls: list[dict[str, Any]] = []
        self.messages = self

    def stream(self, **kwargs: Any) -> _Stream:
        self.calls.append(kwargs)
        return _Stream(self.outcomes.pop(0))


def _llm(tmp_path: Path, outcomes: list[Any], max_usd: float = 1.0, model: str = "claude-haiku-5-5") -> LLM:
    return LLM(model, tmp_path, max_usd, client=FakeClient(outcomes), backoff_seconds=0)


def test_cost_haiku() -> None:
    assert cost("claude-haiku-5-5", {"input": 1_000_000, "output": 0, "cache_write": 0, "cache_read": 0}) == 0.10
    assert cost("claude-opus-5-5", {"input": 0, "output": 1_000_000, "cache_write": 0, "cache_read": 0}) == 20.0


def test_call_logged_without_key(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BUYORWAIT_ANTHROPIC_API_KEY", "sk-test-secret-value")
    llm = _llm(tmp_path, [_message()])
    llm.create("sys", [{"role": "user", "content": "hi"}], None, tag="case_01")
    line = json.loads((tmp_path / "calls.jsonl").read_text().splitlines()[0])
    assert line["tag"] == "case_01" and line["usage"]["input"] == 1000 and line["cost_usd"] > 0
    assert "sk-test-secret-value" not in (tmp_path / "calls.jsonl").read_text()


def test_spend_accumulates(tmp_path: Path) -> None:
    llm = _llm(tmp_path, [_message(input_tokens=1_000_000, output_tokens=0)] * 2)
    llm.create("sys", [{"role": "user", "content": "a"}], None)
    llm.create("sys", [{"role": "user", "content": "b"}], None)
    assert llm.spent_usd == pytest.approx(0.20)


def test_budget_guard_blocks_call(tmp_path: Path) -> None:
    llm = _llm(tmp_path, [_message(input_tokens=1_000_000, output_tokens=0), _message()], max_usd=0.05)
    llm.create("sys", [{"role": "user", "content": "a"}], None)
    with pytest.raises(BudgetExceeded):
        llm.create("sys", [{"role": "user", "content": "b"}], None)


def test_rate_limit_then_success(tmp_path: Path) -> None:
    llm = _llm(tmp_path, [_status_error(anthropic.RateLimitError, 429), _message("done")])
    msg = llm.create("sys", [{"role": "user", "content": "a"}], None)
    assert _text(msg) == "done"


def test_rate_limit_then_quota(tmp_path: Path) -> None:
    llm = _llm(tmp_path, [_status_error(anthropic.RateLimitError, 429)] * 6)
    with pytest.raises(QuotaExhausted):
        llm.create("sys", [{"role": "user", "content": "a"}], None)


def test_low_credit_is_quota(tmp_path: Path) -> None:
    error = _status_error(anthropic.BadRequestError, 400, "Your credit balance is too low to access the API")
    with pytest.raises(QuotaExhausted):
        _llm(tmp_path, [error]).create("sys", [{"role": "user", "content": "a"}], None)


def test_cache_breakpoint_on_last_user_message(tmp_path: Path) -> None:
    llm = _llm(tmp_path, [_message()])
    messages: list[dict[str, Any]] = [{"role": "user", "content": "hi"}]
    llm.create("sys", messages, None)
    sent = llm.client.calls[0]["messages"]
    assert sent[-1]["content"][-1]["cache_control"] == {"type": "ephemeral"}
    assert messages == [{"role": "user", "content": "hi"}]


def test_request_settings(tmp_path: Path) -> None:
    llm = _llm(tmp_path, [_message()])
    llm.create("sys", [{"role": "user", "content": "hi"}], [{"name": "t", "description": "d", "input_schema": {}}])
    sent = llm.client.calls[0]
    assert sent["model"] == "claude-haiku-5-5" and sent["output_config"] == {"effort": "medium"}
    assert "temperature" not in sent and sent["tools"][0]["name"] == "t"


def test_response_cache_hit_costs_nothing(tmp_path: Path) -> None:
    first = LLM("claude-haiku-5-5", tmp_path, 1.0, client=FakeClient([_message("cached")]), cache_dir=tmp_path / "c")
    first.create("sys", [{"role": "user", "content": "same"}], None)
    second = LLM("claude-haiku-5-5", tmp_path, 1.0, client=FakeClient([]), cache_dir=tmp_path / "c")
    msg = second.create("sys", [{"role": "user", "content": "same"}], None)
    assert _text(msg) == "cached" and second.spent_usd == 0
