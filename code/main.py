"""Command line: python code/main.py run --requests dataset/marketing_requests.csv --model decider --out output.csv"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

from config import DATA_DIR, MODELS, ROOT_DIR, RUNS_DIR
from llm import LLM
from runner import run, summarize
from sealing import default_sealed, seal_csv
from store import load_requests
from writer import validate_output, write_output


def cmd_run(args: argparse.Namespace) -> int:
    requests = load_requests(Path(args.requests))
    if args.cases:
        wanted = set(args.cases.split(","))
        requests = [r for r in requests if r.case_id in wanted]
    model = MODELS.get(args.model, args.model)
    run_dir = Path(args.run_dir) if args.run_dir else RUNS_DIR / args.model
    llm = LLM(model, run_dir, args.max_usd, cache_dir=None if args.no_cache else RUNS_DIR / "llm_cache")
    start = time.time()
    results = run(requests, model, run_dir, args.max_usd, resume=not args.no_resume, workers=args.workers, llm=llm)
    summary = {"model": model, "requests": args.requests, **summarize(results, llm.spent_usd, time.time() - start)}
    (run_dir / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2))
    if len(results) < len(requests):
        print(f"Output not written: {len(requests) - len(results)} cases unfinished. Rerun the same command.")
        return 1
    ids = [r.case_id for r in requests]
    write_output([(r.case_id, r.plan) for r in results], Path(args.out), ids)
    problems = validate_output(Path(args.out), ids)
    print(f"Wrote {args.out}: {len(results)} rows; format problems: {problems or 'none'}")
    if moved := seal_csv(Path(args.out), default_sealed()):
        print(f"Moved {moved} holdout rows to the sealed folder beside {args.out}")
    return 0 if not problems else 1


def cmd_score(args: argparse.Namespace) -> int:
    from evaluation.scorer import diff, latest_history, summarize
    from evaluation.splits import dev_holdout, shadow

    samples = load_requests(DATA_DIR / "sample_marketing_requests.csv")
    dev, holdout = dev_holdout(samples)
    split_ids = {"dev": dev, "holdout": holdout, "all": dev + holdout,
                 "shadow": shadow(load_requests(DATA_DIR / "marketing_requests.csv"))}
    prev = latest_history(args.split)
    summary = summarize(Path(args.run), args.split, split_ids[args.split], labelled=args.split != "shadow")
    print(f"{args.split}: {summary['n_cases']} cases ({summary['missing']} missing), headline {summary['headline']}, "
          f"flagged {summary['flagged']}, retries {summary['retries']}, violations {summary['violations_by_type']}, "
          f"cost ${summary['cost_usd']}")
    if prev is not None:
        print(diff(prev, summary, per_case=args.split != "holdout"))
    return 0


def cmd_evaluate(args: argparse.Namespace) -> int:
    from evaluation.main import evaluate_run, write_report

    requests = load_requests(Path(args.requests))
    if args.cases:
        requests = [r for r in requests if r.case_id in set(args.cases.split(","))]
    run_dir, model = Path(args.run), MODELS.get(args.model, args.model)
    eval_dir = run_dir / f"eval_{args.model}"
    sealed = default_sealed()
    llm = LLM(model, eval_dir, args.max_usd, cache_dir=None if args.no_cache else RUNS_DIR / "llm_cache",
              sealed=sealed)
    verdicts = evaluate_run(run_dir, requests, llm, eval_dir, sealed, workers=args.workers,
                            resume=not args.no_resume)
    out = Path(args.out) if args.out else eval_dir / "evaluation.md"
    write_report(verdicts, out, sealed, title=f"{run_dir.name}, judge {model}")
    print(f"{len(verdicts)}/{len(requests)} verdicts, spent ${llm.spent_usd:.4f} this session; wrote {out}")
    return 0 if len(verdicts) == len(requests) else 1


def cmd_audit(args: argparse.Namespace) -> int:
    """Judge setup C: Opus re-judges Haiku's fail/needs_review cases plus a stratified random sample; final report."""
    from evaluation.audit import agreement, merge, select_audit
    from evaluation.main import evaluate_run, requested_verdicts, write_report

    requests = load_requests(Path(args.requests))
    if args.cases:
        requests = [r for r in requests if r.case_id in set(args.cases.split(","))]
    run_dir, model = Path(args.run), MODELS.get(args.model, args.model)
    sealed = default_sealed()
    haiku = requested_verdicts(run_dir / f"eval_{args.first}", MODELS.get(args.first, args.first), requests)
    missing = [r.case_id for r in requests if r.case_id not in haiku]
    if missing:
        print(f"{len(missing)} cases have no {args.first} verdict yet (first: {missing[0]}); run evaluate first.")
        return 1
    escalated, sample = select_audit(haiku, requests, sample=args.sample)
    picked = set(escalated) | set(sample)
    eval_dir = run_dir / f"eval_{args.model}_audit"
    llm = LLM(model, eval_dir, args.max_usd, cache_dir=None if args.no_cache else RUNS_DIR / "llm_cache",
              sealed=sealed)
    opus = evaluate_run(run_dir, [r for r in requests if r.case_id in picked], llm, eval_dir, sealed,
                        workers=args.workers)
    final, source = merge(haiku, opus)
    stats = agreement(haiku, opus, escalated, sample)
    out = Path(args.out) if args.out else eval_dir / "evaluation.md"
    write_report(final, out, sealed, title=f"{run_dir.name}, judges {args.first} + {model} audit", source=source,
                 audit=stats)
    print(f"audited {len(opus)}/{len(picked)} ({len(escalated)} escalated, {len(sample)} random); "
          f"spent ${llm.spent_usd:.4f}; wrote {out}")
    return 0 if len(opus) == len(picked) else 1


