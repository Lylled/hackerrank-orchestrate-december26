"""Leak prevention: holdout artifacts are sealed, history is aggregate-only, dev helpers and the hook refuse holdout.

Holdout case IDs are always derived from evaluation.splits, never written out here: the PreToolUse hook blocks any
tool input that names one, so a hardcoded ID would also make this file awkward to work with.
"""

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from test_llm import _llm, _message
from test_runner import FakeDecide

from config import DATA_DIR, ROOT_DIR
from evaluation.splits import dev_holdout, holdout_ids
from runner import run, seal_existing
from store import load_requests

SAMPLES = load_requests(DATA_DIR / "sample_marketing_requests.csv")
HOOK = ROOT_DIR / ".claude" / "hooks" / "holdout_guard.py"


def _one_holdout() -> str:
    return sorted(holdout_ids())[0]


def _mixed_requests() -> list[Any]:
    dev, holdout = dev_holdout(SAMPLES)
    wanted = {dev[0], dev[1], holdout[0]}
    return [r for r in SAMPLES if r.case_id in wanted]


def test_holdout_ids_match_split() -> None:
    assert holdout_ids() == frozenset(dev_holdout(SAMPLES)[1])


def test_runner_seals_holdout_artifacts(tmp_path: Path) -> None:
    hid = _one_holdout()
    requests = _mixed_requests()
    run(requests, "m", tmp_path, max_usd=1.0, workers=1, decide_fn=FakeDecide(), llm=object())
    open_ckpt = (tmp_path / "checkpoint.jsonl").read_text()
    sealed_ckpt = (tmp_path / "sealed" / "checkpoint.jsonl").read_text()
    assert hid not in open_ckpt and hid in sealed_ckpt
    assert not (tmp_path / "traces" / f"{hid}.jsonl").exists()
    assert (tmp_path / "sealed" / "traces" / f"{hid}.jsonl").exists()
    assert len(list((tmp_path / "traces").glob("*.jsonl"))) == 2
    again = FakeDecide()
    resumed = run(requests, "m", tmp_path, max_usd=1.0, workers=1, decide_fn=again, llm=object())
    assert again.calls == [] and len(resumed) == 3


def test_runner_seals_errors(tmp_path: Path) -> None:
    hid = _one_holdout()
    run(_mixed_requests(), "m", tmp_path, max_usd=1.0, workers=1, decide_fn=FakeDecide(fail_on=1, error=ValueError),
        llm=object())
    assert hid not in (tmp_path / "errors.jsonl").read_text()
    assert hid in (tmp_path / "sealed" / "errors.jsonl").read_text()


def test_llm_seals_holdout_calls(tmp_path: Path) -> None:
    hid = _one_holdout()
    llm = _llm(tmp_path, [_message("a"), _message("b")])
    llm.create("sys", [{"role": "user", "content": "x"}], None, tag=hid)
    llm.create("sys", [{"role": "user", "content": "y"}], None, tag="case_dev_like")
    assert hid not in (tmp_path / "calls.jsonl").read_text()
    assert hid in (tmp_path / "sealed" / "calls.jsonl").read_text()


def test_seal_existing_moves_old_artifacts(tmp_path: Path) -> None:
    hid = _one_holdout()
    (tmp_path / "traces").mkdir()
    (tmp_path / "traces" / f"{hid}.jsonl").write_text("{}\n")
    (tmp_path / "traces" / "case_x.jsonl").write_text("{}\n")
    (tmp_path / "checkpoint.jsonl").write_text(json.dumps({"case_id": hid}) + "\n" +
                                               json.dumps({"case_id": "case_x"}) + "\n")
    (tmp_path / "calls.jsonl").write_text(json.dumps({"tag": hid}) + "\n" + json.dumps({"tag": "case_x"}) + "\n")
    (tmp_path / "output.csv").write_text(f"case_id,a\ncase_x,1\n{hid},2\n")
    moved = seal_existing(tmp_path)
    assert moved > 0
    for name in ("checkpoint.jsonl", "calls.jsonl", "output.csv"):
        assert hid not in (tmp_path / name).read_text() and "case_x" in (tmp_path / name).read_text()
        assert hid in (tmp_path / "sealed" / name).read_text()
    assert (tmp_path / "sealed" / "output.csv").read_text().startswith("case_id,a\n")
    assert not (tmp_path / "traces" / f"{hid}.jsonl").exists()
    assert seal_existing(tmp_path) == 0  # idempotent


