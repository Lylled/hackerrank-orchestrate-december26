"""Judge setup C: Opus re-judges every Haiku fail / needs_review plus a seeded, stratified random sample of the rest."""

from pathlib import Path

from test_checks import _req

from config import DATA_DIR
from evaluation.audit import agreement, merge, select_audit, wilson
from evaluation.judge import Dimension, Verdict
from evaluation.main import write_report
from store import load_requests

SCORED = load_requests(DATA_DIR / "marketing_requests.csv")


def _v(case_id: str, overall: str, dims: str | None = None) -> Verdict:
    grade = dims or ("fail" if overall == "needs_review" else overall)
    d = Dimension(verdict=grade, reasons=[f"{grade} reason"])  # type: ignore[arg-type]
    return Verdict(case_id=case_id, evidence=d, reasoning=d, decision=d, overall=overall,  # type: ignore[arg-type]
                   summary=f"{overall} summary")


def _haiku() -> dict[str, Verdict]:
    grades = ["pass", "partial", "pass", "fail", "pass", "needs_review", "partial"]
    return {r.case_id: _v(r.case_id, grades[i % len(grades)]) for i, r in enumerate(SCORED)}


def test_selects_every_fail_and_needs_review_plus_random_sample() -> None:
    haiku = _haiku()
    escalated, sample = select_audit(haiku, SCORED, sample=30)
    bad = {c for c, v in haiku.items() if v.overall in ("fail", "needs_review")}
    assert set(escalated) == bad
    assert len(sample) == 30 and not set(sample) & bad
    assert {haiku[c].overall for c in sample} <= {"pass", "partial"}


def test_sample_is_seeded_and_spread_over_objectives() -> None:
    haiku = _haiku()
    first, second = select_audit(haiku, SCORED, sample=30)[1], select_audit(haiku, SCORED, sample=30)[1]
    assert first == second
    objectives = {r.case_id: r.objective for r in SCORED}
    assert len({objectives[c] for c in first}) == 3


def test_opus_wins_and_keeps_haiku_verdict_for_the_record() -> None:
    haiku = {"case_01": _v("case_01", "fail"), "case_03": _v("case_03", "pass")}
    opus = {"case_01": _v("case_01", "pass")}
    final, source = merge(haiku, opus)
    assert final["case_01"].overall == "pass" and final["case_03"].overall == "pass"
    assert source == {"case_01": "opus (haiku: fail)", "case_03": "haiku"}


def test_agreement_and_false_pass_rate() -> None:
    haiku = {f"c{i}": _v(f"c{i}", "pass") for i in range(10)} | {"f1": _v("f1", "fail")}
    opus = {f"c{i}": _v(f"c{i}", "fail" if i < 2 else "pass") for i in range(10)} | {"f1": _v("f1", "fail")}
    stats = agreement(haiku, opus, escalated=["f1"], sample=[f"c{i}" for i in range(10)])
    assert stats["overall_agree"] == (9, 11)
    assert stats["false_pass"] == (2, 10)
    assert stats["escalated_confirmed"] == (1, 1)
    low, high = stats["false_pass_ci"]
    assert low < 0.2 < high


def test_wilson_interval_for_zero_of_thirty() -> None:
    low, high = wilson(0, 30)
    assert low == 0.0 and 0.10 < high < 0.12


def test_report_names_the_judge_of_each_case_and_shows_the_audit(tmp_path: Path) -> None:
    haiku = {"case_01": _v("case_01", "fail"), "case_03": _v("case_03", "pass")}
    opus = {"case_01": _v("case_01", "pass")}
    final, source = merge(haiku, opus)
    stats = agreement(haiku, opus, escalated=["case_01"], sample=[])
    out = tmp_path / "evaluation.md"
    write_report(final, out, sealed=frozenset(), title="t", source=source, audit=stats)
    text = out.read_text(encoding="utf-8")
    assert "Judge: opus (haiku: fail)" in text and "Judge: haiku" in text
    assert "## Opus audit" in text
    assert _req("case_01").case_id in text


def test_audit_reads_only_current_first_judge_verdicts_for_requested_cases(tmp_path: Path) -> None:
    """egm-lite findings 2 and 4: the audit must not escalate cases outside --cases, nor use verdicts written by
    another model or an older judge configuration."""
    import json

    from evaluation.main import judge_config_hash, requested_verdicts
    model = "claude-haiku-5-5"
    a, b, c = SCORED[0].case_id, SCORED[1].case_id, SCORED[2].case_id
    lines = [(model, judge_config_hash(model), a, "pass"), (model, "old-config", b, "fail"),
             ("claude-opus-5-5", judge_config_hash("claude-opus-5-5"), b, "fail"),
             (model, judge_config_hash(model), c, "fail")]
    (tmp_path / "verdicts.jsonl").write_text("".join(
        json.dumps({"model": m, "config_hash": h, "case_id": cid, "verdict": _v(cid, o).model_dump(mode="json")})
        + "\n" for m, h, cid, o in lines), encoding="utf-8")
    got = requested_verdicts(tmp_path, model, SCORED[:2])
    assert set(got) == {a} and got[a].overall == "pass"