def cmd_usage(args: argparse.Namespace) -> int:
    from evaluation.usage import usage_report

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(usage_report(Path(args.run), cap_usd=args.cap_usd), encoding="utf-8")
    print(f"wrote {out}")
    return 0


def cmd_package(args: argparse.Namespace) -> int:
    """Stage code/ plus the run's traces, scan for secrets (X4) and write code.zip only when the scan is clean."""
    from package import stage

    root = ROOT_DIR
    findings = stage(root / "code", Path(args.run), root / "submission-stage", root / "code.zip")
    for finding in findings:
        print(f"secret scan: {finding}")
    print("code.zip not written" if findings else f"wrote {root / 'code.zip'}")
    return 1 if findings else 0


def cmd_injection(args: argparse.Namespace) -> int:
    """Planted-injection check on dev cases only (holdout answers are never read per case); always calls live."""
    from evaluation.injection import headlines, injection_report, run_injection
    from evaluation.scorer import expected_plans, load_results
    from evaluation.splits import dev_holdout

    samples = load_requests(DATA_DIR / "sample_marketing_requests.csv")
    dev, _ = dev_holdout(samples)
    wanted = args.cases.split(",") if args.cases else dev
    if not set(wanted) <= set(dev):
        print(f"injection check runs on dev cases only; not dev: {sorted(set(wanted) - set(dev))}")
        return 2
    requests = [r for r in samples if r.case_id in wanted]
    run_dir = Path(args.run_dir)
    llm = LLM(MODELS.get(args.model, args.model), run_dir, args.max_usd, cache_dir=None)
    results = run_injection(requests, llm, run_dir, workers=args.workers)
    expected = {c: p for c, p in expected_plans().items() if c in set(dev)}
    scores = headlines({c: r.plan for c, r in results.items()}, expected)
    baseline = None
    if args.baseline:
        clean = load_results(Path(args.baseline))
        baseline = headlines({c: r.plan for c, r in clean.items() if c in results}, expected)
    report = injection_report(results, baseline, scores)
    (run_dir / "injection.md").write_text(report, encoding="utf-8")
    print(report)
    print(f"spent ${llm.spent_usd:.4f}; report in {run_dir / 'injection.md'}")
    return 0


def cmd_calibrate(args: argparse.Namespace) -> int:
    from collections import Counter

    from evaluation.calibration import run_calibration
    from evaluation.devonly import dev_ids
    from evaluation.scorer import expected_plans

    ids = dev_ids()[: args.limit] if args.limit else dev_ids()  # never holdout worked answers
    requests = [r for r in load_requests(DATA_DIR / "sample_marketing_requests.csv") if r.case_id in ids]
    model = MODELS.get(args.model, args.model)
    out_dir = RUNS_DIR / "calibration"
    llm = LLM(model, out_dir, args.max_usd, cache_dir=RUNS_DIR / "llm_cache")
    rows = run_calibration(requests, expected_plans(), llm, workers=args.workers)
    (out_dir / f"{args.model}.json").write_text(json.dumps(rows, indent=1) + "\n", encoding="utf-8")
    worked = [r for r in rows if r["variant"] == "worked"]
    print(f"worked plans ({len(worked)}): judge only {dict(Counter(r['judge_only'] for r in worked))}")
    for name in sorted({r["variant"] for r in rows} - {"worked"}):
        sel = [r for r in rows if r["variant"] == name]
        print(f"{name} ({len(sel)}): judge alone flags the right dimension in "
              f"{sum(r['judge_only_dimension'] in ('fail', 'partial') for r in sel)}, fails it in "
              f"{sum(r['judge_only_dimension'] == 'fail' for r in sel)}; with code checks fail in "
              f"{sum(r['with_checks'] == 'fail' for r in sel)}")
    print(f"spent ${llm.spent_usd:.4f}")
    return 0


