#!/usr/bin/env python3
"""Log guard: every turn that starts from a user prompt must append to log.txt (AGENTS.md transcript rule).

UserPromptSubmit records log.txt's size in .claude/log_guard_state.json (gitignored).
Stop blocks ending the turn (JSON decision "block") if log.txt is missing or has not grown since that prompt.
A second stop in the same turn (stop_hook_active) is let through so a failure cannot loop forever.
Turns that did not start from a user prompt (no recorded state) are not checked.
It checks that an entry was written, not what it says.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(os.environ.get("CLAUDE_PROJECT_DIR") or Path(__file__).resolve().parents[2])
LOG = ROOT / "log.txt"
STATE = ROOT / ".claude" / "log_guard_state.json"


def _size() -> int | None:
    return LOG.stat().st_size if LOG.exists() else None


def on_prompt() -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps({"size_at_prompt": _size() or 0}), encoding="utf-8")


def on_stop(payload: dict[str, object]) -> str | None:
    """The block reason, or None to allow the stop."""
    if payload.get("stop_hook_active") or not STATE.exists():
        return None
    size = _size()
    if size is None:
        return ("log.txt is missing at the repository root. Restore it (earlier entries) or create it with a SESSION "
                "START entry, then append the entry for this turn (format in AGENTS.md) before replying.")
    recorded = json.loads(STATE.read_text(encoding="utf-8")).get("size_at_prompt", 0)
    if size <= recorded:
        return ("log.txt has no entry for this turn. Append one (## [timestamp] title, User Prompt, Agent Response "
                "Summary, Actions, Context; format in AGENTS.md) before ending the turn.")
    return None


def main() -> int:
    try:
        payload = json.loads(sys.stdin.read() or "{}")
    except json.JSONDecodeError:
        payload = {}
    event = payload.get("hook_event_name")
    if event == "UserPromptSubmit":
        on_prompt()
    elif event == "Stop" and (reason := on_stop(payload)):
        print(json.dumps({"decision": "block", "reason": reason}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
