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
from sealing import SEALED, artifact_dir, default_sealed, seal_existing
from store import Request
from tools import _SCHEMAS

# Source files whose behaviour shapes a case result: a change to any of them invalidates the checkpoint.
__all__ = ["config_hash", "result_from_json", "result_to_json", "run", "seal_existing", "summarize"]
_HASHED_SOURCES = ["prompts.py", "decider.py", "guards.py", "tools.py", "calculators.py", "store.py", "schemas.py",
                   "media.py"]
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


def _load_checkpoint(run_dir: Path, model: str, chash: str) -> dict[str, CaseResult]:
    done: dict[str, CaseResult] = {}
    for path in (run_dir / "checkpoint.jsonl", run_dir / SEALED / "checkpoint.jsonl"):
        if path.exists():
            for line in path.read_text(encoding="utf-8").splitlines():
                entry = json.loads(line)
                if entry["model"] == model and entry["config_hash"] == chash:
                    done[entry["case_id"]] = result_from_json(entry["result"])
    return done


def _set_aside_checkpoints(run_dir: Path) -> None:
    """--no-resume: rename existing checkpoints (kept for the record) so the run starts clean."""
    stamp = int(time.time())
    for base in (run_dir, run_dir / SEALED):
        if (base / "checkpoint.jsonl").exists():
            (base / "checkpoint.jsonl").rename(base / f"checkpoint.{stamp}.jsonl")


def _log_error(base: Path, case_id: str, exc: Exception) -> None:
    with (base / "errors.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"case_id": case_id, "error": f"{type(exc).__name__}: {exc}"}) + "\n")


def _save_case(base: Path, model: str, chash: str, result: CaseResult) -> None:
    """Write the case's trace, then append its checkpoint line (one JSON line per finished case)."""
    (base / "traces").mkdir(exist_ok=True)
    (base / "traces" / f"{result.case_id}.jsonl").write_text(
        "".join(json.dumps(e, default=str, ensure_ascii=False) + "\n" for e in result.trace), encoding="utf-8")
    with (base / "checkpoint.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"model": model, "case_id": result.case_id, "config_hash": chash,
                             "ts": time.time(), "result": result_to_json(result)}, ensure_ascii=False) + "\n")


def run(requests: list[Request], model: str, run_dir: Path, max_usd: float, resume: bool = True, workers: int = 5,
        decide_fn: Callable[..., CaseResult] = decide, llm: Any = None, max_turns: int = 20,
        sealed: frozenset[str] | None = None) -> list[CaseResult]:
    """Holdout cases (``sealed``, default: the holdout split) write every artifact under run_dir/sealed/."""
    sealed = default_sealed() if sealed is None else sealed
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "traces").mkdir(exist_ok=True)
    seal_existing(run_dir, sealed)
    chash = config_hash(model)
    if not resume:
        _set_aside_checkpoints(run_dir)
    done = _load_checkpoint(run_dir, model, chash)
    llm = llm if llm is not None else LLM(model, run_dir, max_usd, cache_dir=run_dir.parent / "llm_cache",
                                         sealed=sealed)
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
            with lock:
                _log_error(artifact_dir(run_dir, request.case_id, sealed), request.case_id, exc)
            return
        with lock:
            _save_case(artifact_dir(run_dir, request.case_id, sealed), model, chash, result)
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
