"""SPIKE (throwaway): case-bound, cutoff-aware data tools shared by all models.

Every tool is bound to one case, so the model cannot read another case's scopes.
Reports published after `as_of` are hidden; a report whose count is null and
whose settles_on is after the cutoff is reported as pending.
"""
from __future__ import annotations

import base64
import csv
import json
import sqlite3
import subprocess
import tempfile
from pathlib import Path
from typing import Any

DATA = Path(__file__).resolve().parents[2] / "dataset"


def _db(name: str) -> sqlite3.Connection:
    con = sqlite3.connect(DATA / f"{name}.sqlite")
    con.row_factory = sqlite3.Row
    return con


def _rows(name: str, sql: str, args: tuple = ()) -> list[dict[str, Any]]:
    with _db(name) as con:
        return [dict(r) for r in con.execute(sql, args)]


def load_requests(path: str) -> dict[str, dict[str, str]]:
    with open(DATA / path, encoding="utf-8") as fh:
        return {r["case_id"]: r for r in csv.DictReader(fh)}


def _brief(campaign_id: str) -> str:
    for p in sorted((DATA / "campaign_briefs").glob("*.md")):
        text = p.read_text(encoding="utf-8")
        if f"`{campaign_id}`" in text:
            return text
    return ""


class CaseTools:
    def __init__(self, request: dict[str, str]):
        self.req = request
        self.case_id = request["case_id"]
        self.as_of = request["as_of"]
        self.retrieved: set[str] = set()  # source ids returned to the model

    # ---- helpers -------------------------------------------------------
    def _note(self, *ids: Any) -> None:
        self.retrieved.update(str(i) for i in ids if i)

    def scopes(self) -> list[dict[str, Any]]:
        return _rows("case_scopes", "select * from case_scopes where case_id=?", (self.case_id,))

    def campaign_ads(self) -> list[dict[str, Any]]:
        return _rows("ads", "select * from ads where campaign_id=?", (self.req["campaign_id"],))

    def _deliveries(self) -> list[dict[str, Any]]:
        scope_ids = [s["scope_id"] for s in self.scopes()]
        ad_ids = [a["ad_id"] for a in self.campaign_ads() if a["ad_source"] == "peer"]
        q = (
            "select * from delivery_report where (scope_id in ({}) or ad_id in ({})) and delivery_date <= ?"
        ).format(",".join("?" * len(scope_ids)) or "''", ",".join("?" * len(ad_ids)) or "''")
        return _rows("delivery_report", q, (*scope_ids, *ad_ids, self.as_of))

    def _latest(self, rows: list[dict[str, Any]], key: str) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        for r in sorted(rows, key=lambda r: r["reported_on"]):
            if r["reported_on"] <= self.as_of:
                out[r[key]] = r
        return out

    # ---- tools -----------------------------------------------------------
    def get_case_brief(self) -> dict[str, Any]:
        self._note(self.case_id, self.req["campaign_id"])
        return {"request": self.req, "campaign_brief": _brief(self.req["campaign_id"])}

    def list_scopes(self) -> list[dict[str, Any]]:
        rows = self.scopes()
        self._note(*(r["scope_id"] for r in rows))
        return rows

    def list_ads(self) -> list[dict[str, Any]]:
        rows = self.campaign_ads()
        self._note(*(r["ad_id"] for r in rows))
        return rows

    def get_delivery_performance(self) -> list[dict[str, Any]]:
        scope_map = {s["scope_id"]: s for s in _rows("case_scopes", "select * from case_scopes")}
        op, limit = self.req["secondary_operator"], float(self.req["secondary_limit_pct"])
        result = []
        for d in self._deliveries():
            did = d["delivery_id"]
            outs = _rows("outcome_reports", "select * from outcome_reports where delivery_id=?", (did,))
            secs = _rows("secondary_reports", "select * from secondary_reports where delivery_id=?", (did,))
            latest_out = self._latest(outs, "event")
            latest_sec = self._latest(secs, "metric")
            events = {}
            for ev, r in latest_out.items():
                status = "confirmed" if r["count"] is not None else (
                    "pending" if (r["settles_on"] or "") > self.as_of else "unavailable")
                events[ev] = {"report_id": r["report_id"], "stage": r["stage"], "count": r["count"],
                              "status": status, "reported_on": r["reported_on"], "settles_on": r["settles_on"],
                              "measurement_definition": r["measurement_definition"]}
                self._note(r["report_id"])
            primary = events.get(self.req["success_event"])
            cpa = None
            if primary and primary["count"]:
                cpa = round(d["spend_usd"] / primary["count"], 2)
            secondary = {}
            for m, r in latest_sec.items():
                rate = None
                if r["numerator"] is not None and r["denominator"]:
                    rate = round(100 * r["numerator"] / r["denominator"], 2)
                status = "confirmed" if rate is not None else (
                    "pending" if (r["settles_on"] or "") > self.as_of else "unavailable")
                meets = None if rate is None else (rate <= limit if op == "<=" else rate >= limit)
                secondary[m] = {"report_id": r["report_id"], "numerator": r["numerator"],
                                "denominator": r["denominator"], "rate_pct": rate, "window_days": r["window_days"],
                                "status": status, "reported_on": r["reported_on"], "settles_on": r["settles_on"],
                                "meets_limit": meets if m == self.req["secondary_metric"] else None}
                self._note(r["report_id"])
            self._note(did, d["scope_id"], d["ad_id"])
            result.append({"delivery": d, "scope": scope_map.get(d["scope_id"]), "outcome_events": events,
                           "cost_per_success_event_usd": cpa, "secondary_metrics": secondary})
        return result

    def get_ad_limits(self) -> list[dict[str, Any]]:
        ids = [s["scope_id"] for s in self.scopes()]
        q = "select * from ad_limits where scope_id in ({}) and reported_on <= ?".format(",".join("?" * len(ids)))
        rows = _rows("ad_limits", q, (*ids, self.as_of))
        for r in rows:
            r["in_effect_at_cutoff"] = r["effective_on"] <= self.as_of
        self._note(*(r["limit_id"] for r in rows))
        return rows

    def get_ab_tests(self) -> list[dict[str, Any]]:
        dids = [d["delivery_id"] for d in self._deliveries()]
        if not dids:
            return []
        q = "select * from ab_tests where delivery_id in ({})".format(",".join("?" * len(dids)))
        comp_ids = {r["comparison_id"] for r in _rows("ab_tests", q, tuple(dids))}
        rows = []
        for cid in sorted(comp_ids):
            for r in _rows("ab_tests", "select * from ab_tests where comparison_id=?", (cid,)):
                if r["reported_on"] <= self.as_of:
                    rows.append(r)
                    self._note(r["comparison_id"], r["arm_id"], r["delivery_id"])
        return rows

    def get_video_segments(self, delivery_id: str) -> list[dict[str, Any]]:
        rows = _rows("video_segment_metrics",
                     "select * from video_segment_metrics where delivery_id=? and reported_on <= ? "
                     "order by segment_start_ms", (delivery_id, self.as_of))
        self._note(*(r["segment_report_id"] for r in rows))
        return rows

    def view_creative(self, ad_id: str) -> list[dict[str, Any]]:
        """Returns Anthropic content blocks: text metadata plus image(s) or video frames."""
        ads = _rows("ads", "select * from ads where ad_id=?", (ad_id,))
        if not ads:
            return [{"type": "text", "text": json.dumps({"error": f"unknown ad_id {ad_id}"})}]
        ad = ads[0]
        self._note(ad_id)
        blocks: list[dict[str, Any]] = [{"type": "text", "text": json.dumps(ad, ensure_ascii=False)}]
        path = ad["media_path"]
        if not path:
            return blocks
        full = DATA / path
        if full.suffix.lower() == ".mp4":
            blocks += _video_frames(full)
        elif full.exists():
            blocks.append(_image_block(full.read_bytes()))
        return blocks

    def check_plan(self, allocations: list[dict[str, Any]]) -> dict[str, Any]:
        return validate_allocations(self.req, allocations)


