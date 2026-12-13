"""code.zip staging with a secret scan (X4): copy the solution and the scored agent traces into a clean folder,
scan every text file, and zip only when nothing secret-looking is found. Findings name the file, line and kind,
never the matched text."""

from __future__ import annotations

import os
import re
import shutil
import zipfile
from pathlib import Path

from config import API_KEY_ENV

PATTERNS = {
    "anthropic_key": re.compile(r"sk-ant-[A-Za-z0-9_-]{20,}"),
    "private_key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "email": re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}"),
}
ENV_FILE = re.compile(r"\.env(\..+)?$")
SKIPPED = {"__pycache__", ".mypy_cache", ".ruff_cache", ".pytest_cache"}


def _text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        return None  # binary (images, video frames): not text-scanned


def _file_findings(rel: str, text: str, live_key: str) -> list[str]:
    found = []
    for number, line in enumerate(text.splitlines(), start=1):
        found += [f"{rel}:{number}: {kind}" for kind, pattern in PATTERNS.items() if pattern.search(line)]
        if live_key and live_key in line:
            found.append(f"{rel}:{number}: api_key_value")
    return found


def scan(folder: Path) -> list[str]:
    """Secret-looking content under folder: API keys (pattern or the live key's value), private keys, email
    addresses and .env files. Empty list = clean."""
    live_key = os.environ.get(API_KEY_ENV, "")
    live_key = live_key if len(live_key) >= 20 else ""
    findings: list[str] = []
    for path in sorted(p for p in folder.rglob("*") if p.is_file()):
        rel = path.relative_to(folder).as_posix()
        if ENV_FILE.search(path.name) and path.name != ".env.example":
            findings.append(f"{rel}: env_file")
            continue
        text = _text(path)
        if text is not None:
            findings += _file_findings(rel, text, live_key)
    return findings


def stage(code_dir: Path, run_dir: Path, stage_dir: Path, zip_path: Path) -> list[str]:
    """Fresh stage_dir = code_dir (no caches) + run_dir/traces as evaluation/traces; zip it to zip_path only if the
    scan is clean. Returns the scan findings."""
    if stage_dir.exists():
        shutil.rmtree(stage_dir)
    shutil.copytree(code_dir, stage_dir, ignore=shutil.ignore_patterns(*SKIPPED, "*.pyc"))
    if (run_dir / "traces").is_dir():
        shutil.copytree(run_dir / "traces", stage_dir / "evaluation" / "traces")
    findings = scan(stage_dir)
    if findings:
        return findings
    zip_path.unlink(missing_ok=True)
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(p for p in stage_dir.rglob("*") if p.is_file()):
            archive.write(path, path.relative_to(stage_dir).as_posix())
    return findings
