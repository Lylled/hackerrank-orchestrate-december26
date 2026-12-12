#!/usr/bin/env python3
"""PreToolUse guard: keeps holdout data out of a coding agent's view (Bash, Read, Grep, Glob).

Blocks (exit 2, reason on stderr) a tool call whose input
  - points into a sealed holdout folder (runs/<run>/sealed/),
  - touches the model-response cache (runs/llm_cache, which holds holdout responses too),
  - references the worked answers file (dataset/sample_output.csv) directly, or
  - names a holdout case ID as a whole word.
The holdout IDs are computed from code/evaluation/splits.py, so this file never lists them. If that computation
fails, the static checks above still apply. Undecodable input is scanned as raw text.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(os.environ.get("CLAUDE_PROJECT_DIR") or Path(__file__).resolve().parents[2])
STATIC = [
    (re.compile(r"/sealed\b|\bsealed/"), "a sealed holdout folder"),
    (re.compile(r"llm_cache"), "the model-response cache"),
    (re.compile(r"sample_output"), "the worked answers file"),
]
ADVICE = ("The holdout is read in aggregate only: `python3 code/main.py score --run <dir> --split holdout`. "
          "For case-by-case analysis use code/evaluation/devonly.py (dev cases only).")


def holdout_ids() -> frozenset[str]:
    sys.path.insert(0, str(ROOT / "code"))
    from evaluation.splits import holdout_ids as compute
    return compute()


def text_of(raw: str) -> str:
    try:
        data = json.loads(raw)
    except ValueError:
        return raw
    return json.dumps(data.get("tool_input", data) if isinstance(data, dict) else data)


def reason(text: str) -> str | None:
    for pattern, what in STATIC:
        if pattern.search(text):
            return what
    try:
        ids = holdout_ids()
    except Exception as exc:  # fail safe: static checks already ran; say why the ID check was skipped
        print(f"holdout guard: ID check skipped ({type(exc).__name__})", file=sys.stderr)
        return None
    if ids and re.search(r"\b(?:" + "|".join(map(re.escape, sorted(ids))) + r")\b", text):
        return "a holdout case ID"
    return None


def main() -> int:
    found = reason(text_of(sys.stdin.read()))
    if found is None:
        return 0
    print(f"Blocked by the holdout guard: this tool call touches {found}. {ADVICE}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
