import json
import re
from pathlib import Path

from config import DATA_DIR, ROOT_DIR
from evaluation.scorer import ACCURACY_FIELDS, diff, expected_plans, score_case, summarize
from evaluation.splits import INSPECTED_CASES, SPIKE_CASES, dev_holdout, shadow
from schemas import Plan
from store import load_requests

SAMPLES = load_requests(DATA_DIR / "sample_marketing_requests.csv")


def test_perfect_plan_scores_one() -> None:
    expected = expected_plans()
    for case_id in ("case_01", "case_636", "case_12"):
        scores = score_case(expected[case_id], expected[case_id])
        assert {f: scores[f] for f in ACCURACY_FIELDS} == {f: 1.0 for f in ACCURACY_FIELDS}, case_id


def test_wrong_amount_and_missing_test_penalised() -> None:
    expected = expected_plans()["case_636"]
    data = expected.model_dump(mode="json", exclude_unset=True)
    data["allocations_json"][0]["allocation_usd"] -= 10
    data["comparisons_json"] = []
    scores = score_case(Plan.model_validate(data), expected)
    assert scores["alloc_exact"] == 0.0 and scores["alloc_pair_jaccard"] == 1.0
    assert scores["alloc_amount_error_usd"] == 10.0
    assert scores["test_proposed_agree"] == 0.0


def test_split_deterministic_and_disjoint() -> None:
    dev, holdout = dev_holdout(SAMPLES)
    assert (dev, holdout) == dev_holdout(SAMPLES)
    assert len(holdout) == 10 and len(dev) == 27 and not set(dev) & set(holdout)
    assert set(SPIKE_CASES) | set(INSPECTED_CASES) <= set(dev)
    objectives = {r.case_id: r.objective for r in SAMPLES}
    unseen = set(SPIKE_CASES) | set(INSPECTED_CASES)
    available = {o for c, o in objectives.items() if c not in unseen}
    assert {objectives[c] for c in holdout} == available
    scored = load_requests(DATA_DIR / "marketing_requests.csv")
    picked = shadow(scored)
    assert picked == shadow(scored) and len(picked) == 50 and len(set(picked)) == 50


def test_diff_marks_regression() -> None:
    prev = {"fields": {"alloc_exact": 0.8, "evidence_recall": 0.4}, "violations_by_type": {"schema": 1},
            "cases": {"case_01": {"alloc_exact": 1.0}}, "flagged": 0, "retries": 2, "cost_usd": 0.2}
    cur = {"fields": {"alloc_exact": 0.7, "evidence_recall": 0.5}, "violations_by_type": {"schema": 3},
           "cases": {"case_01": {"alloc_exact": 0.0}}, "flagged": 1, "retries": 2, "cost_usd": 0.25}
    report = diff(prev, cur)
    assert re.search(r"alloc_exact.*0\.800.*0\.700.*▼", report)
    assert re.search(r"evidence_recall.*▲", report)
    assert "case_01" in report and "schema" in report


def test_summarize_writes_history(tmp_path: Path) -> None:
    from decider import CaseResult
    from runner import config_hash, result_to_json
    expected = expected_plans()
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    with (run_dir / "checkpoint.jsonl").open("w") as fh:
        for case_id in ("case_01", "case_636"):
            result = CaseResult(case_id=case_id, plan=expected[case_id], flagged=False, violations=[], retries=0,
                                turns=2, usage={"calls": 2, "input": 1, "output": 1, "cache_write": 0,
                                                "cache_read": 0}, cost_usd=0.01)
            fh.write(json.dumps({"model": "m", "case_id": case_id, "config_hash": config_hash("m"),
                                 "result": result_to_json(result)}) + "\n")
    summary = summarize(run_dir, "all", history_dir=tmp_path / "history", case_ids=["case_01", "case_636"])
    assert summary["fields"]["alloc_exact"] == 1.0 and summary["headline"] == 1.0
    assert summary["n_cases"] == 2 and summary["cost_usd"] == 0.02
    assert len(list((tmp_path / "history").glob("*_m_all.json"))) == 1


