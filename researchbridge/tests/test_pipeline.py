"""End-to-end checks on synthetic projects (numbers are made up)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from researchbridge import cli
from researchbridge import report as rpt
from researchbridge.claims import extract
from researchbridge.ingest import ingest
from researchbridge.model import CONFLICTING, INSUFFICIENT, NOT_CHECKED, VERIFIED
from researchbridge.resolve import discover_runs
from researchbridge.verify import run_checks

from .fixtures import _w, add_eval, base_project, metrics, pct, table, write_report


def analyse(root: Path, decisions=None, reports=("report.md",)):
    files = ingest(root)
    runs = discover_runs(files)
    claims, unextracted = extract(files, list(reports))
    ch = run_checks(files, runs, claims, decisions or {})
    return claims, ch, unextracted


def by_claim(ch, claims, **match):
    """Findings for claims whose attributes match (e.g. metric='f1', fraction=0.5, epoch=2)."""
    ids = {c.id for c in claims
           if all((c.context.get(k) if k in ("fraction", "epoch") else getattr(c, k)) == v for k, v in match.items())}
    return [f for f in ch.findings if f.claim_id in ids]


def row(frac, epoch, counts):
    m = metrics(*counts)
    return (frac, epoch, pct(m["precision"]), pct(m["recall"]), pct(m["f1"]))


@pytest.fixture
def project(tmp_path):
    return base_project(tmp_path / "proj")


def test_consistent_claims_are_verified_with_recomputation(project):
    write_report(project, table([row(10, 1, (30, 20, 25)), row(50, 2, (48, 12, 12))]))
    claims, ch, _ = analyse(project)
    fs = by_claim(ch, claims, metric="f1")
    assert {f.status for f in fs} == {VERIFIED}
    assert all(any(e.role == "recomputed" for e in f.evidence) for f in fs)
    assert all(f.evidence[1].locator.path.endswith("metrics.json") for f in fs)


def test_conflicting_value_is_located(project):
    m = metrics(48, 12, 12)
    write_report(project, table([(50, 2, pct(m["precision"]), pct(m["recall"]), "83.00%")]))
    claims, ch, _ = analyse(project)
    (f,) = by_claim(ch, claims, metric="f1")
    assert f.status == CONFLICTING and f.check == "metric_value"
    assert f.evidence[0].locator.path == "report.md" and f.evidence[0].locator.line == 3
    assert f.evidence[1].locator.path == "eval_050_epoch_2/metrics.json" and f.evidence[1].locator.pointer == "/f1"


def test_claim_without_run_is_insufficient_not_conflicting(project):
    write_report(project, table([(25, 1, "70.00%", "70.00%", "70.00%")]))
    claims, ch, _ = analyse(project)
    assert {f.status for f in by_claim(ch, claims, metric="f1")} == {INSUFFICIENT}


def test_partial_evaluation_does_not_support_a_final_metric(project):
    add_eval(project, 25, 1, (20, 10, 10), partial=True)
    m = metrics(20, 10, 10)
    write_report(project, table([(25, 1, pct(m["precision"]), pct(m["recall"]), pct(m["f1"]))]))
    claims, ch, _ = analyse(project)
    (f,) = by_claim(ch, claims, metric="f1")
    assert f.status == INSUFFICIENT and "metrics.partial.json" in " ".join(f.facts)


def test_ambiguous_run_needs_review_then_decision_resolves_it(project):
    add_eval(project, 50, 2, (48, 12, 12), name="rerun/eval_050_epoch_2")
    write_report(project, table([row(50, 2, (48, 12, 12))]))
    claims, ch, _ = analyse(project)
    (f,) = by_claim(ch, claims, metric="f1")
    assert f.status == INSUFFICIENT and f.needs_review and "多个候选" in " ".join(f.facts)
    claim = next(c for c in claims if c.id == f.claim_id)
    claims, ch, _ = analyse(project, decisions={"claim_run": {claim.key: "rerun/eval_050_epoch_2"}})
    (f,) = [x for x in ch.findings if x.claim_id == claim.id]
    assert f.status == VERIFIED and f.evidence[1].locator.path == "rerun/eval_050_epoch_2/metrics.json"


def test_unparseable_metrics_file_is_reported(project):
    (project / "eval_050_epoch_2" / "metrics.json").write_text("{ not json", encoding="utf-8")
    write_report(project, table([row(50, 2, (48, 12, 12))]))
    claims, ch, _ = analyse(project)
    (f,) = by_claim(ch, claims, metric="f1")
    assert f.status == INSUFFICIENT
    parse = [x for x in ch.findings if x.check == "parse"]
    assert parse and "eval_050_epoch_2/metrics.json" in parse[0].facts[0]


def test_metrics_file_disagreeing_with_predictions_is_a_conflict(project):
    m = metrics(48, 12, 12)
    tampered = {**m, "f1": 0.9}
    _w(project / "eval_050_epoch_2" / "metrics.json", tampered)
    write_report(project, table([(50, 2, pct(m["precision"]), pct(m["recall"]), "90.00%")]))
    claims, ch, _ = analyse(project)
    (f,) = by_claim(ch, claims, metric="f1")
    assert f.status == CONFLICTING and f.check == "metric_recompute"


def test_best_epoch_is_reselected_from_all_candidates(project):
    write_report(project, "- 50%：第 1 轮，F1=" + pct(metrics(50, 10, 10)["f1"]) + "，五轮已完成。\n"
                          "- 10%：第 1 轮，F1=" + pct(metrics(30, 20, 25)["f1"]) + "，五轮已完成。\n")
    claims, ch, _ = analyse(project)
    best = {c.context["fraction"]: f.status for c in claims if c.kind == "best_epoch"
            for f in ch.findings if f.claim_id == c.id}
    assert best == {0.5: VERIFIED, 0.1: CONFLICTING}  # 10%: epoch 2 has the higher F1


def test_best_epoch_with_missing_candidate_is_insufficient(project):
    import shutil

    shutil.rmtree(project / "eval_010_epoch_2")
    write_report(project, "- 10%：第 1 轮，F1=" + pct(metrics(30, 20, 25)["f1"]) + "\n")
    claims, ch, _ = analyse(project)
    (f,) = [f for c in claims if c.kind == "best_epoch" for f in ch.findings if f.claim_id == c.id]
    assert f.status == INSUFFICIENT


def test_summary_file_is_checked_against_raw_runs(project):
    m = metrics(48, 12, 12)
    _w(project / "best_models.json", {"50": {"fraction": 0.5, "epoch": 2, "evaluation": "C:\\x\\eval_050_epoch_2",
                                             "adapter": "C:\\x\\train_050\\checkpoints\\checkpoint-10", **m, "f1": 0.5}})
    write_report(project, "无指标\n")
    _, ch, _ = analyse(project)
    (f,) = [x for x in ch.findings if x.check == "summary_consistency"]
    assert f.status == CONFLICTING and any("f1" in x for x in f.facts)
    assert any("另一台机器" in x for x in f.facts)


def test_unparsed_numeric_statement_is_listed_as_not_checked(project):
    write_report(project, "我们的方法比基线高约 5% 的 F1。\n")
    claims, ch, unextracted = analyse(project)
    assert not [c for c in claims if c.kind == "metric"]
    assert [l.line for l in unextracted] == [1]


def test_unknown_claim_kind_is_not_checked(project):
    write_report(project, "none\n")
    files = ingest(project)
    from researchbridge.model import Claim, Locator

    ch = run_checks(files, discover_runs(files), [Claim("C1", "novel_kind", "x", Locator("report.md", line=1))])
    assert ch.findings[0].status == NOT_CHECKED


def _tree_hash(root: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(root.rglob("*")):
        h.update(str(p.relative_to(root)).encode())
        if p.is_file():
            h.update(p.read_bytes())
            h.update(str(p.stat().st_mtime_ns).encode())
    return h.hexdigest()


def test_cli_is_read_only_deterministic_and_detects_stale_reports(project, tmp_path, monkeypatch):
    monkeypatch.setenv("RESEARCHBRIDGE_HOME", str(tmp_path / "state"))
    write_report(project, table([row(50, 2, (48, 12, 12))]))
    before = _tree_hash(project)
    assert cli.main(["check", str(project)]) == 0
    assert _tree_hash(project) == before  # nothing written into the research project
    state = cli.state_dir(project)
    first = (state / "report.json").read_bytes()
    assert cli.main(["check", str(project)]) == 0
    assert (state / "report.json").read_bytes() == first
    assert cli.main(["verify-report", str(project)]) == 0
    _w(project / "eval_050_epoch_2" / "metrics.json", metrics(47, 12, 13))
    assert cli.main(["verify-report", str(project)]) == 1
    log = [json.loads(l) for l in (state / "runs.jsonl").read_text().splitlines()]
    assert len(log) == 2 and all(e["command"] == "check" for e in log)


def test_decide_records_an_approval_used_by_the_next_check(project, tmp_path, monkeypatch):
    monkeypatch.setenv("RESEARCHBRIDGE_HOME", str(tmp_path / "state"))
    add_eval(project, 50, 2, (48, 12, 12), name="rerun/eval_050_epoch_2")
    write_report(project, table([row(50, 2, (48, 12, 12))]))
    cli.main(["check", str(project)])
    rep = json.loads((cli.state_dir(project) / "report.json").read_text())
    pending = [f for f in rep["findings"] if f["needs_review"]]
    cid = pending[0]["claim_id"]
    cli.main(["decide", str(project), "--claim", cid, "--run", "eval_050_epoch_2", "--note", "原始运行"])
    cli.main(["check", str(project)])
    rep = json.loads((cli.state_dir(project) / "report.json").read_text())
    f = next(x for x in rep["findings"] if x["claim_id"] == cid and x["check"] == "metric_value")
    key = next(c["key"] for c in rep["claims"] if c["id"] == cid)
    assert f["status"] == VERIFIED and rep["decisions"]["claim_run"][key] == "eval_050_epoch_2"
    assert "人工裁定" in (cli.state_dir(project) / "report.md").read_text()


def test_decisions_survive_report_edits_and_status_override_is_visible(project, tmp_path, monkeypatch):
    """Decisions follow the content, not the position: adding a line above must not move them."""
    monkeypatch.setenv("RESEARCHBRIDGE_HOME", str(tmp_path / "state"))
    add_eval(project, 50, 2, (48, 12, 12), name="rerun/eval_050_epoch_2")
    write_report(project, table([row(50, 2, (48, 12, 12))]))
    cli.main(["check", str(project)])
    rep = json.loads((cli.state_dir(project) / "report.json").read_text())
    target = next(f for f in rep["findings"] if f["needs_review"])
    cli.main(["decide", str(project), "--claim", target["claim_id"], "--run", "eval_050_epoch_2", "--note", "原始"])
    # Prepend a new table row: every positional id shifts, the decision must still apply to the same claim.
    write_report(project, table([row(10, 1, (30, 20, 25)), row(50, 2, (48, 12, 12))]))
    cli.main(["check", str(project)])
    rep = json.loads((cli.state_dir(project) / "report.json").read_text())
    f50 = [f for f in rep["findings"] if f["check"] == "metric_value"
           and next(c for c in rep["claims"] if c["id"] == f["claim_id"])["context"].get("fraction") == 0.5]
    assert f50 and {f["status"] for f in f50} == {VERIFIED}

    # A human status override is recorded on the finding and in the report, not applied silently.
    from researchbridge.tests.fixtures import _w as w
    w(project / "eval_010_epoch_1" / "config.json", {**json.loads((project / "eval_010_epoch_1" / "config.json").read_text()),
                                                     "fraction": 0.3})
    cli.main(["check", str(project)])
    rep = json.loads((cli.state_dir(project) / "report.json").read_text())
    amb = next(f for f in rep["findings"] if f["check"] == "field_ambiguity")
    cli.main(["decide", str(project), "--ack", amb["id"], "--status", "verified", "--note", "默认参数残留"])
    cli.main(["check", str(project)])
    rep = json.loads((cli.state_dir(project) / "report.json").read_text())
    amb = next(f for f in rep["findings"] if f["check"] == "field_ambiguity")
    assert amb["status"] == VERIFIED and not amb["needs_review"] and amb["decided"]["note"] == "默认参数残留"
    assert any("由“证据不足”改为“已验证”（依据人工裁定）" in x for x in amb["facts"])
    assert "状态定为已验证" in (cli.state_dir(project) / "report.md").read_text()
