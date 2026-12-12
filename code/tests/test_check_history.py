import json
from pathlib import Path

from evaluation.check_history import check


def _write(d: Path, name: str, invalid: int, alloc: float) -> None:
    d.mkdir(exist_ok=True)
    split = name.rsplit("_", 1)[1].removesuffix(".json")
    (d / name).write_text(json.dumps({"split": split, "headline": alloc, "fields": {"alloc_exact": alloc},
                                      "violations_by_type": {"invalid_allocation": invalid}, "cases": {}}))


def test_regression_in_invalid_allocations_fails(tmp_path: Path) -> None:
    _write(tmp_path, "20261212T100000Z_m_dev.json", 0, 0.8)
    _write(tmp_path, "20261212T110000Z_m_dev.json", 2, 0.9)
    report, ok = check(tmp_path)
    assert not ok and "invalid_allocation" in report


def test_improvement_passes_and_reports(tmp_path: Path) -> None:
    _write(tmp_path, "20261212T100000Z_m_dev.json", 1, 0.8)
    _write(tmp_path, "20261212T110000Z_m_dev.json", 0, 0.9)
    _write(tmp_path, "20261212T120000Z_m_holdout.json", 5, 0.1)  # other split is not compared with dev
    report, ok = check(tmp_path)
    assert ok and "▲" in report


def test_single_file_passes(tmp_path: Path) -> None:
    _write(tmp_path, "20261212T100000Z_m_dev.json", 1, 0.8)
    assert check(tmp_path)[1]