def _image_block(data: bytes, media_type: str = "image/jpeg") -> dict[str, Any]:
    return {"type": "image", "source": {"type": "base64", "media_type": media_type,
                                        "data": base64.b64encode(data).decode()}}


def _video_frames(path: Path, max_frames: int = 10) -> list[dict[str, Any]]:
    dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of",
                                "csv=p=0", str(path)], capture_output=True, text=True).stdout.strip() or 0)
    step = max(1.0, dur / max_frames)
    blocks: list[dict[str, Any]] = [{"type": "text", "text": f"Video duration {dur:.1f}s; frames every {step:.1f}s."}]
    with tempfile.TemporaryDirectory() as tmp:
        t = 0.0
        while t < dur and len(blocks) < 2 * max_frames + 1:
            out = Path(tmp) / f"f{t:.1f}.jpg"
            subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t}", "-i", str(path), "-frames:v", "1",
                            "-vf", "scale=384:-1", str(out)], check=False)
            if out.exists():
                blocks.append({"type": "text", "text": f"Frame at {int(t)//60:02d}:{int(t)%60:02d}"})
                blocks.append(_image_block(out.read_bytes()))
            t += step
    return blocks


def scope_caps(req: dict[str, str]) -> dict[tuple[str, str], float]:
    """Cap per (ad, scope) from the scope cap and any ad limit in effect at the cutoff."""
    as_of = req["as_of"]
    scopes = _rows("case_scopes", "select * from case_scopes where case_id=?", (req["case_id"],))
    ads = [a["ad_id"] for a in _rows("ads", "select ad_id from ads where campaign_id=? and ad_source='campaign'",
                                      (req["campaign_id"],))]
    limits = _rows("ad_limits", "select * from ad_limits")
    caps = {}
    for s in scopes:
        if not s["eligible"]:
            continue
        for a in ads:
            cap = s["max_spend_usd"] if s["max_spend_usd"] is not None else float("inf")
            for lim in limits:
                if lim["scope_id"] == s["scope_id"] and lim["ad_id"] == a and lim["reported_on"] <= as_of \
                        and lim["effective_on"] <= as_of and lim["max_spend_usd"] is not None:
                    cap = min(cap, lim["max_spend_usd"])
            caps[(a, s["scope_id"])] = cap
    return caps


