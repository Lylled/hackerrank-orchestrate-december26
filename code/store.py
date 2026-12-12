"""Case-bound, cutoff-aware read access to the dataset.

A report is visible only if reported_on <= as_of; the latest visible report per
(delivery, event) or (delivery, metric) wins. Status: a count/numerator present ->
confirmed; null with settles_on after the cutoff -> pending; otherwise unavailable.
"""

from __future__ import annotations

import csv
import sqlite3
from pathlib import Path
from typing import Any

from pydantic import BaseModel, field_validator

from config import DATA_DIR

Row = dict[str, Any]


class Request(BaseModel):
    case_id: str
    campaign_id: str
    question: str
    as_of: str
    decision_deadline: str
    budget_usd: float
    objective: str
    success_event: str
    outcome_value_usd: float | None = None
    incentive_cost_usd: float | None = None
    secondary_metric: str
    secondary_operator: str
    secondary_limit_pct: float

    @field_validator("outcome_value_usd", "incentive_cost_usd", mode="before")
    @classmethod
    def _blank_is_none(cls, value: Any) -> Any:
        return None if value in ("", None) else value

    @field_validator("case_id", "campaign_id", "question", "as_of", "objective", "success_event")
    @classmethod
    def _required(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("required field is empty")
        return value.strip()


def load_requests(path: Path) -> list[Request]:
    with path.open(encoding="utf-8", newline="") as fh:
        requests = [Request.model_validate(row) for row in csv.DictReader(fh)]
    seen: set[str] = set()
    for req in requests:
        if req.case_id in seen:
            raise ValueError(f"duplicate case_id {req.case_id} in {path.name}")
        seen.add(req.case_id)
    return requests


def query(db: str, sql: str, args: tuple[Any, ...] = ()) -> list[Row]:
    con = sqlite3.connect(DATA_DIR / f"{db}.sqlite")
    con.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in con.execute(sql, args)]
    finally:
        con.close()


def _placeholders(items: list[Any]) -> str:
    return ",".join("?" * len(items)) if items else "NULL"


def report_status(value: Any, settles_on: str | None, as_of: str) -> str:
    if value is not None:
        return "confirmed"
    return "pending" if settles_on and settles_on > as_of else "unavailable"


class Store:
    def __init__(self, request: Request):
        self.request = request
        self.as_of = request.as_of

    def brief(self) -> str:
        for path in sorted((DATA_DIR / "campaign_briefs").glob("*.md")):
            text = path.read_text(encoding="utf-8")
            if f"`{self.request.campaign_id}`" in text:
                return text
        return ""

    def scopes(self) -> list[Row]:
        return query("case_scopes", "select * from case_scopes where case_id=? order by scope_id",
                     (self.request.case_id,))

    def ads(self) -> list[Row]:
        return query("ads", "select * from ads where campaign_id=? order by ad_id", (self.request.campaign_id,))

    def deliveries(self) -> list[Row]:
        scope_ids = [s["scope_id"] for s in self.scopes()]
        peer_ads = [a["ad_id"] for a in self.ads() if a["ad_source"] == "peer"]
        sql = (f"select * from delivery_report where (scope_id in ({_placeholders(scope_ids)}) "
               f"or ad_id in ({_placeholders(peer_ads)})) and delivery_date <= ? order by delivery_id")
        rows = query("delivery_report", sql, (*scope_ids, *peer_ads, self.as_of))
        for row in rows:
            row["is_peer"] = row["ad_id"] in peer_ads
        return rows

    def _latest(self, rows: list[Row], key: str) -> dict[str, Row]:
        latest: dict[str, Row] = {}
        for row in sorted(rows, key=lambda r: r["reported_on"]):
            if row["reported_on"] <= self.as_of:
                latest[row[key]] = row
        return latest

    def outcome_reports(self, delivery_id: str) -> dict[str, Row]:
        rows = query("outcome_reports", "select * from outcome_reports where delivery_id=?", (delivery_id,))
        latest = self._latest(rows, "event")
        for row in latest.values():
            row["status"] = report_status(row["count"], row["settles_on"], self.as_of)
        return latest

    def secondary_reports(self, delivery_id: str) -> dict[str, Row]:
        rows = query("secondary_reports", "select * from secondary_reports where delivery_id=?", (delivery_id,))
        latest = self._latest(rows, "metric")
        for row in latest.values():
            row["status"] = report_status(row["numerator"], row["settles_on"], self.as_of)
        return latest

    def ad_limits(self) -> list[Row]:
        scope_ids = [s["scope_id"] for s in self.scopes()]
        sql = (f"select * from ad_limits where scope_id in ({_placeholders(scope_ids)}) and reported_on <= ? "
               "order by limit_id")
        rows = query("ad_limits", sql, (*scope_ids, self.as_of))
        for row in rows:
            row["in_effect"] = row["effective_on"] <= self.as_of
        return rows

    def ab_tests(self) -> list[Row]:
        delivery_ids = [d["delivery_id"] for d in self.deliveries()]
        sql = f"select distinct comparison_id from ab_tests where delivery_id in ({_placeholders(delivery_ids)})"
        comparison_ids = [r["comparison_id"] for r in query("ab_tests", sql, tuple(delivery_ids))]
        sql = (f"select * from ab_tests where comparison_id in ({_placeholders(comparison_ids)}) and reported_on <= ? "
               "order by comparison_id, arm_id, delivery_id")
        return query("ab_tests", sql, (*comparison_ids, self.as_of))

    def video_segments(self, delivery_id: str) -> list[Row]:
        return query("video_segment_metrics", "select * from video_segment_metrics where delivery_id=? "
                     "and reported_on <= ? order by segment_start_ms", (delivery_id, self.as_of))


_ID_COLUMNS = [("ab_tests", "comparison_id"), ("ab_tests", "arm_id"), ("ab_tests", "delivery_id"),
               ("ad_limits", "limit_id"), ("ads", "ad_id"), ("case_scopes", "scope_id"),
               ("delivery_report", "delivery_id"), ("outcome_reports", "report_id"),
               ("secondary_reports", "report_id"), ("video_segment_metrics", "segment_report_id")]


def all_source_ids() -> set[str]:
    ids: set[str] = set()
    for db, column in _ID_COLUMNS:
        ids.update(r[column] for r in query(db, f"select distinct {column} from {db}"))
    return ids
