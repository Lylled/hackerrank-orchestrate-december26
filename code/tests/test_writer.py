import csv
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from config import DATA_DIR
from schemas import Plan
from writer import HEADER, plan_from_row, validate_output, write_output


def _sample_rows() -> list[dict[str, str]]:
    with (DATA_DIR / "sample_output.csv").open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def _plan(case_id: str = "case_01") -> Plan:
    return plan_from_row(next(r for r in _sample_rows() if r["case_id"] == case_id))


def test_sample_output_parses() -> None:
    plans = [plan_from_row(r) for r in _sample_rows()]
    assert len(plans) == 37


def test_roundtrip_header_and_lf(tmp_path: Path) -> None:
    out = tmp_path / "output.csv"
    write_output([("case_01", _plan())], out, ["case_01"])
    raw = out.read_bytes()
    assert raw.decode("utf-8").splitlines()[0] == ",".join(HEADER)
    assert b"\r" not in raw
    assert validate_output(out, ["case_01"]) == []


def test_written_json_compact_and_equal(tmp_path: Path) -> None:
    out = tmp_path / "output.csv"
    write_output([("case_01", _plan())], out, ["case_01"])
    with out.open(encoding="utf-8", newline="") as fh:
        row = next(csv.DictReader(fh))
    original = next(r for r in _sample_rows() if r["case_id"] == "case_01")
    assert ", " not in row["allocations_json"] and "\n" not in row["comparisons_json"]
    assert json.loads(row["decision_metrics_json"]) == json.loads(original["decision_metrics_json"])
    assert row["unallocated_budget_usd"] == "15"


def test_missing_case_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="case_02"):
        write_output([("case_01", _plan())], tmp_path / "o.csv", ["case_01", "case_02"])


def test_validate_reports_missing_and_duplicates(tmp_path: Path) -> None:
    out = tmp_path / "output.csv"
    write_output([("case_01", _plan())], out, ["case_01"])
    assert any("case_02" in p for p in validate_output(out, ["case_01", "case_02"]))


def test_bad_status_rejected() -> None:
    data = _plan().model_dump(mode="json", exclude_unset=True)
    data["decision_metrics_json"][0]["primary"]["status"] = "done"
    with pytest.raises(ValidationError):
        Plan.model_validate(data)


def test_string_amount_rejected() -> None:
    data = _plan().model_dump(mode="json", exclude_unset=True)
    data["allocations_json"][0]["allocation_usd"] = "55"
    with pytest.raises(ValidationError):
        Plan.model_validate(data)


def test_empty_rationale_rejected() -> None:
    data = _plan().model_dump(mode="json", exclude_unset=True)
    data["rationale"] = "  "
    with pytest.raises(ValidationError):
        Plan.model_validate(data)


def test_creates_missing_output_folder(tmp_path: Path) -> None:
    out = tmp_path / "new" / "dir" / "output.csv"
    write_output([("case_01", _plan())], out, ["case_01"])
    assert validate_output(out, ["case_01"]) == []
