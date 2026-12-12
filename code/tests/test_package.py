"""X4 secret scan and code.zip staging. Secret-looking strings are built at run time so this file stays clean."""

import zipfile
from pathlib import Path

import pytest

from package import scan, stage

KEY = "sk-" + "ant-" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4"
MAIL = "someone" + "@" + "example.org"
PEM = "-----BEGIN " + "RSA PRIVATE KEY-----"


@pytest.mark.parametrize(("text", "kind"), [(f"key = '{KEY}'", "anthropic_key"), (f"contact {MAIL}", "email"),
                                            (PEM, "private_key")])
def test_scan_finds_secret_like_text_without_echoing_it(tmp_path: Path, text: str, kind: str) -> None:
    (tmp_path / "a.py").write_text(f"x = 1\n{text}\n", encoding="utf-8")
    findings = scan(tmp_path)
    assert findings == [f"a.py:2: {kind}"]
    assert all(KEY not in f and MAIL not in f for f in findings)


def test_scan_flags_env_files_and_the_live_key_value(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / ".env").write_text("X=1\n", encoding="utf-8")
    live = "live" + "Secret" + "Value" * 6
    monkeypatch.setenv("BUYORWAIT_ANTHROPIC_API_KEY", live)
    (tmp_path / "log.md").write_text(f"token {live}\n", encoding="utf-8")
    assert scan(tmp_path) == [".env: env_file", "log.md:1: api_key_value"]


def test_scan_of_clean_tree_is_empty(tmp_path: Path) -> None:
    (tmp_path / "ok.py").write_text("API_KEY_ENV = 'BUYORWAIT_ANTHROPIC_API_KEY'\n", encoding="utf-8")
    (tmp_path / "pic.jpg").write_bytes(b"\xff\xd8\xff" + KEY.encode())  # binary files are not text-scanned
    assert scan(tmp_path) == []


def _fake_checkout(root: Path) -> Path:
    code = root / "code"
    (code / "evaluation").mkdir(parents=True)
    (code / "__pycache__").mkdir()
    (code / "main.py").write_text("print(1)\n", encoding="utf-8")
    (code / "__pycache__" / "main.cpython-313.pyc").write_bytes(b"x")
    (code / "evaluation" / "evaluation.md").write_text("# Evaluation\n", encoding="utf-8")
    run = root / "runs" / "final"
    (run / "traces").mkdir(parents=True)
    (run / "traces" / "case_1.jsonl").write_text("{}\n", encoding="utf-8")
    return run


def test_stage_copies_code_and_scored_traces_and_zips_only_when_clean(tmp_path: Path) -> None:
    run = _fake_checkout(tmp_path)
    zip_path = tmp_path / "code.zip"
    findings = stage(tmp_path / "code", run, tmp_path / "submission-stage", zip_path)
    assert findings == []
    with zipfile.ZipFile(zip_path) as z:
        names = sorted(z.namelist())
    assert names == ["evaluation/evaluation.md", "evaluation/traces/case_1.jsonl", "main.py"]


def test_stage_refuses_to_zip_when_a_secret_is_found(tmp_path: Path) -> None:
    run = _fake_checkout(tmp_path)
    (tmp_path / "code" / "notes.md").write_text(f"{KEY}\n", encoding="utf-8")
    zip_path = tmp_path / "code.zip"
    assert stage(tmp_path / "code", run, tmp_path / "submission-stage", zip_path) == ["notes.md:1: anthropic_key"]
    assert not zip_path.exists()
