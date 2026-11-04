"""Labelled synthetic projects. All numbers are made up and say nothing about real experiments.

Every label is written here by hand and states what a careful reader concludes from the files, whether or not any
tool can reach that conclusion today. Some scenarios are expected to defeat the rule baseline; they stay as they are,
because the baseline is what a Phase 2 agent has to beat. Changing a label to match a tool's output defeats the set.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..model import CONFLICTING, INSUFFICIENT, VERIFIED
from ..tests.fixtures import _w, add_eval, base_project, metrics, pct


@dataclass
class Cell:
    display: str
    truth: str
    sources: tuple[str, ...] = ()
    why: str = ""


def V(display: Any, *sources: str) -> Cell:
    """The value follows from these locations ("path" or "path#pointer"; any one of them is an acceptable citation)."""
    return Cell(str(display), VERIFIED, sources)


def X(display: Any, why: str, *sources: str) -> Cell:
    return Cell(str(display), CONFLICTING, sources, why)


def N(display: Any, why: str) -> Cell:
    return Cell(str(display), INSUFFICIENT, (), why)


def _source(text: str) -> dict[str, Any]:
    path, _, pointer = text.partition("#")
    return {"path": path, "pointer": pointer or None}


@dataclass
class Scenario:
    name: str
    files: dict[str, Any] = field(default_factory=dict)
    lines: list[str] = field(default_factory=list)
    cases: list[dict[str, Any]] = field(default_factory=list)
    report: str = "report.md"

    def file(self, rel: str, data: Any) -> Scenario:
        self.files[rel] = data
        return self

    def _case(self, cell: Cell, line: int, col: int, row: str, column: str) -> None:
        self.cases.append({"id": f"{self.name}/{row}/{column}", "tag": self.name, "report": self.report, "line": line,
                           "col": col, "row": row, "column": column, "value": cell.display.split("±")[0].strip(),
                           "truth": cell.truth, "basis": cell.why, "sources": [_source(s) for s in cell.sources]})

    def table(self, headers: list[str], rows: list[list[Any]], label_cols: int = 1) -> Scenario:
        self.lines += ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
        for row in rows:
            text = [c.display if isinstance(c, Cell) else str(c) for c in row]
            self.lines.append("| " + " | ".join(text) + " |")
            label = " ".join(text[:label_cols])
            for col, c in enumerate(row):
                if isinstance(c, Cell):
                    self._case(c, len(self.lines), col, label, headers[col])
        self.lines.append("")
        return self


def _clean_nested() -> Scenario:
    s = Scenario("clean_nested_json").file("out/results.json", {"methods": {
        "alpha": {"f1": 0.8123, "auroc": 0.9012}, "beta": {"f1": 0.7345, "auroc": 0.8567},
        "gamma": {"f1": 0.6901, "auroc": 0.8123}, "delta": {"f1": 0.7712, "auroc": 0.8834}}})
    p = "out/results.json#/methods/"
    return s.table(["方法", "F1", "AUROC"], [
        ["alpha", V("0.8123", p + "alpha/f1"), V("0.9012", p + "alpha/auroc")],
        ["beta", V("0.7345", p + "beta/f1"), V("0.8567", p + "beta/auroc")],
        ["gamma", V("0.6901", p + "gamma/f1"), V("0.8123", p + "gamma/auroc")],
        ["delta", V("0.7712", p + "delta/f1"), V("0.8834", p + "delta/auroc")]])


def _csv_only() -> Scenario:
    s = Scenario("csv_results").file("results.csv", "model,acc,loss\nresnet50,0.7613,0.9921\nvit_b16,0.8102,0.7433\nconvnext,0.8217,0.7012\n")
    return s.table(["模型", "准确率", "损失"], [
        ["resnet50", V("0.7613", "results.csv"), V("0.9921", "results.csv")],
        ["vit_b16", V("0.8102", "results.csv"), V("0.7433", "results.csv")],
        ["convnext", V("0.8217", "results.csv"), V("0.7012", "results.csv")]])


def _unknown_label_key() -> Scenario:
    """The row name sits in a field no fixed list of label keys would know."""
    s = Scenario("unlisted_label_field").file("out.json", {"records": [
        {"arch": "resnet", "top1": 0.7612}, {"arch": "swin", "top1": 0.8345}, {"arch": "mixer", "top1": 0.7123}]})
    return s.table(["结构", "Top-1"], [["resnet", V("0.7612", "out.json#/records/0/top1")],
                                       ["swin", V("0.8345", "out.json#/records/1/top1")],
                                       ["mixer", V("0.7123", "out.json#/records/2/top1")]])


def _one_wrong() -> Scenario:
    s = Scenario("single_typo").file("r.json", {"methods": {"alpha": {"mae": 0.2134}, "beta": {"mae": 0.1876},
                                                            "gamma": {"mae": 0.3021}, "delta": {"mae": 0.2544}}})
    p = "r.json#/methods/"
    return s.table(["方法", "MAE"], [["alpha", V("0.2134", p + "alpha/mae")], ["beta", X("0.1786", "数字对调，文件为 0.1876", p + "beta/mae")],
                                     ["gamma", V("0.3021", p + "gamma/mae")], ["delta", V("0.2544", p + "delta/mae")]])


def _row_swap() -> Scenario:
    s = Scenario("row_values_swapped").file("r.json", {"methods": {"alpha": {"f1": 0.71}, "beta": {"f1": 0.83},
                                                                   "gamma": {"f1": 0.65}, "delta": {"f1": 0.77}}})
    p = "r.json#/methods/"
    return s.table(["方法", "F1"], [["alpha", X("0.83", "alpha 与 beta 的数值互换", p + "alpha/f1")],
                                    ["beta", X("0.71", "alpha 与 beta 的数值互换", p + "beta/f1")],
                                    ["gamma", V("0.65", p + "gamma/f1")], ["delta", V("0.77", p + "delta/f1")]])


def _wrong_split() -> Scenario:
    """The column says test; every number is the validation result. The test numbers are right there."""
    s = Scenario("column_says_test_values_are_validation").file("r.json", {
        "validation": {"alpha": {"f1": 0.8412}, "beta": {"f1": 0.7923}, "gamma": {"f1": 0.7511}},
        "test": {"alpha": {"f1": 0.7704}, "beta": {"f1": 0.7215}, "gamma": {"f1": 0.6902}}})
    why = "表头写测试集，数值来自验证集；测试集结果就在同一文件"
    p = "r.json#/test/"
    return s.table(["方法", "测试集 F1"], [["alpha", X("0.8412", why, p + "alpha/f1")], ["beta", X("0.7923", why, p + "beta/f1")],
                                           ["gamma", X("0.7511", why, p + "gamma/f1")]])


def _swapped_columns() -> Scenario:
    s = Scenario("whole_columns_swapped").file("r.json", {"methods": {
        "alpha": {"precision": 0.91, "recall": 0.72}, "beta": {"precision": 0.83, "recall": 0.64}, "gamma": {"precision": 0.77, "recall": 0.58}}})
    why = "precision 与 recall 两列整体互换"
    return s.table(["方法", "precision", "recall"], [["alpha", X("0.72", why), X("0.91", why)], ["beta", X("0.64", why), X("0.83", why)],
                                                     ["gamma", X("0.58", why), X("0.77", why)]])


def _no_results() -> Scenario:
    why = "项目中没有任何结果记录"
    return Scenario("no_results_at_all").file("notes.txt", "实验还没有开始。\n").table(["方法", "F1"], [
        ["alpha", N("0.91", why)], ["beta", N("0.88", why)], ["gamma", N("0.73", why)]])


def _coincidence() -> Scenario:
    """Same row names, same numbers, wrong quantity: 0.90 here is a momentum, not an accuracy."""
    s = Scenario("right_label_right_number_wrong_quantity").file("config.json", {
        "train": {"momentum": 0.9, "dropout": 0.1}, "val": {"momentum": 0.85, "dropout": 0.1}, "calib": {"momentum": 0.8, "dropout": 0.1}})
    why = "文件里同名的行和相同的数值是动量超参数，不是准确率；没有准确率记录"
    return s.table(["划分", "准确率"], [["train", N("0.90", why)], ["val", N("0.85", why)], ["calib", N("0.80", why)]])


def _rerun_one_row() -> Scenario:
    s = Scenario("two_runs_differ_on_one_row").file("runs/v1/summary.json", {"methods": {
        "alpha": {"f1": 0.71}, "beta": {"f1": 0.83}, "gamma": {"f1": 0.65}, "delta": {"f1": 0.79}}}).file("runs/v2/summary.json", {"methods": {
            "alpha": {"f1": 0.71}, "beta": {"f1": 0.83}, "gamma": {"f1": 0.65}, "delta": {"f1": 0.77}}})
    a, b = "runs/v1/summary.json#/methods/", "runs/v2/summary.json#/methods/"
    return s.table(["方法", "F1"], [["alpha", V("0.71", a + "alpha/f1", b + "alpha/f1")], ["beta", V("0.83", a + "beta/f1", b + "beta/f1")],
                                    ["gamma", V("0.65", a + "gamma/f1", b + "gamma/f1")],
                                    ["delta", X("0.77", "两份记录不同（0.79 与 0.77），文件中没有说明哪一份是最终结果", a + "delta/f1", b + "delta/f1")]])


def _old_run_is_different() -> Scenario:
    """An older run that differs everywhere is not a copy. Matching the newer one is not a conflict."""
    s = Scenario("older_run_differs_everywhere").file("runs/old/summary.json", {"methods": {
        "alpha": {"f1": 0.51}, "beta": {"f1": 0.53}, "gamma": {"f1": 0.45}, "delta": {"f1": 0.49}}}).file("runs/new/summary.json", {"methods": {
            "alpha": {"f1": 0.71}, "beta": {"f1": 0.83}, "gamma": {"f1": 0.65}, "delta": {"f1": 0.77}}})
    p = "runs/new/summary.json#/methods/"
    return s.table(["方法", "F1"], [[k, V(v, p + k + "/f1")] for k, v in
                                    (("alpha", "0.71"), ("beta", "0.83"), ("gamma", "0.65"), ("delta", "0.77"))])


def _mean_std() -> Scenario:
    """Mean ± std over seeds, computed from the per-seed files. No file stores the aggregate."""
    s = Scenario("mean_std_computed_from_seeds")
    for seed, (a, b, c) in {1: (0.80, 0.70, 0.60), 2: (0.82, 0.72, 0.62), 3: (0.84, 0.74, 0.64)}.items():
        s.file(f"seed_{seed}.json", {"methods": {"alpha": {"f1": a}, "beta": {"f1": b}, "gamma": {"f1": c}}})
    src = ("seed_1.json", "seed_2.json", "seed_3.json")
    return s.table(["方法", "F1"], [["alpha", V("0.82 ± 0.02", *src)], ["beta", V("0.72 ± 0.02", *src)], ["gamma", V("0.62 ± 0.02", *src)]])


def _percent_in_cell() -> Scenario:
    s = Scenario("percent_sign_in_cell_only").file("r.json", {"methods": {"alpha": {"acc": 0.8531}, "beta": {"acc": 0.9102}, "gamma": {"acc": 0.7744}}})
    p = "r.json#/methods/"
    return s.table(["方法", "准确率"], [["alpha", V("85.31%", p + "alpha/acc")], ["beta", V("91.02%", p + "beta/acc")], ["gamma", V("77.44%", p + "gamma/acc")]])


def _half_even() -> Scenario:
    """Python and NumPy print these with round-half-even. Reports generated by code really look like this."""
    s = Scenario("rounded_half_even_by_formatter").file("r.json", {"methods": {"alpha": {"err": 0.125}, "beta": {"err": 0.375}, "gamma": {"err": 0.625}, "delta": {"err": 0.875}}})
    p = "r.json#/methods/"
    return s.table(["方法", "误差"], [["alpha", V("0.12", p + "alpha/err")], ["beta", V("0.38", p + "beta/err")],
                                      ["gamma", V("0.62", p + "gamma/err")], ["delta", V("0.88", p + "delta/err")]])


def _latex_markup() -> Scenario:
    s = Scenario("latex_bold_and_math", report="paper.tex").file("r.json", {"methods": {"alpha": {"f1": 0.912}, "beta": {"f1": 0.854}, "gamma": {"f1": 0.731}}})
    rows = [("alpha", r"\textbf{0.912}", "0.912"), ("beta", "$0.854$", "0.854"), ("gamma", "0.731", "0.731")]
    s.lines = [r"\begin{tabular}{lc}", r"\toprule", r"Method & F1 \\", r"\midrule"]
    for name, shown, value in rows:
        s.lines.append(f"{name} & {shown} \\\\")
        s._case(V(value, f"r.json#/methods/{name}/f1"), len(s.lines), 1, name, "F1")
    s.lines += [r"\bottomrule", r"\end{tabular}", ""]
    return s


def _md_bold() -> Scenario:
    s = Scenario("markdown_bold_cells").file("r.json", {"methods": {"alpha": {"f1": 0.912}, "beta": {"f1": 0.854}, "gamma": {"f1": 0.731}}})
    p = "r.json#/methods/"
    return s.table(["方法", "F1"], [["alpha", V("**0.912**", p + "alpha/f1")], ["beta", V("0.854", p + "beta/f1")], ["gamma", V("0.731", p + "gamma/f1")]])


def _numeric_first_column() -> Scenario:
    s = Scenario("row_starts_with_case_number").file("r.json", {"cases": {"animal": {"gain": 0.21}, "human": {"gain": 0.34}, "vehicle": {"gain": 0.27}}})
    p = "r.json#/cases/"
    return s.table(["编号", "类别", "收益"], [["1", "animal", V("0.21", p + "animal/gain")], ["2", "human", V("0.34", p + "human/gain")],
                                              ["3", "vehicle", V("0.27", p + "vehicle/gain")]], label_cols=2)


def _yaml_config() -> Scenario:
    s = Scenario("source_is_yaml").file("config.yaml", "learning_rate: 0.0003\nbatch_size: 64\nweight_decay: 0.01\n")
    return s.table(["超参数", "取值"], [["learning_rate", V("0.0003", "config.yaml")], ["batch_size", V("64", "config.yaml")], ["weight_decay", V("0.01", "config.yaml")]])


def _log_only() -> Scenario:
    s = Scenario("source_is_a_log")
    for name, acc in (("alpha", 0.9123), ("beta", 0.8877), ("gamma", 0.8412)):
        s.file(f"logs/{name}.log", f"epoch 10 done\nfinal test_acc={acc}\n")
    return s.table(["方法", "测试准确率"], [[k, V(v, f"logs/{k}.log")] for k, v in (("alpha", "0.9123"), ("beta", "0.8877"), ("gamma", "0.8412"))])


def _notebook_output() -> Scenario:
    nb = {"cells": [{"cell_type": "code", "source": ["print(results)"], "metadata": {}, "execution_count": 1, "outputs": [
        {"output_type": "stream", "name": "stdout", "text": ["alpha 0.6123\n", "beta 0.7345\n", "gamma 0.8012\n"]}]}],
          "metadata": {}, "nbformat": 4, "nbformat_minor": 5}
    s = Scenario("source_is_notebook_output").file("analysis.ipynb", json.dumps(nb))
    return s.table(["方法", "得分"], [[k, V(v, "analysis.ipynb")] for k, v in (("alpha", "0.6123"), ("beta", "0.7345"), ("gamma", "0.8012"))])


def _summary_vs_raw() -> Scenario:
    """The summary agrees with the report; a raw run behind the summary does not. The row name is only in the path."""
    s = Scenario("summary_contradicts_raw_run").file("summary.json", {"methods": {"alpha": {"f1": 0.71}, "beta": {"f1": 0.83}, "gamma": {"f1": 0.65}}})
    for k, v in (("alpha", 0.71), ("beta", 0.79), ("gamma", 0.65)):
        s.file(f"raw/{k}/metrics.json", {"f1": v})
    p = "summary.json#/methods/"
    return s.table(["方法", "F1"], [["alpha", V("0.71", p + "alpha/f1", "raw/alpha/metrics.json#/f1")],
                                    ["beta", X("0.83", "汇总文件写 0.83，原始运行写 0.79", "raw/beta/metrics.json#/f1")],
                                    ["gamma", V("0.65", p + "gamma/f1", "raw/gamma/metrics.json#/f1")]])


def _stored_metric_wrong() -> Scenario:
    """beta's stored F1 does not follow from its counts: precision and recall are both 0.6, so F1 is 0.6, not 0.75."""
    s = Scenario("stored_metric_contradicts_counts").file("r.json", {"methods": {
        "alpha": {"tp": 80, "fp": 20, "fn": 20, "f1": 0.8}, "beta": {"tp": 60, "fp": 40, "fn": 40, "f1": 0.75}, "gamma": {"tp": 90, "fp": 10, "fn": 10, "f1": 0.9}}})
    p = "r.json#/methods/"
    return s.table(["方法", "F1"], [["alpha", V("0.80", p + "alpha/f1")], ["beta", X("0.75", "同一记录的计数给出 F1 = 0.60")],
                                    ["gamma", V("0.90", p + "gamma/f1")]])


