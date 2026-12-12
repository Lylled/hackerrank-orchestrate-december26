#!/usr/bin/env python3
"""PreToolUse guard: keeps holdout data out of a coding agent's view (Bash, Read, Grep, Glob).

Blocks (exit 2, reason on stderr) a tool call whose input
  - points into a sealed holdout folder (runs/<run>/sealed/),
  - touches the model-response cache (runs/llm_cache, which holds holdout responses too),
  - references the worked answers file (dataset/sample_output.csv) directly, or
  - names a holdout case ID as a whole word, or
  - (Bash) asks git to print file contents that may come from code/evaluation/history, whose older commits keep
    per-case holdout scores (see git_history_reason).
The holdout IDs are computed from code/evaluation/splits.py, so this file never lists them. If that computation
fails, the static checks above still apply. Undecodable input is scanned as raw text.
"""

from __future__ import annotations

import json
import os
import re
import shlex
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


HISTORY = "code/evaluation/history"
SUMMARY_FLAGS = {"--stat", "--name-only", "--name-status", "--shortstat", "--numstat", "--summary"}
PATCH_FLAGS = {"-p", "-u", "--patch", "--full-diff"}
HARMLESS = {"add", "commit", "status", "push", "pull", "fetch", "ls-files", "rm", "mv", "checkout", "switch",
            "branch", "merge", "rev-parse", "remote", "config"}


def _paths_safe(tokens: list[str]) -> bool:
    """True when the command names paths after `--` and none of them reaches into the history folder."""
    if "--" not in tokens:
        return False
    paths = [t.strip().removeprefix("./").rstrip("/") for t in tokens[tokens.index("--") + 1:]]
    return bool(paths) and all(p not in ("", ".") and not HISTORY.startswith(p) and "history" not in p
                               for p in paths)


def git_history_reason(command: str) -> str | None:
    """Older commits keep per-case holdout scores in code/evaluation/history: block git output of file contents
    that could include them. Commands that print no file contents (summaries, messages) stay allowed."""
    for segment in re.split(r"&&|\|\||[;|\n]", command):
        try:
            tokens = shlex.split(segment)
        except ValueError:
            tokens = segment.split()
        if "git" not in tokens:
            continue
        args = tokens[tokens.index("git") + 1:]
        sub = next((a for a in args if not a.startswith("-")), "")
        flags = set(args)
        if sub in HARMLESS:
            continue
        if any("evaluation/history" in a for a in args):
            return "git output from the evaluation history folder"
        if sub == "format-patch" or (sub == "stash" and "show" in args and flags & PATCH_FLAGS):
            return "git patches that may include the evaluation history"
        shows_content = ((sub == "show" and not flags & SUMMARY_FLAGS)
                         or (sub == "log" and flags & PATCH_FLAGS and not flags & SUMMARY_FLAGS)
                         or (sub == "diff" and not flags & SUMMARY_FLAGS))
        if shows_content and not _paths_safe(args):
            return "git output that may include the evaluation history (add `-- <paths>` outside it, or --stat)"
    return None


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


def command_of(raw: str) -> str:
    try:
        data = json.loads(raw)
    except ValueError:
        return ""
    command = data.get("tool_input", {}).get("command", "") if isinstance(data, dict) else ""
    return command if isinstance(command, str) else ""


def main() -> int:
    raw = sys.stdin.read()
    found = reason(text_of(raw)) or git_history_reason(command_of(raw))
    if found is None:
        return 0
    print(f"Blocked by the holdout guard: this tool call touches {found}. {ADVICE}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
