"""Log guard hook: a turn that started from a user prompt cannot end until log.txt has grown."""

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from config import ROOT_DIR

HOOK = ROOT_DIR / ".claude" / "hooks" / "log_guard.py"
# Development-only Claude Code hook: not shipped in code.zip, so these tests skip there.
pytestmark = pytest.mark.skipif(not HOOK.exists(), reason="development hook not present")


def _hook(project: Path, event: str, **extra: Any) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(project)}
    payload = json.dumps({"hook_event_name": event, "session_id": "s", **extra})
    return subprocess.run([sys.executable, str(HOOK)], input=payload, capture_output=True, text=True, timeout=30,
                          env=env)


def _blocked(result: subprocess.CompletedProcess[str]) -> bool:
    return result.returncode == 0 and result.stdout.strip() != "" and json.loads(result.stdout)["decision"] == "block"


def test_stop_is_blocked_when_the_log_did_not_grow(tmp_path: Path) -> None:
    (tmp_path / "log.txt").write_text("## entry\n", encoding="utf-8")
    assert _hook(tmp_path, "UserPromptSubmit", prompt="hi").returncode == 0
    result = _hook(tmp_path, "Stop", stop_hook_active=False)
    assert _blocked(result) and "log.txt" in json.loads(result.stdout)["reason"]


def test_stop_is_allowed_after_an_entry_is_appended(tmp_path: Path) -> None:
    log = tmp_path / "log.txt"
    log.write_text("## entry\n", encoding="utf-8")
    _hook(tmp_path, "UserPromptSubmit", prompt="hi")
    with log.open("a", encoding="utf-8") as fh:
        fh.write("## next entry\n")
    result = _hook(tmp_path, "Stop", stop_hook_active=False)
    assert result.returncode == 0 and not _blocked(result)


def test_missing_log_blocks_stop(tmp_path: Path) -> None:
    _hook(tmp_path, "UserPromptSubmit", prompt="hi")
    result = _hook(tmp_path, "Stop", stop_hook_active=False)
    assert _blocked(result) and "missing" in json.loads(result.stdout)["reason"]


def test_second_stop_after_a_block_is_allowed_to_avoid_a_loop(tmp_path: Path) -> None:
    (tmp_path / "log.txt").write_text("## entry\n", encoding="utf-8")
    _hook(tmp_path, "UserPromptSubmit", prompt="hi")
    result = _hook(tmp_path, "Stop", stop_hook_active=True)
    assert result.returncode == 0 and not _blocked(result)


def test_turn_without_a_user_prompt_is_not_blocked(tmp_path: Path) -> None:
    (tmp_path / "log.txt").write_text("## entry\n", encoding="utf-8")
    result = _hook(tmp_path, "Stop", stop_hook_active=False)
    assert result.returncode == 0 and not _blocked(result)


def test_settings_register_both_events() -> None:
    settings = json.loads((ROOT_DIR / ".claude" / "settings.json").read_text(encoding="utf-8"))["hooks"]
    for event in ("UserPromptSubmit", "Stop"):
        commands = [h["command"] for group in settings[event] for h in group["hooks"]]
        assert any("log_guard.py" in c for c in commands)