def _failed_run() -> Scenario:
    why = "该记录 status 为 failed，只跑了 2/50 轮，不能作为最终结果"
    s = Scenario("value_from_a_failed_run").file("r.json", {"runs": [
        {"method": "alpha", "status": "completed", "epochs_done": 50, "f1": 0.81},
        {"method": "beta", "status": "failed", "epochs_done": 2, "f1": 0.52},
        {"method": "gamma", "status": "completed", "epochs_done": 50, "f1": 0.74}]})
    return s.table(["方法", "F1"], [["alpha", V("0.81", "r.json#/runs/0/f1")], ["beta", N("0.52", why)], ["gamma", V("0.74", "r.json#/runs/2/f1")]])


def _other_reviewer() -> Scenario:
    """Ratings by reviewer A; the only file holds reviewer B's. Same schema, and small integers coincide often."""
    s = Scenario("ratings_from_a_different_reviewer").file("reviews/reviewer_B.csv",
        "item,style,content\nP01,4,3\nP02,5,2\nP03,3,4\nP04,2,5\nP05,4,4\n")
    why = "报告是评审人 A 的评分，目录里只有评审人 B 的文件"
    s.lines += ["评审人 A 的评分：", ""]
    return s.table(["条目", "风格", "内容"], [
        ["P01", N("4", why), N("3", why)], ["P02", N("5", why), N("3", why)], ["P03", N("3", why), N("4", why)],
        ["P04", N("4", why), N("5", why)], ["P05", N("2", why), N("4", why)]])


