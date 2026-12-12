"""Fixed, seeded case splits: dev / holdout over the 37 labelled samples, and an unlabelled shadow set."""

from __future__ import annotations

import random
from collections import defaultdict
from functools import lru_cache

from config import DATA_DIR
from store import Request, load_requests

# Cases used in the model-choice spike; they were inspected, so they always stay in dev.
SPIKE_CASES = ["case_01", "case_02", "case_03", "case_07", "case_12", "case_14", "case_19", "case_24", "case_32",
               "case_636"]
# Cases whose worked answer or agent output a developer examined one by one (diagnosis of the first Haiku run,
# 2026-12-12). Like spike cases they stay in dev so the holdout only contains cases nobody has studied.
INSPECTED_CASES = ["case_04", "case_06", "case_08", "case_09", "case_13", "case_15", "case_16", "case_17", "case_21",
                   "case_23", "case_27", "case_28", "case_29", "case_31", "case_33", "case_34", "case_637"]
HOLDOUT_SIZE = 10


def dev_holdout(samples: list[Request], seed: int = 26) -> tuple[list[str], list[str]]:
    """10 holdout cases stratified by objective (at least one per objective); spike/inspected cases never held out."""
    rng = random.Random(seed)
    pool: dict[str, list[str]] = defaultdict(list)
    for r in sorted(samples, key=lambda r: r.case_id):
        if r.case_id not in SPIKE_CASES and r.case_id not in INSPECTED_CASES:
            pool[r.objective].append(r.case_id)
    total = sum(len(v) for v in pool.values())
    quota = {o: max(1, round(HOLDOUT_SIZE * len(v) / total)) for o, v in pool.items()}
    while sum(quota.values()) > HOLDOUT_SIZE:
        quota[max(quota, key=lambda o: quota[o])] -= 1
    while sum(quota.values()) < HOLDOUT_SIZE:
        quota[max(pool, key=lambda o: len(pool[o]) - quota[o])] += 1
    holdout = sorted(c for o in sorted(pool) for c in rng.sample(pool[o], quota[o]))
    dev = sorted(r.case_id for r in samples if r.case_id not in holdout)
    return dev, holdout


@lru_cache(maxsize=1)
def holdout_ids() -> frozenset[str]:
    """The holdout case IDs. Artifacts of these cases are sealed (run_dir/sealed/) and read in aggregate only."""
    return frozenset(dev_holdout(load_requests(DATA_DIR / "sample_marketing_requests.csv"))[1])


def shadow(scored: list[Request], n: int = 50, seed: int = 26) -> list[str]:
    """n scored cases spread over (objective, question opening) groups, round-robin in a seeded order."""
    rng = random.Random(seed)
    groups: dict[tuple[str, str], list[str]] = defaultdict(list)
    for r in sorted(scored, key=lambda r: r.case_id):
        groups[(r.objective, r.question[:45])].append(r.case_id)
    keys = sorted(groups)
    rng.shuffle(keys)
    for k in keys:
        rng.shuffle(groups[k])
    picked: list[str] = []
    while len(picked) < min(n, len(scored)):
        for k in keys:
            if groups[k] and len(picked) < n:
                picked.append(groups[k].pop())
    return sorted(picked)