def test_holdout_answers_not_in_prompts() -> None:
    """Safety X3: nothing from a holdout case's worked answer may appear in prompts or tool descriptions."""
    import prompts
    _, holdout = dev_holdout(SAMPLES)
    expected = expected_plans()
    prompt_text = "\n".join([prompts.DECIDER_SYSTEM, prompts.DECIDER_USER, prompts.DECIDER_RETRY,
                             json.dumps(prompts.TOOL_DESCRIPTIONS), getattr(prompts, "JUDGE_SYSTEM", "")])
    prompt_text += "\n".join(p.read_text() for p in (ROOT_DIR / "code").glob("prompts*") if p.is_file())
    prompt_ids = set(re.findall(r"\b[a-z-]+_\d+\b", prompt_text))
    from store import all_source_ids
    assert not prompt_ids & set(all_source_ids()), "prompt examples must use placeholder IDs, not real records"
    for case_id in holdout:
        assert case_id not in prompt_ids
        answer = expected[case_id].model_dump(mode="json")
        answer_ids = set(re.findall(r"\b[a-z-]+_\d+\b", json.dumps(answer)))
        assert not answer_ids & prompt_ids, (case_id, answer_ids & prompt_ids)
        assert answer["rationale"][:60] not in prompt_text


def test_holdout_diff_hides_cases() -> None:
    hid = dev_holdout(SAMPLES)[1][0]  # derived, never hardcoded: the holdout guard hook blocks tool calls naming it
    prev = {"fields": {"alloc_exact": 0.8}, "cases": {hid: {"alloc_exact": 1.0}}}
    cur = {"fields": {"alloc_exact": 0.7}, "cases": {hid: {"alloc_exact": 0.0}}}
    assert hid not in diff(prev, cur, per_case=False)


def test_counts_proposed_tests_without_creative_recommendation(tmp_path: Path) -> None:
    """Label-free telemetry: a proposed test of a creative change should come with a creative recommendation."""
    from decider import CaseResult
    from runner import config_hash, result_to_json
    expected = expected_plans()
    with_rec = expected["case_01"]
    without_rec = with_rec.model_copy(update={"creative_recommendations_json": []})
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    with (run_dir / "checkpoint.jsonl").open("w") as fh:
        for case_id, plan in (("case_01", with_rec), ("case_636", without_rec)):
            result = CaseResult(case_id=case_id, plan=plan, flagged=False, violations=[], retries=0, turns=1,
                                usage={}, cost_usd=0.0)
            fh.write(json.dumps({"model": "m", "case_id": case_id, "config_hash": config_hash("m"),
                                 "result": result_to_json(result)}) + "\n")
    summary = summarize(run_dir, "shadow", ["case_01", "case_636"], history_dir=None, labelled=False)
    assert summary["tests_without_creative"] == 1
    assert "| v:tests_without_creative | 0.000 | 1.000 | ▼ |" in diff({"tests_without_creative": 0}, summary)


def test_rationale_fact_recall_is_scored_but_not_in_headline() -> None:
    expected = expected_plans()["case_21"]
    assert score_case(expected, expected)["rationale_fact_recall"] == 1.0
    vague = expected.model_copy(update={"rationale": "Both ads meet the limit; fund them."})
    assert score_case(vague, expected)["rationale_fact_recall"] == 0.0
    assert "rationale_fact_recall" not in ACCURACY_FIELDS


def test_rationale_style_telemetry(tmp_path: Path) -> None:
    """Label-free: internal record IDs and tool names do not belong in a client-facing rationale."""
    from decider import CaseResult
    from runner import config_hash, result_to_json
    base = expected_plans()["case_01"]
    plans = {"case_01": base,
             "case_636": base.model_copy(update={"rationale": "get_candidates ranked scope_7 first; see "
                                                              "outcome-report_3. Fund ad_13 there."})}
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    with (run_dir / "checkpoint.jsonl").open("w") as fh:
        for case_id, plan in plans.items():
            result = CaseResult(case_id=case_id, plan=plan, flagged=False, violations=[], retries=0, turns=1,
                                usage={}, cost_usd=0.0)
            fh.write(json.dumps({"model": "m", "case_id": case_id, "config_hash": config_hash("m"),
                                 "result": result_to_json(result)}) + "\n")
    summary = summarize(run_dir, "shadow", list(plans), history_dir=None, labelled=False)
    assert summary["rationale_ids"] == 1 and summary["rationale_tool_names"] == 1
    assert summary["rationale_chars_median"] > 0
    assert "| v:rationale_ids |" in diff({}, summary)


def test_rationale_fact_f1_penalises_number_dumps() -> None:
    expected = expected_plans()["case_21"]
    assert score_case(expected, expected)["rationale_fact_f1"] == 1.0
    dump = expected.model_copy(update={"rationale": expected.rationale + " Also 1, 2, 3, 4, 5, 6, 7, 8, 9, 11, 12."})
    scores = score_case(dump, expected)
    assert scores["rationale_fact_recall"] == 1.0 and scores["rationale_fact_f1"] < 0.8
    assert "rationale_fact_f1" not in ACCURACY_FIELDS
