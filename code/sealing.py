"""Holdout sealing: every per-case artifact of a holdout case lives under run_dir/sealed/, away from dev artifacts.

The holdout is read in aggregate only. Keeping its traces, checkpoint lines, model-call logs, errors and output rows
in one sealed folder lets the scorer read them for aggregates while developer tooling (and the PreToolUse hook in
.claude/hooks/holdout_guard.py) keeps everything under that folder out of a developer's view.
"""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path

SEALED = "sealed"


def default_sealed() -> frozenset[str]:
    from evaluation.splits import holdout_ids
    return holdout_ids()


def artifact_dir(run_dir: Path, case_id: str, sealed: frozenset[str]) -> Path:
    """run_dir for dev and scored cases, run_dir/sealed for holdout cases (created on demand)."""
    if case_id not in sealed:
        return run_dir
    path = run_dir / SEALED
    path.mkdir(parents=True, exist_ok=True)
    return path


def _split_jsonl(path: Path, key: str, sealed: frozenset[str]) -> int:
    if not path.exists():
        return 0
    keep: list[str] = []
    move: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        (move if json.loads(line).get(key) in sealed else keep).append(line + "\n")
    if move:
        target = path.parent / SEALED / path.name
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("a", encoding="utf-8") as fh:
            fh.writelines(move)
        path.write_text("".join(keep), encoding="utf-8")
    return len(move)


def seal_csv(path: Path, sealed: frozenset[str]) -> int:
    """Move rows whose case_id is sealed into the SEALED folder beside path (same name), keeping the header."""
    if not path.exists():
        return 0
    rows = list(csv.reader(io.StringIO(path.read_text(encoding="utf-8"), newline="")))
    if not rows or "case_id" not in rows[0]:
        return 0
    col = rows[0].index("case_id")
    move = [r for r in rows[1:] if r and r[col] in sealed]
    if not move:
        return 0
    target = path.parent / SEALED / path.name
    target.parent.mkdir(parents=True, exist_ok=True)
    for dest, body in ((target, move), (path, [r for r in rows[1:] if not (r and r[col] in sealed)])):
        buf = io.StringIO()
        csv.writer(buf, lineterminator="\n").writerows([rows[0], *body])
        dest.write_text(buf.getvalue(), encoding="utf-8")
    return len(move)


def seal_existing(run_dir: Path, sealed: frozenset[str] | None = None) -> int:
    """Move holdout artifacts written before sealing existed into run_dir/sealed. Returns items moved; idempotent."""
    sealed = default_sealed() if sealed is None else sealed
    moved = 0
    for name, key in (("checkpoint.jsonl", "case_id"), ("errors.jsonl", "case_id"), ("calls.jsonl", "tag")):
        moved += _split_jsonl(run_dir / name, key, sealed)
    for old in sorted(run_dir.glob("checkpoint.*.jsonl")):
        moved += _split_jsonl(old, "case_id", sealed)
    moved += seal_csv(run_dir / "output.csv", sealed)
    for case_id in sorted(sealed):
        trace = run_dir / "traces" / f"{case_id}.jsonl"
        if trace.exists():
            target = run_dir / SEALED / "traces" / trace.name
            target.parent.mkdir(parents=True, exist_ok=True)
            trace.replace(target)
            moved += 1
    return moved
