"""Hash inventories, separately packaged weights, nested projects and report discovery (synthetic data)."""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

from researchbridge import cli
from researchbridge.claims import extract
from researchbridge.ingest import ingest
from researchbridge.model import CONFLICTING, INSUFFICIENT, VERIFIED
from researchbridge.resolve import discover_runs
from researchbridge.verify import run_checks

from .fixtures import _w, base_project, metrics, pct, write_report


def check(root: Path, reports: list[str]):
    files = ingest(root)
    runs = discover_runs(files)
    claims, _ = extract(files, reports)
    return claims, run_checks(files, runs, claims, {}, root)


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def test_sha256sum_inventories_distinguish_current_and_snapshot(tmp_path):
    root = tmp_path / "proj"
    _w(root / "a.txt", "alpha")
    _w(root / "b.txt", "beta (edited later)")
    _w(root / "report.md", "none\n")
    lines = f"{sha(b'alpha')}  a.txt\n{sha(b'beta')}  b.txt\n"
    _w(root / "records" / "FILE_SHA256.txt", lines)
    _w(root / "records" / "RELEASE_2026-01-01_SHA256.txt", lines)
    _w(root / "records" / "DATA_SHA256.txt", f"{sha(b'x')}  data/pairs.csv\n{sha(b'y')}  data/manifest.json\n")
    _, ch = check(root, ["report.md"])
    by_file = {f.facts[0].split(" ")[0]: f for f in ch.findings if f.check == "manifest_integrity"}
    assert by_file["records/FILE_SHA256.txt"].status == CONFLICTING
    assert by_file["records/RELEASE_2026-01-01_SHA256.txt"].status == INSUFFICIENT  # a snapshot, not a contradiction
    assert by_file["records/DATA_SHA256.txt"].status == INSUFFICIENT and "2 个缺失" in by_file["records/DATA_SHA256.txt"].facts[0]


def _selection(root: Path, folder: str, weights: bytes, recorded_sha: str, f1: float) -> None:
    _w(root / folder / "selection_info.json", {"fraction": "50", "epoch": 2, "checkpoint": "checkpoint-10",
                                               "dev_f1": f1, "weight_sha256": recorded_sha, "base_model": "demo/model-1b"})
    (root / folder / "adapter_model.safetensors").write_bytes(weights)


def test_selected_weights_are_hashed_and_linked_to_runs(tmp_path):
    root = base_project(tmp_path / "proj")
    f1 = metrics(48, 12, 12)["f1"]
    _selection(root, "selected_050", b"fake-weights", sha(b"fake-weights"), f1)
    write_report(root, "各比例的原始预测、错误明细、模型检查点和代码均保留。\n")
    _, ch = check(root, ["report.md"])
    (sel,) = [f for f in ch.findings if f.check == "selected_weights"]
    assert sel.status == VERIFIED and any("checkpoint-10 存在" in x for x in sel.facts)
    retained = next(f for f in ch.findings if f.check == "retained")
    assert any("单独保存并通过哈希核对" in x and "train_050/checkpoint-10" in x for x in retained.facts)
    assert retained.status == INSUFFICIENT  # the other three checkpoints still have no weights anywhere

    (root / "selected_050" / "adapter_model.safetensors").write_bytes(b"tampered")
    _, ch = check(root, ["report.md"])
    (sel,) = [f for f in ch.findings if f.check == "selected_weights"]
    assert sel.status == CONFLICTING and "权重文件哈希与记录不一致" in sel.facts


def test_package_note_explains_missing_weights(tmp_path):
    root = base_project(tmp_path / "proj")
    _w(root / "PACKAGE_README.txt", "Logs and reports included; model weights, optimizer and caches excluded. Test was not run.")
    write_report(root, "- 每轮权重及优化器：train_XXX/checkpoints/checkpoint-*/。\n")
    _, ch = check(root, ["report.md"])
    f = next(f for f in ch.findings if f.check == "retained")
    assert f.status == INSUFFICIENT
    assert any("PACKAGE_README.txt:1" in x and "excluded" in x for x in f.facts)
    assert "有意的" in f.inference


def test_scanning_from_a_parent_folder(tmp_path):
    parent = tmp_path / "parent"
    proj = base_project(parent / "pkg" / "proj")
    m = metrics(48, 12, 12)
    _w(proj / "best_models.json", {"50": {"fraction": 0.5, "epoch": 2, "evaluation": "C:\\\\old\\\\eval_050_epoch_2",
                                          "adapter": "C:\\\\old\\\\train_050\\\\checkpoints\\\\checkpoint-10", **m}})
    write_report(proj, "- 逐篇预测、评分核对：eval_XXX_epoch_N/。\n"
                       f"| 训练比例 | 轮次 | F1 |\n|---|---|---|\n| 50% | 2 | {pct(m['f1'])} |\n")
    files = ingest(parent)
    runs = discover_runs(files)
    assert cli.default_reports(files, runs) == ["pkg/proj/report.md"]
    claims, ch = check(parent, ["pkg/proj/report.md"])
    statuses = {f.check: f.status for f in ch.findings}
    assert statuses["retained"] == VERIFIED  # path pattern resolved relative to the report's folder
    assert statuses["summary_consistency"] == VERIFIED  # runs found by folder name under the parent
    assert statuses["metric_value"] == VERIFIED


def test_instruction_files_are_not_mined_and_loose_retention_is_ignored(tmp_path):
    root = base_project(tmp_path / "proj")
    _w(root / "AGENTS.md", "- 旧版日志原地保留，不得覆盖。\n")
    _w(root / "CODEX_TASK.md", "检查代码与日志，均保留。\n")
    write_report(root, "旧版过程日志继续保留。\n")
    files = ingest(root)
    assert cli.default_reports(files, discover_runs(files)) == ["report.md"]
    claims, _ = extract(files, ["report.md"])
    assert not [c for c in claims if c.kind == "retained"]