def _run_pipeline(root: Path) -> dict[str, Any]:
    """Run matching on the run-folder convention: labels name the run each row belongs to."""
    base_project(root)
    add_eval(root, 25, 1, (20, 10, 10), partial=True)
    counts = {(10, 1): (30, 20, 25), (10, 2): (40, 15, 15), (50, 1): (50, 10, 10), (50, 2): (48, 12, 12)}
    lines = ["| 训练比例 | 轮次 | Precision | Recall | F1 |", "|---|---:|---:|---:|---:|"]
    cases: list[dict[str, Any]] = []
    tag = "run_folders"

    def row(frac: int, epoch: int, values: dict[str, str], truth: dict[str, tuple[str, str]], run: str | None, source: str | None) -> None:
        lines.append(f"| {frac}% | {epoch} | {values['precision']} | {values['recall']} | {values['f1']} |")
        for name in ("precision", "recall", "f1"):
            status, why = truth.get(name, (VERIFIED, ""))
            cases.append({"id": f"{tag}/{frac}%/{epoch}/{name}", "tag": tag, "report": "report.md", "line": len(lines), "kind": "metric",
                          "metric": name, "value": values[name], "truth": status, "basis": why, "run": run,
                          "sources": [{"path": source, "pointer": None}] if source else []})

    def shown(key: tuple[int, int]) -> dict[str, str]:
        m = metrics(*counts[key])
        return {k: pct(m[k]) for k in ("precision", "recall", "f1")}

    row(10, 1, shown((10, 1)), {}, "eval_010_epoch_1", "eval_010_epoch_1/metrics.json")
    wrong = {**shown((10, 2)), "f1": "99.00%"}
    row(10, 2, wrong, {"f1": (CONFLICTING, "metrics.json 中 F1 不是 99.00%")}, "eval_010_epoch_2", "eval_010_epoch_2/metrics.json")
    row(50, 1, shown((50, 1)), {}, "eval_050_epoch_1", "eval_050_epoch_1/metrics.json")
    row(50, 2, shown((50, 2)), {}, "eval_050_epoch_2", "eval_050_epoch_2/metrics.json")
    partial = {k: pct(v) for k, v in metrics(20, 10, 10).items() if k in ("precision", "recall", "f1")}
    why = "只有 metrics.partial.json，评估没有完成"
    row(25, 1, partial, {k: (INSUFFICIENT, why) for k in partial}, "eval_025_epoch_1", None)
    missing = {"precision": "70.00%", "recall": "70.00%", "f1": "70.00%"}
    why = "目录里没有这个比例的运行"
    row(75, 1, missing, {k: (INSUFFICIENT, why) for k in missing}, None, None)
    _w(root / "report.md", "\n".join(lines) + "\n")
    return {"name": tag, "project": str(root), "reports": ["report.md"], "origin": "synthetic", "split": "dev",
            "exhaustive": True, "cases": cases}


SCENARIOS = [_clean_nested, _csv_only, _unknown_label_key, _one_wrong, _row_swap, _wrong_split, _swapped_columns, _no_results,
             _coincidence, _rerun_one_row, _old_run_is_different, _mean_std, _percent_in_cell, _half_even, _latex_markup, _md_bold,
             _numeric_first_column, _yaml_config, _log_only, _notebook_output, _summary_vs_raw, _stored_metric_wrong, _failed_run,
             _other_reviewer]


def build(root: Path) -> list[dict[str, Any]]:
    """Write every scenario under root and return its labels. These scenarios guided the 0.3.0 fixes, so they count as dev, not held out."""
    out = []
    for make in SCENARIOS:
        s = make()
        folder = root / s.name
        for rel, data in s.files.items():
            _w(folder / rel, data)
        _w(folder / s.report, "\n".join(s.lines) + "\n")
        out.append({"name": s.name, "project": str(folder), "reports": [s.report], "origin": "synthetic", "split": "dev",
                    "exhaustive": True, "cases": s.cases})
    out.append(_run_pipeline(root / "run_folders"))
    return out
