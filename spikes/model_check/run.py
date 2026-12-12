"""SPIKE (throwaway): run models over sample cases, record cost and scores.

Usage: python run.py MODEL[,MODEL...] CASE[,CASE...] --budget 8
"""
from __future__ import annotations

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from agent import run_case
from data_tools import all_source_ids, load_requests
from score import load_expected, score

OUT = Path(__file__).resolve().parents[2] / "runs" / "model_check"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("models")
    ap.add_argument("cases")
    ap.add_argument("--budget", type=float, default=8.0)
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    reqs = load_requests("sample_marketing_requests.csv")
    expected, known = load_expected(), all_source_ids()
    spent = sum(json.loads(p.read_text())["cost_usd"] for p in OUT.glob("*.json"))
    for model in args.models.split(","):
        todo = [c for c in args.cases.split(",") if not (OUT / f"{model}__{c}.json").exists()]
        with ThreadPoolExecutor(5) as ex:
            for res in ex.map(lambda c: run_case(reqs[c], model), todo):
                res["score"] = score(res, expected[res["case_id"]], known)
                (OUT / f"{model}__{res['case_id']}.json").write_text(json.dumps(res, default=str, indent=1))
                spent += res["cost_usd"]
                print(model, res["case_id"], f"${res['cost_usd']:.3f}", res["seconds"], "s", res["score"],
                      flush=True)
        if spent > args.budget:
            print(f"Budget guard: spent ${spent:.2f} > ${args.budget}; stopping.")
            return
    print(f"Total spent so far: ${spent:.2f}")


if __name__ == "__main__":
    main()
