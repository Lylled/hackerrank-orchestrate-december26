"""Run the evaluator over a decider run: checks + judge per case, resumable, holdout verdicts sealed; evaluation.md.

    python code/main.py evaluate --run runs/final --requests dataset/marketing_requests.csv --model evaluator \
        --max-usd 25 --out code/evaluation/evaluation.md
"""

from __future__ import annotations

import hashlib
import json
import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import prompts
from config import ROOT_DIR
from evaluation.audit import audit_section
from evaluation.checks import run_checks
from evaluation.judge import Verdict, judge
from evaluation.scorer import load_results
from llm import LLM, BudgetExceeded, QuotaExhausted
from sealing import SEALED, artifact_dir
from store import Request

_HASHED = ["evaluation/checks.py", "evaluation/judge.py", "guards.py", "calculators.py", "tools.py", "store.py"]
GRADES = ("pass", "partial", "fail", "needs_review")


def judge_config_hash(model: str) -> str:
    h = hashlib.sha256(model.encode())
    for text in (prompts.JUDGE_SYSTEM, prompts.JUDGE_USER, prompts.JUDGE_RETRY):
        h.update(text.encode())
    for name in _HASHED:
        h.update((ROOT_DIR / "code" / name).read_bytes())
    return h.hexdigest()[:16]


def load_trace(run_dir: Path, case_id: str, sealed: frozenset[str]) -> list[dict[str, Any]]:
    path = artifact_dir(run_dir, case_id, sealed) / "traces" / f"{case_id}.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def load_verdicts(eval_dir: Path, model: str | None = None, chash: str | None = None) -> dict[str, Verdict]:
    verdicts: dict[str, Verdict] = {}
    for path in (eval_dir / "verdicts.jsonl", eval_dir / SEALED / "verdicts.jsonl"):
        if not path.exists():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            entry = json.loads(line)
            if (model is None or entry["model"] == model) and (chash is None or entry["config_hash"] == chash):
                verdicts[entry["case_id"]] = Verdict.model_validate(entry["verdict"])
    return verdicts


def requested_verdicts(eval_dir: Path, model: str, requests: list[Request]) -> dict[str, Verdict]:
    """A judge's verdicts from its current configuration, for the requested cases only (input to the audit)."""
    wanted = {r.case_id for r in requests}
    return {c: v for c, v in load_verdicts(eval_dir, model, judge_config_hash(model)).items() if c in wanted}


def evaluate_run(run_dir: Path, requests: list[Request], llm: LLM, eval_dir: Path, sealed: frozenset[str],
                 workers: int = 4, resume: bool = True) -> dict[str, Verdict]:
    """One verdict per request that has a decider result; stops cleanly at the spend cap or a quota error."""
    results = load_results(run_dir)
    chash = judge_config_hash(llm.model)
    done = load_verdicts(eval_dir, llm.model, chash) if resume else {}
    lock, stopped = threading.Lock(), list[BaseException]()

    def one(request: Request) -> None:
        if stopped:
            return
        plan, trace = results[request.case_id].plan, load_trace(run_dir, request.case_id, sealed)
        try:
            verdict = judge(request, plan, trace, run_checks(request, plan, trace), llm)
        except (BudgetExceeded, QuotaExhausted) as exc:
            stopped.append(exc)
            return
        line = json.dumps({"model": llm.model, "config_hash": chash, "case_id": request.case_id,
                           "verdict": verdict.model_dump(mode="json")}, ensure_ascii=False)
        with lock:
            with (artifact_dir(eval_dir, request.case_id, sealed) / "verdicts.jsonl").open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")
            done[request.case_id] = verdict

    eval_dir.mkdir(parents=True, exist_ok=True)
    todo = [r for r in requests if r.case_id in results and r.case_id not in done]
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        list(pool.map(one, todo))
    if stopped:
        print(f"Stopped: {type(stopped[0]).__name__}: {stopped[0]}. Rerun the same command to continue.")
    return {r.case_id: done[r.case_id] for r in requests if r.case_id in done}


def _grade(v: Verdict, attr: str) -> str:
    if attr == "overall":
        return v.overall
    dim = getattr(v, attr)
    return str(dim.verdict) if dim else "needs_review"


def _counts(verdicts: list[Verdict], attr: str) -> Counter[str]:
    return Counter(_grade(v, attr) for v in verdicts)


def _summary_table(verdicts: list[Verdict]) -> list[str]:
    lines = ["| verdict | overall | evidence | reasoning | decision |", "|---|---|---|---|---|"]
    counts = {a: _counts(verdicts, a) for a in ("overall", "evidence", "reasoning", "decision")}
    for g in GRADES:
        lines.append(f"| {g} | " + " | ".join(str(counts[a][g]) for a in counts) + " |")
    failed = Counter(c["check"] for v in verdicts for c in v.checks if not c["passed"])
    lines += ["", f"Code checks failed: {dict(sorted(failed.items())) or 'none'}; code overrides of the judge: "
              f"{sum(len(v.overrides) for v in verdicts)}; judge retries: {sum(v.retries for v in verdicts)}; "
              f"judge cost ${sum(v.cost_usd for v in verdicts):.4f}."]
    return lines


def _case_section(v: Verdict, judge_label: str | None = None) -> list[str]:
    lines = [f"### {v.case_id}", "", f"**Verdict: {v.overall}.** {v.summary}", ""]
    if judge_label:
        lines.append(f"- Judge: {judge_label}")
    for name in ("evidence", "reasoning", "decision"):
        dim = getattr(v, name)
        reasons = "; ".join(dim.reasons) if dim else "no verdict"
        lines.append(f"- **{name.capitalize()}: {dim.verdict if dim else 'needs_review'}.** {reasons}")
    failed = [f"{c['check']} ({c['detail']})" for c in v.checks if not c["passed"]]
    lines.append(f"- Code checks: {len(v.checks) - len(failed)}/{len(v.checks)} passed"
                 + (f"; failed: {'; '.join(failed)}" if failed else ""))
    if v.tool_calls:
        lines.append("- Judge's own tool calls: " + ", ".join(f"{t['tool']}({json.dumps(t['input'])})"
                                                             for t in v.tool_calls))
    return lines + [""]


def write_report(verdicts: dict[str, Verdict], path: Path, sealed: frozenset[str], title: str,
                 source: dict[str, str] | None = None, audit: dict[str, Any] | None = None) -> None:
    """One verdict per open case; sealed (holdout) cases appear only as a count. With an audit, each case names its
    judge and the Opus audit section is added."""
    open_v = [v for k, v in verdicts.items() if k not in sealed]
    hidden = Counter(_grade(v, "overall") for k, v in verdicts.items() if k in sealed)
    lines = [f"# Evaluation: {title}", "", "Each case is checked in code (citations, cutoff, metrics, test cost, "
             "comparisons, budget, allocations, secondary limit) and judged by a separate model on evidence, "
             "reasoning and decision. A failed code check forces its dimension to fail.", "",
             f"Cases: {len(open_v)}", "", *_summary_table(open_v), ""]
    if hidden:
        lines += [f"Sealed holdout cases: {sum(hidden.values())} ("
                  + ", ".join(f"{g} {hidden[g]}" for g in GRADES if hidden[g]) + ")", ""]
    if audit is not None:
        lines += audit_section(audit)
    lines += ["## Verdicts per case", ""]
    for v in sorted(open_v, key=lambda v: (len(v.case_id), v.case_id)):
        lines += _case_section(v, (source or {}).get(v.case_id))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