def test_scorer_reads_sealed_results(tmp_path: Path) -> None:
    from evaluation.scorer import load_results
    hid = _one_holdout()
    run(_mixed_requests(), "m", tmp_path, max_usd=1.0, workers=1, decide_fn=FakeDecide(), llm=object())
    assert hid in load_results(tmp_path) and len(load_results(tmp_path)) == 3


def test_holdout_history_is_aggregate_only(tmp_path: Path) -> None:
    from evaluation.scorer import summarize
    run(_mixed_requests(), "m", tmp_path / "run", max_usd=1.0, workers=1, decide_fn=FakeDecide(), llm=object())
    _, holdout = dev_holdout(SAMPLES)
    summary = summarize(tmp_path / "run", "holdout", holdout, history_dir=tmp_path / "h")
    assert "cases" not in summary and summary["n_cases"] == 1
    written = next((tmp_path / "h").glob("*_holdout.json")).read_text()
    assert not any(c in written for c in holdout)


def test_devonly_refuses_holdout(tmp_path: Path) -> None:
    from evaluation import devonly
    hid = _one_holdout()
    run(_mixed_requests(), "m", tmp_path, max_usd=1.0, workers=1, decide_fn=FakeDecide(), llm=object())
    assert hid not in devonly.dev_ids() and len(devonly.dev_ids()) == len(SAMPLES) - len(holdout_ids())
    results = devonly.dev_results(tmp_path)
    assert hid not in results and len(results) == 2
    with pytest.raises(PermissionError):
        devonly.dev_trace(tmp_path, hid)
    assert devonly.dev_trace(tmp_path, sorted(results)[0])


def _hook(payload: Any) -> subprocess.CompletedProcess[str]:
    if not HOOK.exists():
        pytest.skip("development hook not present (not shipped in code.zip)")
    text = payload if isinstance(payload, str) else json.dumps(payload)
    return subprocess.run([sys.executable, str(HOOK)], input=text, capture_output=True, text=True, timeout=30)


@pytest.mark.parametrize("tool_input", [
    {"tool_name": "Read", "tool_input": {"file_path": "/x/runs/dev/sealed/checkpoint.jsonl"}},
    {"tool_name": "Grep", "tool_input": {"pattern": "rationale", "path": "runs/dev/sealed"}},
    {"tool_name": "Bash", "tool_input": {"command": "cat dataset/sample_output.csv | head"}},
    {"tool_name": "Bash", "tool_input": {"command": "ls runs/llm_cache | head"}},
])
def test_hook_blocks_sealed_paths(tool_input: dict[str, Any]) -> None:
    result = _hook(tool_input)
    assert result.returncode == 2 and "holdout" in result.stderr.lower()


def test_hook_blocks_holdout_case_id() -> None:
    command = f"grep -c x runs/dev/traces/{_one_holdout()}.jsonl"
    result = _hook({"tool_name": "Bash", "tool_input": {"command": command}})
    assert result.returncode == 2


@pytest.mark.parametrize("command", ["ls runs/dev/traces", "python3 -m pytest -q", "git status"])
def test_hook_allows_normal_work(command: str) -> None:
    assert _hook({"tool_name": "Bash", "tool_input": {"command": command}}).returncode == 0


def test_hook_matches_whole_ids_only() -> None:
    longer = _one_holdout() + "9"
    assert longer not in holdout_ids()
    assert _hook({"tool_name": "Bash", "tool_input": {"command": f"echo {longer}"}}).returncode == 0


def test_hook_fails_closed_on_bad_json() -> None:
    assert _hook("not json runs/sealed/x").returncode == 2
    assert _hook("not json at all").returncode == 0