def validate_allocations(req: dict[str, str], allocations: list[dict[str, Any]]) -> dict[str, Any]:
    caps = scope_caps(req)
    errors = []
    per_scope: dict[str, float] = {}
    total = 0.0
    for a in allocations:
        ad, scope = a.get("ad_variant_id"), (a.get("scope") or {}).get("scope_id")
        amt = float(a.get("allocation_usd") or 0)
        total += amt
        if (ad, scope) not in caps:
            errors.append(f"{ad} in {scope}: not an eligible campaign ad/scope pair for this case")
            continue
        if amt > caps[(ad, scope)] + 1e-6:
            errors.append(f"{ad} in {scope}: ${amt} exceeds cap ${caps[(ad, scope)]}")
        per_scope[scope] = per_scope.get(scope, 0) + amt
    scopes = {s["scope_id"]: s for s in _rows("case_scopes", "select * from case_scopes where case_id=?",
                                               (req["case_id"],))}
    for sid, amt in per_scope.items():
        cap = scopes[sid]["max_spend_usd"]
        if cap is not None and amt > cap + 1e-6:
            errors.append(f"scope {sid}: total ${amt} exceeds scope cap ${cap}")
    budget = float(req["budget_usd"])
    if total > budget + 1e-6:
        errors.append(f"allocations ${total} exceed budget ${budget}")
    return {"ok": not errors, "errors": errors, "total_allocated_usd": total,
            "unallocated_budget_usd": round(budget - total, 2)}


def all_source_ids() -> set[str]:
    ids: set[str] = set()
    for db, col in [("ab_tests", "comparison_id"), ("ab_tests", "arm_id"), ("ab_tests", "delivery_id"),
                    ("ad_limits", "limit_id"), ("ads", "ad_id"), ("case_scopes", "scope_id"),
                    ("delivery_report", "delivery_id"), ("outcome_reports", "report_id"),
                    ("secondary_reports", "report_id"), ("video_segment_metrics", "segment_report_id")]:
        ids.update(r[col] for r in _rows(db, f"select distinct {col} from {db}"))
    return ids
