"""SPIKE (throwaway): aggregate model_check results per model."""
from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

OUT = Path(__file__).resolve().parents[2] / "runs" / "model_check"
KEYS = ["valid", "alloc_exact", "alloc_pairs_jaccard", "unallocated_match", "metric_pair_recall",
        "metric_value_acc", "meets_limit_acc", "comparison_match", "evidence_recall"]
HALL = ["h_nonexistent_ids", "h_unretrieved_ids", "h_invalid_allocations"]


def main() -> None:
    by_model: dict[str, list[dict]] = defaultdict(list)
    for p in sorted(OUT.glob("*__*.json")):
        by_model[p.name.split("__")[0]].append(json.loads(p.read_text()))
    head = ["model", "n", *KEYS, *HALL, "retries", "tool_calls", "cost_total", "cost_per_case", "sec_per_case",
            "est_500_cases"]
    print("| " + " | ".join(head) + " |")
    print("|" + "---|" * len(head))
    for model, rs in by_model.items():
        n = len(rs)
        sc = [r["score"] for r in rs]
        row = [model, str(n)]
        row += [f"{sum(s.get(k, 0) for s in sc) / n:.2f}" for k in KEYS]
        row += [str(sum(s.get(k, 0) for s in sc)) for k in HALL]
        cost = sum(r["cost_usd"] for r in rs)
        row += [str(sum(r["retries"] for r in rs)), f"{sum(len(r['trace']) for r in rs) / n:.1f}",
                f"${cost:.2f}", f"${cost / n:.3f}", f"{sum(r['seconds'] for r in rs) / n:.0f}",
                f"${cost / n * 500:.0f}"]
        print("| " + " | ".join(row) + " |")
    print()
    cases = sorted({r["case_id"] for rs in by_model.values() for r in rs})
    print("| case | " + " | ".join(by_model) + " |")
    print("|---|" + "---|" * len(by_model))
    for c in cases:
        cells = []
        for rs in by_model.values():
            r = next((x for x in rs if x["case_id"] == c), None)
            s = r["score"] if r else {}
            cells.append("-" if not r else f"exact={s.get('alloc_exact', 0)} jac={s.get('alloc_pairs_jaccard', 0):.2f} "
                         f"unalloc={s.get('unallocated_match', 0)} ev={s.get('evidence_recall', 0):.2f}")
        print(f"| {c} | " + " | ".join(cells) + " |")


if __name__ == "__main__":
    main()
