"""Anthropic client wrapper: streaming calls, per-call JSONL log, response cache, spend guard, retries.

The API key is read from the environment and never logged. Spend is tracked per LLM instance
(one per run); a call is refused once spent_usd reaches max_usd. With parallel workers a run can
overshoot by at most one in-flight call per worker.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from pathlib import Path
from typing import Any

import anthropic
from anthropic.types import Message

from config import API_BASE_URL, API_KEY_ENV, PRICES
from sealing import artifact_dir, default_sealed

TRANSIENT = (anthropic.RateLimitError, anthropic.OverloadedError, anthropic.InternalServerError,
             anthropic.ServiceUnavailableError, anthropic.APIConnectionError, anthropic.APITimeoutError)
QUOTA = (anthropic.PaymentRequiredError, anthropic.EnforcedSpendLimitReachedError)
MAX_ATTEMPTS = 6


class BudgetExceeded(Exception):
    """The run's spend cap is reached; stop cleanly."""


class QuotaExhausted(Exception):
    """Rate limits or credit exhausted after retries; rerun the same command later."""


def cost(model: str, usage: dict[str, int]) -> float:
    p_in, p_out, p_write, p_read = PRICES[model]
    total = (usage["input"] * p_in + usage["output"] * p_out + usage["cache_write"] * p_write
             + usage["cache_read"] * p_read) / 1e6
    return round(total, 6)


def _jsonable(value: Any) -> Any:
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_jsonable(v) for v in value]
    return value


def _with_cache_breakpoint(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Copy of messages with one cache breakpoint on the newest message (caller's list untouched)."""
    payload = list(messages)
    last = dict(payload[-1])
    content = last["content"]
    blocks = [{"type": "text", "text": content}] if isinstance(content, str) else [_jsonable(b) for b in content]
    blocks[-1] = {**blocks[-1], "cache_control": {"type": "ephemeral"}}
    last["content"] = blocks
    payload[-1] = last
    return payload


class LLM:
    def __init__(self, model: str, run_dir: Path, max_usd: float, client: Any | None = None,
                 cache_dir: Path | None = None, backoff_seconds: float = 5.0, effort: str = "medium",
                 sealed: frozenset[str] | None = None):
        self.model, self.max_usd, self.effort = model, max_usd, effort
        self.run_dir, self.cache_dir, self.backoff = run_dir, cache_dir, backoff_seconds
        self.client: Any = client or anthropic.Anthropic(api_key=os.environ[API_KEY_ENV], base_url=API_BASE_URL)
        self.sealed = default_sealed() if sealed is None else sealed
        self.spent_usd = 0.0
        self.usage = {"calls": 0, "input": 0, "output": 0, "cache_write": 0, "cache_read": 0}
        self._lock = threading.Lock()
        run_dir.mkdir(parents=True, exist_ok=True)

    def create(self, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None,
               max_tokens: int = 32000, tag: str = "") -> Message:
        request: dict[str, Any] = {
            "model": self.model, "max_tokens": max_tokens, "output_config": {"effort": self.effort},
            "system": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            "messages": _with_cache_breakpoint(messages)}
        if tools:
            request["tools"] = tools
        key = hashlib.sha256(json.dumps(_jsonable(request), sort_keys=True).encode()).hexdigest()
        cached = self._cache_get(key)
        if cached is not None:
            self._log(tag, key, cached, {"input": 0, "output": 0, "cache_write": 0, "cache_read": 0}, 0.0, cached=True)
            return cached
        with self._lock:
            if self.spent_usd >= self.max_usd:
                raise BudgetExceeded(f"spent ${self.spent_usd:.2f} of ${self.max_usd:.2f}")
        start = time.time()
        message = self._call_with_retries(request)
        usage = {"input": message.usage.input_tokens, "output": message.usage.output_tokens,
                 "cache_write": message.usage.cache_creation_input_tokens or 0,
                 "cache_read": message.usage.cache_read_input_tokens or 0}
        self._account(usage)
        self._log(tag, key, message, usage, time.time() - start)
        self._cache_put(key, message)
        return message

    def _call_with_retries(self, request: dict[str, Any]) -> Message:
        for attempt in range(MAX_ATTEMPTS):
            try:
                with self.client.messages.stream(**request) as stream:
                    return stream.get_final_message()
            except QUOTA as exc:
                raise QuotaExhausted(str(exc)) from exc
            except anthropic.BadRequestError as exc:
                if "credit balance" in str(exc).lower():
                    raise QuotaExhausted(str(exc)) from exc
                raise
            except TRANSIENT:
                time.sleep(self.backoff * (2 ** attempt))
        raise QuotaExhausted(f"rate limited or overloaded after {MAX_ATTEMPTS} attempts")

    def _account(self, usage: dict[str, int]) -> None:
        with self._lock:
            self.usage["calls"] += 1
            for k, v in usage.items():
                self.usage[k] += v
            self.spent_usd += cost(self.model, usage)

    def _log(self, tag: str, key: str, message: Message, usage: dict[str, int], seconds: float,
             cached: bool = False) -> None:
        output = [_jsonable(b) for b in message.content if getattr(b, "type", "") in ("text", "tool_use")]
        line = {"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "tag": tag, "model": self.model,
                "request_sha256": key, "cached": cached, "stop_reason": message.stop_reason, "usage": usage,
                "cost_usd": cost(self.model, usage), "seconds": round(seconds, 2), "output": output}
        log = artifact_dir(self.run_dir, tag, self.sealed) / "calls.jsonl"
        with self._lock, log.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(line, ensure_ascii=False) + "\n")

    def _cache_get(self, key: str) -> Message | None:
        path = self.cache_dir / f"{key}.json" if self.cache_dir else None
        if path is None or not path.exists():
            return None
        return Message.model_validate_json(path.read_text(encoding="utf-8"))

    def _cache_put(self, key: str, message: Message) -> None:
        if self.cache_dir is None:
            return
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        tmp = self.cache_dir / f"{key}.tmp"
        tmp.write_text(message.model_dump_json(), encoding="utf-8")
        tmp.replace(self.cache_dir / f"{key}.json")
