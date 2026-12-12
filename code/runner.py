"""Resumable, parallel case runner with a JSONL checkpoint, per-case traces and a clean stop on budget/quota."""

from __future__ import annotations

import hashlib
import json
import threading
import time
from collections import Counter
from collections.abc import Callable
from concurrent.futures import FIRST_EXCEPTION, Future, ThreadPoolExecutor, wait
from dataclasses import asdict
from pathlib import Path
from typing import Any

import prompts
from config import ROOT_DIR
from decider import CaseResult, decide
from guards import Violation
from llm import LLM, BudgetExceeded, QuotaExhausted
from schemas import Plan
from store import Request
from tools import _SCHEMAS

# Source files whose behaviour shapes a case result: a change to any of them invalidates the checkpoint.
_HASHED_SOURCES = ["decider.py", "guards.py", "tools.py", "calculators.py", "store.py", "schemas.py", "media.py"]
STOP = (BudgetExceeded, QuotaExhausted)


def config_hash(model: str) -> str:
    h = hashlib.sha256(model.encode())
    for text in (prompts.DECIDER_SYSTEM, prompts.DECIDER_USER, prompts.DECIDER_RETRY,
                 json.dumps(_SCHEMAS, sort_keys=True)):
        h.update(text.encode())
    for name in _HASHED_SOURCES:
        h.update((ROOT_DIR / "code" / name).read_bytes())
    return h.hexdigest()[:16]


def result_to_json(result: CaseResult) -> dict[str, Any]:
    data = asdict(result)
    data["plan"] = result.plan.model_dump(mode="json", exclude_unset=True)
    data["trace"] = []  # traces live in traces/<case_id>.jsonl
    return data


def result_from_json(data: dict[str, Any]) -> CaseResult:
    fields = {**data, "plan": Plan.model_validate(data["plan"]),
              "violations": [Violation(**v) for v in data["violations"]]}
    return CaseResult(**fields)


def _load_checkpoint(path: Path, model: str, chash: str) -> dict[str, CaseResult]:
    done: dict[str, CaseResult] = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            entry = json.loads(line)
            if entry["model"] == model and entry["config_hash"] == chash:
                done[entry["case_id"]] = result_from_json(entry["result"])
    return done


def run(requests: list[Request], model: str, run_dir: Path, max_usd: float, resume: bool = True, workers: int = 5,
        decide_fn: Callable[..., CaseResult] = decide, llm: Any = None, max_turns: int = 20) -> list[CaseResult]:
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "traces").mkdir(exist_ok=True)
    checkpoint, chash = run_dir / "checkpoint.jsonl", config_hash(model)
    if not resume and checkpoint.exists():
        checkpoint.rename(run_dir / f"checkpoint.{int(time.time())}.jsonl")
    done = _load_checkpoint(checkpoint, model, chash)
    llm = llm if llm is not None else LLM(model, run_dir, max_usd, cache_dir=run_dir.parent / "llm_cache")
    lock = threading.Lock()
    stopped: list[BaseException] = []

    def one(request: Request) -> None:
        if stopped:
            return
        try:
            result = decide_fn(request, llm, max_turns=max_turns)
        except STOP as exc:
            stopped.append(exc)
            return
        except Exception as exc:  # one broken case must not kill the run; it stays undone and is retried next run
            with lock, (run_dir / "errors.jsonl").open("a", encoding="utf-8") as fh:
                fh.write(json.dumps({"case_id": request.case_id, "error": f"{type(exc).__name__}: {exc}"}) + "\n")
            return
        with lock:
            (run_dir / "traces" / f"{request.case_id}.jsonl").write_text(
                "".join(json.dumps(e, default=str, ensure_ascii=False) + "\n" for e in result.trace), encoding="utf-8")
            with checkpoint.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps({"model": model, "case_id": request.case_id, "config_hash": chash,
                                     "result": result_to_json(result)}, ensure_ascii=False) + "\n")
            done[request.case_id] = result

    todo = [r for r in requests if r.case_id not in done]
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        futures: list[Future[None]] = [pool.submit(one, r) for r in todo]
        wait(futures, return_when=FIRST_EXCEPTION)
    results = [done[r.case_id] for r in requests if r.case_id in done]
    remaining = len(requests) - len(results)
    if stopped:
        print(f"Stopped: {type(stopped[0]).__name__}: {stopped[0]}")
    print(f"{len(results)} done, {remaining} remaining")
    return results


def summarize(results: list[CaseResult], spent_usd: float, seconds: float) -> dict[str, Any]:
    violations = Counter(v.type for r in results for v in r.violations)
    return {"cases": len(results), "flagged": sum(r.flagged for r in results),
            "retries": sum(r.retries for r in results), "cases_with_retry": sum(r.retries > 0 for r in results),
            "violations_by_type": dict(sorted(violations.items())), "turns": sum(r.turns for r in results),
            "usage": dict(sum((Counter(r.usage) for r in results), Counter())),
            "spent_usd_this_session": round(spent_usd, 4), "seconds": round(seconds, 1)}
