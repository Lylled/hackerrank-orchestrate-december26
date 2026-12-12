"""Write and validate output.csv exactly as the output contract requires."""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from schemas import Plan

HEADER = ["case_id", "allocations_json", "unallocated_budget_usd", "decision_metrics_json",
          "creative_recommendations_json", "comparisons_json", "evidence_refs_json", "rationale"]
JSON_COLUMNS = [c for c in HEADER if c.endswith("_json")]


def _compact(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _number(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else f"{value:.2f}"


def plan_to_row(case_id: str, plan: Plan) -> list[str]:
    data = plan.model_dump(mode="json", exclude_unset=True)
    cells = {c: _compact(data[c]) for c in JSON_COLUMNS}
    cells.update(case_id=case_id, unallocated_budget_usd=_number(plan.unallocated_budget_usd),
                 rationale=plan.rationale)
    return [cells[c] for c in HEADER]


def plan_from_row(row: dict[str, str]) -> Plan:
    data: dict[str, Any] = {c: json.loads(row[c]) for c in JSON_COLUMNS}
    data["unallocated_budget_usd"] = json.loads(row["unallocated_budget_usd"])
    data["rationale"] = row["rationale"]
    return Plan.model_validate(data)


def write_output(rows: list[tuple[str, Plan]], path: Path, expected_case_ids: list[str]) -> None:
    got = [case_id for case_id, _ in rows]
    missing = sorted(set(expected_case_ids) - set(got))
    extra = sorted(set(got) - set(expected_case_ids))
    if missing or extra or len(got) != len(set(got)):
        raise ValueError(f"case ids do not match the requests: missing={missing} extra={extra} "
                         f"duplicates={len(got) - len(set(got))}")
    order = {case_id: i for i, case_id in enumerate(expected_case_ids)}
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(HEADER)
    for case_id, plan in sorted(rows, key=lambda r: order[r[0]]):
        writer.writerow(plan_to_row(case_id, plan))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(buffer.getvalue(), encoding="utf-8", newline="")


def validate_output(path: Path, expected_case_ids: list[str]) -> list[str]:
    raw = path.read_bytes()
    problems = ["file contains CR characters (must be LF only)"] if b"\r" in raw else []
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8"), newline=""))
    if reader.fieldnames != HEADER:
        return [*problems, f"header mismatch: {reader.fieldnames}"]
    seen: list[str] = []
    for row in reader:
        seen.append(row["case_id"])
        try:
            plan_from_row(row)
        except (ValidationError, json.JSONDecodeError, KeyError) as exc:
            problems.append(f"{row['case_id']}: {str(exc).splitlines()[0]}")
    problems += [f"missing case {c}" for c in sorted(set(expected_case_ids) - set(seen))]
    problems += [f"unexpected case {c}" for c in sorted(set(seen) - set(expected_case_ids))]
    problems += [f"duplicate case {c}" for c in sorted({c for c in seen if seen.count(c) > 1})]
    return problems
