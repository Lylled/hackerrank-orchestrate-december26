#!/usr/bin/env python3
"""PreToolUse guard: keeps holdout data out of a coding agent's view (Bash, Read, Grep, Glob).

Blocks (exit 2, reason on stderr) a tool call whose input
  - points into a sealed holdout folder (runs/<run>/sealed/),
  - touches the model-response cache (runs/llm_cache, which holds holdout responses too),
  - references the worked answers file (dataset/sample_output.csv) directly, through a wildcard that can match it
    (dataset/*.csv), or (Bash) through a recursive grep over the repository root or dataset/, or
  - names a holdout case ID as a whole word, or
  - (Bash) asks git to print file contents that may come from code/evaluation/history, whose older commits keep
    per-case holdout scores (see git_history_reason).
The holdout IDs are computed from code/evaluation/splits.py, so this file never lists them. If that computation
fails, the static checks above still apply. Undecodable input is scanned as raw text.
"""

from __future__ import annotations

import fnmatch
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


ANSWERS = ("sample_output.csv", "dataset/sample_output.csv")
WILDCARD = re.compile(r"[\w./*?\[\]-]*[*?][\w./*?\[\]-]*")
ANSWER_DIRS = {"", ".", "..", "dataset", str(ROOT), str(ROOT / "dataset")}


def wildcard_reason(text: str) -> str | None:
    """A wildcard path that could expand to the worked answers file (e.g. dataset/*.csv). Only path-like tokens
    (with a dot or slash) count, so markdown, arithmetic and regex fragments stay allowed."""
    for token in WILDCARD.findall(text):
        if not re.search(r"[\w.]", token.replace("_", "")) or not re.search(r"[./]", token):
            continue  # not path-like: markdown, arithmetic or a regex fragment such as s*
        parts = token.removeprefix("./").split("/")
        # Compare as many trailing path parts as the answers path has, so a folder wildcard such as runs/x/* is
        # checked against "dataset/sample_output.csv" whole and only matches when its folder part can match too.
        tail, answer = ("/".join(parts[-2:]), ANSWERS[1]) if len(parts) > 1 else (parts[0], ANSWERS[0])
        if fnmatch.fnmatchcase(answer, tail):
            return "the worked answers file (through a wildcard; name the files you need instead)"
    return None


GREPS = {"grep", "egrep", "fgrep"}


def _grep_args(tokens: list[str]) -> tuple[list[str], bool] | None:
    """(arguments after the grep word, whether it searches recursively) for grep/egrep/fgrep or `git grep`."""
    for i, token in enumerate(tokens):
        if token == "grep" and (tokens[i - 1:i] == ["git"] or tokens[max(i - 3, 0):i - 1] == ["git", "-C"]):
            return tokens[i + 1:], True  # git grep always searches the whole tree (tracked files, ignores .ignore)
        if token in GREPS:
            args = tokens[i + 1:]
            return args, any(a == "--recursive" or bool(re.fullmatch(r"-[A-Za-z]+", a) and set(a) & {"r", "R"})
                             for a in args)
    return None


def recursive_grep_reason(command: str) -> str | None:
    """A recursive grep (grep/egrep/fgrep -r, or git grep) over the repository root or dataset/ (no path means
    the current folder; `*` and `..` paths count as the root) prints lines of the worked answers file. Grep
    inside code/, docs/ etc. stays allowed."""
    for segment in re.split(r"&&|\|\||[;|\n]", command):
        try:
            tokens = shlex.split(segment)
        except ValueError:
            tokens = segment.split()
        found = _grep_args(tokens)
        if found is None or not found[1]:
            continue
        args = found[0]
        if "--" in args:
            paths = args[args.index("--") + 1:]
        else:
            paths = [a for a in args if not a.startswith("-")][1:]
        for p in [a.removeprefix("./").rstrip("/") for a in paths] or ["."]:
            if p in ANSWER_DIRS or p == "*" or re.fullmatch(r"\.\.(/\.\.)*", p):
                return "the worked answers file (recursive grep over a folder that holds it; name a subfolder)"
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
    text, command = text_of(raw), command_of(raw)
    found = (reason(text) or wildcard_reason(text) or recursive_grep_reason(command)
             or git_history_reason(command))
    if found is None:
        return 0
    print(f"Blocked by the holdout guard: this tool call touches {found}. {ADVICE}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