# Older commits hold per-case holdout scores in code/evaluation/history. The history stays (owner's choice), so git
# commands that would print file contents from it are blocked; commands that print no file contents stay allowed.
@pytest.mark.parametrize("command", [
    "git show HEAD~3",
    "git show c57a63b:code/evaluation/history/x_holdout.json",
    "git log -p",
    "git log --patch -- code",
    "git log -p -- code/evaluation/history",
    "git diff HEAD~5",
    "git diff HEAD~5 -- .",
    "git diff HEAD~5 -- code/evaluation/",
    "git blame code/evaluation/history/x_holdout.json",
    "cd .. && git show HEAD",
    "git stash show -p",
    "git format-patch -3",
])
def test_hook_blocks_git_history_contents(command: str) -> None:
    result = _hook({"tool_name": "Bash", "tool_input": {"command": command}})
    assert result.returncode == 2 and "history" in result.stderr.lower()


@pytest.mark.parametrize("command", [
    "git log --oneline -5",
    "git log --stat -3",
    "git status --short",
    "git diff --stat",
    "git diff --name-only HEAD~2",
    "git diff -- code/runner.py code/prompts.py",
    "git log -p -- code/guards.py",
    "git show --stat HEAD",
    "git add code/evaluation/history/ && git commit -q -m msg && git push -q",
    "ls code/evaluation/history",
])
def test_hook_allows_git_without_history_contents(command: str) -> None:
    assert _hook({"tool_name": "Bash", "tool_input": {"command": command}}).returncode == 0


# Indirect reads of the worked answers file: a wildcard that can match it, or a recursive grep over a folder that
# holds it. The guard is a tripwire, not a sandbox: code that builds the name at run time can still get past it.
@pytest.mark.parametrize("payload", [
    {"tool_name": "Bash",
     "tool_input": {"command": "python -c \"import glob; print(glob.glob('dataset/*sample*.csv'))\""}},
    {"tool_name": "Bash", "tool_input": {"command": "cat dataset/*.csv | head"}},
    {"tool_name": "Bash", "tool_input": {"command": "head -3 dataset/sample_out*"}},
    {"tool_name": "Bash", "tool_input": {"command": "grep -rn case_ dataset/"}},
    {"tool_name": "Bash", "tool_input": {"command": "grep -R rationale ."}},
    {"tool_name": "Bash", "tool_input": {"command": "grep -r rationale"}},
    {"tool_name": "Bash", "tool_input": {"command": "cd code && grep --recursive -n x .."}},
    {"tool_name": "Glob", "tool_input": {"pattern": "dataset/*.csv"}},
    # egm-lite finding 6: other recursive grep forms
    {"tool_name": "Bash", "tool_input": {"command": "egrep -r x dataset"}},
    {"tool_name": "Bash", "tool_input": {"command": "fgrep -rn x ."}},
    {"tool_name": "Bash", "tool_input": {"command": "grep -r x *"}},
    {"tool_name": "Bash", "tool_input": {"command": "cd code/tests && grep -r x ../.."}},
    {"tool_name": "Bash", "tool_input": {"command": "git grep -n rationale"}},
    {"tool_name": "Bash", "tool_input": {"command": "git grep x -- dataset"}},
])
def test_hook_blocks_indirect_answer_reads(payload: dict[str, Any]) -> None:
    result = _hook(payload)
    assert result.returncode == 2 and "worked answers" in result.stderr


@pytest.mark.parametrize("command", [
    "ls code/tests/*.py",
    "ls code/evaluation/experiments/2026-12-12_session2/*",
    "python main.py score --run x | grep -v '^\\s*$'",
    "grep -E 'a?b' notes.txt",
    "grep -rn def code/",
    "egrep -r x code/tests",
    "git grep -n def -- code",
    "grep -n x dataset/sample_marketing_requests.csv",
    "ls dataset",
    "python -c \"print(2*3)\"",
    "git commit -q -m \"**Why:** fix\"",
])
def test_hook_allows_targeted_reads(command: str) -> None:
    assert _hook({"tool_name": "Bash", "tool_input": {"command": command}}).returncode == 0
