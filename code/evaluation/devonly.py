"""Developer analysis helpers that can only see dev cases. Use these (not raw files) to inspect runs case by case.

    python3 -c "from evaluation.devonly import dev_results; ..."   (from code/)

Every function refuses holdout cases: the holdout is read in aggregate only, through `main.py score`.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from config import DATA_DIR
from evaluation.scorer import load_results
from evaluation.splits import holdout_ids
from store import load_requests


def dev_ids() -> list[str]:
    """Labelled sample cases outside the holdout."""
    sealed = holdout_ids()
    return sorted(r.case_id for r in load_requests(DATA_DIR / "sample_marketing_requests.csv")
                  if r.case_id not in sealed)


def dev_results(run_dir: Path) -> dict[str, Any]:
    """CaseResults of a run with every holdout case removed (scored, unlabelled cases stay)."""
    sealed = holdout_ids()
    return {k: v for k, v in load_results(run_dir).items() if k not in sealed}


def dev_trace(run_dir: Path, case_id: str) -> list[dict[str, Any]]:
    """Trace events of one non-holdout case. Raises PermissionError for a holdout case."""
    if case_id in holdout_ids():
        raise PermissionError("holdout case: read it in aggregate only (main.py score --split holdout)")
    path = run_dir / "traces" / f"{case_id}.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
