"""Command line: python code/main.py run --requests dataset/marketing_requests.csv --model decider --out output.csv"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from config import DATA_DIR, MODELS, RUNS_DIR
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="main.py")
    sub = parser.add_subparsers(dest="command", required=True)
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
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
