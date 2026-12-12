"""Judge setup C (owner, 2026-12-12): Haiku judges every case; Opus re-judges every case Haiku fails or marks
needs_review, plus a seeded random sample of Haiku's other cases spread over objectives and question templates.

Opus wins where it judged (the stronger judge); Haiku's verdict is kept in the report. The random sample measures how
often Haiku passes a plan Opus would not (the false-pass rate), which re-judging only Haiku's fails cannot show.
"""

from __future__ import annotations

import math
import random
from collections import defaultdict
from typing import Any

from evaluation.judge import Verdict
from store import Request

BAD = ("fail", "needs_review")
DIMENSIONS = ("evidence", "reasoning", "decision")


def select_audit(haiku: dict[str, Verdict], requests: list[Request], sample: int = 30,
                 seed: int = 13) -> tuple[list[str], list[str]]:
    """(every Haiku fail/needs_review, `sample` other cases). The sample takes objectives in turn and, within an
    objective, question templates (first 45 characters) in turn, so rare objectives and templates are represented."""
    escalated = sorted((c for c, v in haiku.items() if v.overall in BAD), key=lambda c: (len(c), c))
    rng = random.Random(seed)
    by_objective: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
    for r in sorted(requests, key=lambda r: (len(r.case_id), r.case_id)):
        if r.case_id in haiku and haiku[r.case_id].overall not in BAD:
            by_objective[r.objective][r.question[:45]].append(r.case_id)
    queues: dict[str, list[str]] = {}
    for objective in sorted(by_objective):
        templates = [by_objective[objective][t] for t in sorted(by_objective[objective])]
        rng.shuffle(templates)
        for cases in templates:
            rng.shuffle(cases)
        queues[objective] = [c for layer in _round_robin(templates) for c in layer]
    picked: list[str] = []
    for layer in _round_robin([queues[o] for o in sorted(queues)]):
        picked += layer[:sample - len(picked)]
    return escalated, picked


def _round_robin(lists: list[list[str]]) -> list[list[str]]:
    """Layers of one item from each list in turn: [[a1, b1], [a2, b2], [a3]]."""
    depth = max((len(x) for x in lists), default=0)
    return [[x[i] for x in lists if i < len(x)] for i in range(depth)]


def merge(haiku: dict[str, Verdict], opus: dict[str, Verdict]) -> tuple[dict[str, Verdict], dict[str, str]]:
    """Final verdict per case (Opus where it judged) and which judge it came from."""
    final = {c: opus.get(c, v) for c, v in haiku.items()}
    source = {c: f"opus (haiku: {haiku[c].overall})" if c in opus else "haiku" for c in haiku}
    return final, source


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """95% Wilson interval for k of n; honest for small n and k = 0."""
    if n == 0:
        return 0.0, 1.0
    p = k / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return max(0.0, round(centre - half, 4)), min(1.0, round(centre + half, 4))


def _grade(v: Verdict, dim: str) -> str:
    d = getattr(v, dim)
    return str(d.verdict) if d else "needs_review"


def agreement(haiku: dict[str, Verdict], opus: dict[str, Verdict], escalated: list[str],
              sample: list[str]) -> dict[str, Any]:
    audited = [c for c in escalated + sample if c in opus]
    stats: dict[str, Any] = {
        "overall_agree": (sum(haiku[c].overall == opus[c].overall for c in audited), len(audited)),
        "escalated_confirmed": (sum(opus[c].overall in BAD for c in escalated if c in opus),
                                sum(c in opus for c in escalated)),
    }
    for dim in DIMENSIONS:
        stats[f"{dim}_agree"] = (sum(_grade(haiku[c], dim) == _grade(opus[c], dim) for c in audited), len(audited))
    judged = [c for c in sample if c in opus]
    false_pass = sum(opus[c].overall in BAD for c in judged)
    stats["false_pass"] = (false_pass, len(judged))
    stats["false_pass_ci"] = wilson(false_pass, len(judged))
    return stats


def audit_section(stats: dict[str, Any]) -> list[str]:
    def frac(key: str) -> str:
        k, n = stats[key]
        return f"{k}/{n}"
    low, high = stats["false_pass_ci"]
    return ["## Opus audit", "",
            "Haiku judged every case. Opus re-judged every case Haiku failed or marked needs_review, and a seeded "
            "random sample of Haiku's other cases spread over objectives and question templates. Where Opus "
            "judged, its verdict is final; each case below names its judge.", "",
            "| measure | value |", "|---|---|",
            f"| overall verdict agreement (audited cases) | {frac('overall_agree')} |",
            *[f"| {d} agreement | {frac(f'{d}_agree')} |" for d in DIMENSIONS],
            f"| Haiku fail/needs_review that Opus also failed | {frac('escalated_confirmed')} |",
            f"| Haiku false passes in the random sample (Opus fail/needs_review) | {frac('false_pass')} "
            f"(95% interval {low:.0%}-{high:.0%}) |", ""]