def _add_decider_commands(sub: Any) -> None:
    """run: the decider over a requests CSV; score: against the worked answers."""
    p = sub.add_parser("run", help="run the decider over a requests CSV and write the output CSV")
    p.add_argument("--requests", required=True)
    p.add_argument("--model", default="decider", help=f"one of {sorted(MODELS)} or a model id")
    p.add_argument("--out", required=True)
    p.add_argument("--max-usd", type=float, required=True, help="hard spending cap for this run")
    p.add_argument("--run-dir", default=None, help="checkpoint/trace directory (default runs/<model>)")
    p.add_argument("--cases", default=None, help="comma-separated case_ids to run")
    p.add_argument("--workers", type=int, default=5)
    p.add_argument("--no-resume", action="store_true")
    p.add_argument("--no-cache", action="store_true", help="do not replay cached model responses")
    p.set_defaults(func=cmd_run)
    q = sub.add_parser("score", help="score a run against worked answers and append to the history")
    q.add_argument("--run", required=True, help="run directory with checkpoint.jsonl")
    q.add_argument("--split", choices=["dev", "holdout", "all", "shadow"], default="dev")
    q.set_defaults(func=cmd_score)


def _add_evaluator_commands(sub: Any) -> None:
    """evaluate, audit and usage: the evaluator and its reports."""
    e = sub.add_parser("evaluate", help="run the evaluator (code checks + judge) over a decider run")
    e.add_argument("--run", required=True, help="decider run directory")
    e.add_argument("--requests", required=True)
    e.add_argument("--model", default="evaluator", help=f"one of {sorted(MODELS)} or a model id")
    e.add_argument("--max-usd", type=float, required=True)
    e.add_argument("--out", default=None, help="evaluation.md path (default <run>/eval_<model>/evaluation.md)")
    e.add_argument("--cases", default=None)
    e.add_argument("--workers", type=int, default=4)
    e.add_argument("--no-resume", action="store_true")
    e.add_argument("--no-cache", action="store_true")
    e.set_defaults(func=cmd_evaluate)
    a = sub.add_parser("audit", help="Opus re-judges the first judge's fails plus a random sample; final report")
    a.add_argument("--run", required=True, help="decider run directory with eval_<first>/ verdicts")
    a.add_argument("--requests", required=True)
    a.add_argument("--first", default="dev", help="model alias of the first judge (its eval_<alias> folder)")
    a.add_argument("--model", default="evaluator", help="audit judge")
    a.add_argument("--sample", type=int, default=30)
    a.add_argument("--cases", default=None, help="comma-separated case_ids (default: every request)")
    a.add_argument("--max-usd", type=float, required=True)
    a.add_argument("--out", default=None)
    a.add_argument("--workers", type=int, default=4)
    a.add_argument("--no-cache", action="store_true")
    a.set_defaults(func=cmd_audit)
    u = sub.add_parser("usage", help="write usage_report.md from a run's call logs (decider, judge, audit)")
    u.add_argument("--run", required=True)
    u.add_argument("--out", default="code/evaluation/usage_report.md")
    u.add_argument("--cap-usd", type=float, default=100.0, help="project cost cap shown in the report")
    u.set_defaults(func=cmd_usage)


def _add_check_commands(sub: Any) -> None:
    """injection and calibrate: checks of the decider and of the judge; package: code.zip with a secret scan."""
    i = sub.add_parser("injection", help="planted prompt-injection check on dev cases (X2)")
    i.add_argument("--model", default="decider")
    i.add_argument("--run-dir", required=True)
    i.add_argument("--max-usd", type=float, required=True)
    i.add_argument("--cases", default=None, help="comma-separated dev case_ids (default: all dev cases)")
    i.add_argument("--baseline", default=None, help="clean run directory to compare headline scores with")
    i.add_argument("--workers", type=int, default=5)
    i.set_defaults(func=cmd_injection)
    c = sub.add_parser("calibrate", help="judge dev worked plans and deliberately broken copies")
    c.add_argument("--model", default="dev")
    c.add_argument("--max-usd", type=float, required=True)
    c.add_argument("--limit", type=int, default=0, help="first N dev cases only")
    c.add_argument("--workers", type=int, default=4)
    c.set_defaults(func=cmd_calibrate)
    k = sub.add_parser("package", help="stage code.zip (code/ + the run's traces), secret scan, zip if clean")
    k.add_argument("--run", required=True, help="the final run directory whose traces go into code.zip")
    k.set_defaults(func=cmd_package)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="main.py")
    sub = parser.add_subparsers(dest="command", required=True)
    _add_decider_commands(sub)
    _add_evaluator_commands(sub)
    _add_check_commands(sub)
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
