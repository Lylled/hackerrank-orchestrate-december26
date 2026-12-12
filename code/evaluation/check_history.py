"""CI step: diff the two newest history files of each split; fail if invalid allocations increased.

Usage: python code/evaluation/check_history.py   (appends the report to $GITHUB_STEP_SUMMARY when set)
"""

from __future__ import annotations

import json
import os
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from evaluation.scorer import HISTORY_DIR, diff  # noqa: E402

GATED = "invalid_allocation"


def check(history_dir: Path = HISTORY_DIR) -> tuple[str, bool]:
    by_split: dict[str, list[Path]] = defaultdict(list)
    for path in sorted(history_dir.glob("*.json")):
        by_split[json.loads(path.read_text(encoding="utf-8"))["split"]].append(path)
    parts, ok = ["# Eval history"], True
    for split, files in sorted(by_split.items()):
        if len(files) < 2:
            parts.append(f"## {split}\nOnly one run ({files[-1].name}); nothing to compare.")
            continue
        prev, cur = (json.loads(p.read_text(encoding="utf-8")) for p in files[-2:])
        parts.append(f"## {split}: {files[-2].name} → {files[-1].name}\n"
                     + diff(prev, cur, per_case=split != "holdout"))
        before = prev.get("violations_by_type", {}).get(GATED, 0)
        after = cur.get("violations_by_type", {}).get(GATED, 0)
        if after > before:
            ok = False
            parts.append(f"**FAIL: {GATED} rose from {before} to {after} on {split}.**")
    return "\n\n".join(parts), ok


def main() -> int:
    report, ok = check()
    print(report)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as fh:
            fh.write(report + "\n")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
