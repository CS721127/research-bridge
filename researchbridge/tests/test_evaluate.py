"""The evaluator itself: metrics on constructed rows, claim matching, overlays, and the synthetic case set."""

from __future__ import annotations

from pathlib import Path

from researchbridge import evaluate as E
from researchbridge.evals import synthetic
from researchbridge.model import CONFLICTING, INSUFFICIENT, VERIFIED

from .fixtures import _w


def row(truth: str, pred: str, **kw) -> dict:
    return {"id": "x", "truth": truth, "pred": pred, "tag": "t", "origin": "o", "split": "s", "project": "p",
            "extracted": pred != E.NOT_EXTRACTED, "fields_ok": pred != E.NOT_EXTRACTED, "needs_review": False, **kw}


def test_false_verified_counts_only_claims_that_should_not_be_verified() -> None:
    m = E.metrics([row(CONFLICTING, VERIFIED), row(INSUFFICIENT, VERIFIED), row(INSUFFICIENT, INSUFFICIENT), row(VERIFIED, VERIFIED)])
    assert (m["false_verified"], m["negatives"]) == (2, 3)
    assert m["false_verified_rate"] == 2 / 3
    assert m["verified_precision"] == 1 / 3


def test_conflict_precision_and_recall() -> None:
    m = E.metrics([row(CONFLICTING, CONFLICTING), row(CONFLICTING, VERIFIED), row(VERIFIED, CONFLICTING), row(VERIFIED, VERIFIED)])
    assert m["conflict_precision"] == 0.5
    assert m["conflict_recall"] == 0.5
    assert m["false_conflicts"] == 1


def test_unextracted_claim_is_a_miss_not_a_pass() -> None:
    m = E.metrics([row(VERIFIED, E.NOT_EXTRACTED), row(VERIFIED, VERIFIED)])
    assert m["extraction_recall"] == 0.5
    assert m["status_accuracy"] == 0.5
    assert m["verified_recall"] == 0.5


def test_zero_errors_on_few_cases_still_has_a_wide_upper_bound() -> None:
    assert E.wilson_upper(0, 10) > 0.25
    assert E.wilson_upper(0, 1000) < 0.01
    assert E.wilson_upper(0, 0) is None


def test_run_matching_scores_missing_and_wrong_runs() -> None:
    m = E.metrics([row(VERIFIED, VERIFIED, true_run="a", pred_run="a"), row(VERIFIED, VERIFIED, true_run="b", pred_run="c"),
                   row(VERIFIED, INSUFFICIENT, true_run="d", pred_run=None), row(INSUFFICIENT, INSUFFICIENT, true_run=None, pred_run=None)])
    assert m["run_match_precision"] == 0.5
    assert m["run_match_recall"] == 1 / 3


def test_citation_needs_the_labelled_location() -> None:
    case = {"report": "report.md", "sources": [{"path": "r.json", "pointer": "/a"}]}
    good = [{"evidence": [{"locator": {"path": "report.md"}}, {"locator": {"path": "r.json", "pointer": "/a"}}]}]
    wrong = [{"evidence": [{"locator": {"path": "r.json", "pointer": "/b"}}]}]
    self_only = [{"evidence": [{"locator": {"path": "report.md"}}]}]
    assert E._cited(case, good) and not E._cited(case, wrong) and not E._cited(case, self_only)


def test_markup_does_not_change_the_number() -> None:
    assert E._same_number("**0.912**", "0.912")
    assert E._same_number(r"\textbf{0.912}", "0.912")
    assert E._same_number("85.30%", "85.3")
    assert not E._same_number("0.91", "0.92")


def planted_project(tmp_path: Path) -> tuple[Path, str, str]:
    _w(tmp_path / "r.json", {"methods": {"alpha": {"f1": 0.71}, "beta": {"f1": 0.83}, "gamma": {"f1": 0.65}}})
    good, bad = "| beta | 0.83 |", "| beta | 0.88 |"
    _w(tmp_path / "report.md", f"| 方法 | F1 |\n|---|---|\n| alpha | 0.71 |\n{good}\n| gamma | 0.65 |\n")
    return tmp_path, good, bad


def test_overlay_plants_an_error_without_touching_the_project(tmp_path: Path) -> None:
    root, good, bad = planted_project(tmp_path)
    before = (root / "report.md").read_bytes()
    project = {"name": "p", "project": str(root), "reports": ["report.md"], "origin": "real", "split": "heldout",
               "overlays": [{"path": "report.md", "line": 4, "old": good, "new": bad}],
               "cases": [{"id": "c", "report": "report.md", "line": 4, "col": 1, "row": "beta", "column": "F1", "value": "0.88", "truth": CONFLICTING}]}
    rows = E.score_project(project, E.predict_rules)
    assert rows[0]["pred"] == CONFLICTING
    assert (root / "report.md").read_bytes() == before


def test_overlay_refuses_text_that_is_not_in_the_file(tmp_path: Path) -> None:
    root, _, bad = planted_project(tmp_path)
    try:
        E.predict_rules(root, ["report.md"], [{"path": "report.md", "line": 4, "old": "| other | 0.1 |", "new": bad}])
    except ValueError:
        return
    raise AssertionError("过期的覆盖内容应当报错，而不是静默应用")


def test_decisions_cannot_improve_the_score(tmp_path: Path) -> None:
    """The baseline passes no decisions; a stale decisions file in the state directory has no way in."""
    root, _, _ = planted_project(tmp_path)
    assert E.predict_rules(root, ["report.md"], [])["decisions"] == {}


def test_synthetic_set_labels_every_scenario_and_scores(tmp_path: Path) -> None:
    projects = synthetic.build(tmp_path)
    assert len(projects) == len(synthetic.SCENARIOS) + 1
    assert all(p["cases"] for p in projects)
    truths = {c["truth"] for p in projects for c in p["cases"]}
    assert truths == {VERIFIED, CONFLICTING, INSUFFICIENT}
    ids = [c["id"] for p in projects for c in p["cases"]]
    assert len(ids) == len(set(ids))
    result = E.evaluate(projects, E.predict_rules)
    assert result["groups"]["全部"]["cases"] == len(ids)
    assert "错误肯定率" in E.render(result)
