"""Generic table cells: column mapping, label gate, conditions, units, derived columns (synthetic data)."""

from __future__ import annotations

import json
from pathlib import Path

from researchbridge import mutation, report as rpt
from researchbridge.claims import extract
from researchbridge.ingest import ingest
from researchbridge.model import CONFLICTING, INSUFFICIENT, VERIFIED
from researchbridge.resolve import discover_runs
from researchbridge.verify import run_checks

from .fixtures import _w


def table(headers: list[str], rows: list[list[object]]) -> str:
    lines = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    lines += ["| " + " | ".join(str(x) for x in r) + " |" for r in rows]
    return "\n".join(lines) + "\n"


def check(root: Path, name: str = "report.md"):
    files = ingest(root)
    claims, _ = extract(files, [name])
    return claims, run_checks(files, discover_runs(files), claims, {}, root)


def status_of(checker, row: str, column: str) -> str:
    for f in checker.findings:
        if f.check == "table_value" and f"“{row}”·“{column}”" in f.facts[0]:
            return f.status
    raise AssertionError(f"没有 {row} / {column} 的结果：{[f.facts[0] for f in checker.findings if f.check == 'table_value']}")


def signals_project(tmp_path: Path, first: str = "0.1234") -> Path:
    """Single-word row labels whose records sit under several descriptive path words."""
    _w(tmp_path / "out" / "signals.json", {"signals": [
        {"signal": "edge", "raw_test_correlation": {"spearman": 0.12341}},
        {"signal": "entropy", "raw_test_correlation": {"spearman": -0.45678}},
        {"signal": "margin", "raw_test_correlation": {"spearman": 0.33333}},
    ]})
    _w(tmp_path / "report.md", table(["信号", "相关性"], [["edge", first], ["entropy", "-0.4568"], ["margin", "0.3333"]]))
    return tmp_path


def test_single_word_row_survives_descriptive_path_words(tmp_path: Path) -> None:
    _, ch = check(signals_project(tmp_path))
    for row in ("edge", "entropy", "margin"):
        assert status_of(ch, row, "相关性") == VERIFIED


def test_wrong_cell_in_a_mapped_column_is_a_conflict(tmp_path: Path) -> None:
    _, ch = check(signals_project(tmp_path, first="0.1299"))
    assert status_of(ch, "edge", "相关性") == CONFLICTING
    assert status_of(ch, "margin", "相关性") == VERIFIED


def test_value_found_only_under_another_label_is_not_evidence(tmp_path: Path) -> None:
    _w(tmp_path / "out" / "other.json", {"records": [{"name": "alpha", "score": 0.777}, {"name": "beta", "score": 0.888}]})
    _w(tmp_path / "report.md", table(["方法", "得分"], [["gamma", "0.777"], ["delta", "0.888"]]))
    _, ch = check(tmp_path)
    assert status_of(ch, "gamma", "得分") == INSUFFICIENT
    assert status_of(ch, "delta", "得分") == INSUFFICIENT


def test_one_row_cannot_establish_a_column_mapping(tmp_path: Path) -> None:
    _w(tmp_path / "out" / "r.json", {"methods": {"alpha": {"score": 0.777}}})
    _w(tmp_path / "report.md", table(["方法", "得分"], [["alpha", "0.777"]]))
    _, ch = check(tmp_path)
    assert status_of(ch, "alpha", "得分") == INSUFFICIENT


def test_aggregate_is_not_outvoted_by_seeds_that_round_the_same(tmp_path: Path) -> None:
    """Per-seed records may match some rows by rounding; only the ensemble matches them all."""
    pred = {
        "image": {"17": {"rho": 0.6601}, "42": {"rho": 0.6702}, "ensemble": {"rho": 0.6635}},
        "feature": {"17": {"rho": 0.7021}, "42": {"rho": 0.6950}, "ensemble": {"rho": 0.7024}},
        "attention": {"17": {"rho": 0.3849}, "42": {"rho": 0.3700}, "ensemble": {"rho": 0.3848}},
        "combined": {"17": {"rho": 0.7218}, "42": {"rho": 0.7100}, "ensemble": {"rho": 0.7222}},
    }
    _w(tmp_path / "out" / "summary.json", {"prediction": pred})
    _w(tmp_path / "report.md", table(["输入", "相关"], [["image", "0.664"], ["feature", "0.702"],
                                                       ["attention", "0.385"], ["combined", "0.722"]]))
    _, ch = check(tmp_path)
    maps = list(ch.col_maps.values())
    assert maps and "ensemble" in maps[0]["template"]
    assert status_of(ch, "image", "相关") == VERIFIED
    assert status_of(ch, "combined", "相关") == VERIFIED


def test_series_does_not_tie_with_a_single_valued_field(tmp_path: Path) -> None:
    """A per-epoch history holds every epoch, so it matches any epoch number by construction."""
    train = {m: {"selected_epoch": e, "history": [{"epoch": i} for i in range(1, 90)]}
             for m, e in (("image", 80), ("feature", 34), ("combined", 57))}
    _w(tmp_path / "out" / "r.json", {"training": train})
    _w(tmp_path / "report.md", table(["输入", "选中轮次"], [["image", 80], ["feature", 34], ["combined", 57]]))
    _, ch = check(tmp_path)
    assert all(status_of(ch, r, "选中轮次") == VERIFIED for r in ("image", "feature", "combined"))
    assert list(ch.col_maps.values())[0]["template"].endswith("selected_epoch")


def budget_project(tmp_path: Path, b2: str = "0.62") -> Path:
    rows = []
    for method, by_budget in (("B1", {0.25: 0.41, 0.5: 0.51, 0.75: 0.71}), ("B2", {0.25: 0.42, 0.5: 0.62, 0.75: 0.72}),
                              ("B3", {0.25: 0.43, 0.5: 0.53, 0.75: 0.73})):
        rows += [{"method": method, "budget": b, "gain": v} for b, v in by_budget.items()]
    _w(tmp_path / "out" / "evaluation.json", {"rows": rows})
    _w(tmp_path / "report.md", table(["方法", "增益"], [["B1", "0.51"], ["B2", b2], ["B3", "0.53"]]))
    return tmp_path


def test_condition_is_inferred_and_named(tmp_path: Path) -> None:
    _, ch = check(budget_project(tmp_path))
    m = list(ch.col_maps.values())[0]
    assert m["condition"] == {"budget": "0.5"}
    assert status_of(ch, "B1", "增益") == VERIFIED
    f = next(f for f in ch.findings if f.check == "table_value")
    assert any("budget=0.5" in x for x in f.facts)


def test_value_from_another_condition_is_a_conflict(tmp_path: Path) -> None:
    """0.42 is B2 at budget 0.25; the rest of the column is budget 0.5, so this is an error, not a match."""
    _, ch = check(budget_project(tmp_path, b2="0.42"))
    assert status_of(ch, "B2", "增益") == CONFLICTING


def test_millisecond_header_over_seconds_in_the_file(tmp_path: Path) -> None:
    _w(tmp_path / "bench.json", {"modes": [{"mode": "fp32", "render_seconds": 0.012655},
                                           {"mode": "compile", "render_seconds": 0.01232}]})
    _w(tmp_path / "report.md", table(["模式", "渲染毫秒"], [["fp32", "12.66"], ["compile", "12.32"]]))
    _, ch = check(tmp_path)
    assert status_of(ch, "fp32", "渲染毫秒") == VERIFIED
    assert status_of(ch, "compile", "渲染毫秒") == VERIFIED


def test_percent_header_over_percent_values_in_the_file(tmp_path: Path) -> None:
    _w(tmp_path / "r.json", {"methods": {"alpha": {"gain": 65.32}, "beta": {"gain": 43.47}}})
    _w(tmp_path / "report.md", table(["方法", "增益%"], [["alpha", "65.32"], ["beta", "43.47"]]))
    _, ch = check(tmp_path)
    assert status_of(ch, "alpha", "增益%") == VERIFIED


def test_names_with_inner_capitals_stay_one_word(tmp_path: Path) -> None:
    _w(tmp_path / "r.json", {"backbones": {"stytr2": {"mae": 0.111}, "adain": {"mae": 0.222}}})
    _w(tmp_path / "report.md", table(["模型", "误差"], [["StyTr2", "0.111"], ["AdaIN", "0.222"]]))
    _, ch = check(tmp_path)
    assert status_of(ch, "StyTr2", "误差") == VERIFIED


def derived_project(tmp_path: Path, random_delta: str = "-21.86") -> Path:
    gains = {"uniform": 0.653233, "random": 0.434662, "edge": 0.230500, "learned": 0.534900}
    _w(tmp_path / "r.json", {"methods": {k: {"gain": v} for k, v in gains.items()}})
    _w(tmp_path / "report.md", table(["方法", "增益%", "相对uniform差（百分点）"], [
        ["uniform", "65.32", "+0.00"], ["random", "43.47", random_delta],
        ["edge", "23.05", "-42.27"], ["learned", "53.49", "-11.83"]]))
    return tmp_path


def test_derived_column_is_recomputed_from_stored_values(tmp_path: Path) -> None:
    """-21.86 only holds at full precision: the rounded report values would give -21.85."""
    _, ch = check(derived_project(tmp_path))
    assert status_of(ch, "random", "相对uniform差（百分点）") == VERIFIED
    assert status_of(ch, "uniform", "相对uniform差（百分点）") == VERIFIED


def test_wrong_derived_cell_is_a_conflict(tmp_path: Path) -> None:
    _, ch = check(derived_project(tmp_path, random_delta="-25.00"))
    assert status_of(ch, "random", "相对uniform差（百分点）") == CONFLICTING
    assert status_of(ch, "edge", "相对uniform差（百分点）") == VERIFIED


def test_latex_table_with_groups_and_scaled_column(tmp_path: Path) -> None:
    _w(tmp_path / "r.json", {"netx": {"methods": {"alpha": {"risk": 0.0123}, "beta": {"risk": 0.0456}}},
                             "nety": {"methods": {"alpha": {"risk": 0.0789}, "beta": {"risk": 0.0321}}}})
    _w(tmp_path / "paper.tex", "\n".join([
        r"\begin{tabular}{lcc}", r"\toprule",
        r" & \multicolumn{1}{c}{NetX} & \multicolumn{1}{c}{NetY} \\", r"Method & $10^3$ R & $10^3$ R \\", r"\midrule",
        r"alpha & 12.3 & 78.9 \\", r"beta & 45.6 & 32.1 \\", r"\bottomrule", r"\end{tabular}", ""]))
    claims, ch = check(tmp_path, "paper.tex")
    assert len([c for c in claims if c.kind == "table_value"]) == 4
    found = [f for f in ch.findings if f.check == "table_value"]
    assert found and all(f.status == VERIFIED for f in found)


def test_whole_column_swap_is_a_documented_limit(tmp_path: Path) -> None:
    """The mapping is inferred from values, so it follows a swap. Reading the header is out of scope for rules."""
    _w(tmp_path / "r.json", {"methods": {"alpha": {"precision": 0.91, "recall": 0.72},
                                         "beta": {"precision": 0.83, "recall": 0.64}}})
    _w(tmp_path / "report.md", table(["方法", "precision", "recall"], [["alpha", "0.72", "0.91"], ["beta", "0.64", "0.83"]]))
    _, ch = check(tmp_path)
    assert status_of(ch, "alpha", "precision") == VERIFIED  # if this ever fails, update the limit in the report text
    rep = rpt.build(tmp_path, ingest(tmp_path), {}, [], [], [], [], {}, ["report.md"])
    assert "两列整体互换" in rpt.render_md(rep)


def test_unlocated_cells_roll_up_to_one_line_per_table(tmp_path: Path) -> None:
    _w(tmp_path / "report.md", table(["参数", "默认值", "上限"], [["grid", 24, 48], ["depth", 3, 6], ["width", 64, 128]]))
    files = ingest(tmp_path)
    claims, unext = extract(files, ["report.md"])
    ch = run_checks(files, {}, claims, {}, tmp_path)
    md = rpt.render_md(rpt.build(tmp_path, files, {}, claims, unext, ch.findings, ch.tools, {}, ["report.md"]))
    assert md.count("6 格") == 1
    assert md.count("table_value") == 0  # no per-cell finding blocks; the JSON report keeps them
    data = json.loads(json.dumps(rpt.build(tmp_path, files, {}, claims, unext, ch.findings, ch.tools, {}, ["report.md"])))
    assert sum(f["check"] == "table_value" for f in data["findings"]) == 6


def test_mutation_harness_finds_no_escapes_on_a_clean_project(tmp_path: Path) -> None:
    project = derived_project(budget_project(signals_project(tmp_path)))
    _w(project / "report.md", (project / "report.md").read_text(encoding="utf-8") + "\n"
       + table(["信号", "相关性"], [["edge", "0.1234"], ["entropy", "-0.4568"], ["margin", "0.3333"]]))
    before = sorted((p.relative_to(project), p.read_bytes()) for p in project.rglob("*") if p.is_file())
    r = mutation.run(project)
    assert r["injected"] > 0
    assert r["escapes"] == 0, r["escape_details"]
    assert sorted((p.relative_to(project), p.read_bytes()) for p in project.rglob("*") if p.is_file()) == before


def test_two_copies_of_a_result_that_differ_are_a_conflict(tmp_path: Path) -> None:
    """Results stored as JSON and CSV. The report matches the JSON, but the CSV says otherwise for one row."""
    methods = {"alpha": 0.111, "beta": 0.222, "gamma": 0.333, "delta": 0.444}
    _w(tmp_path / "out" / "summary.json", {"methods": {k: {"lpips": v} for k, v in methods.items()}})
    _w(tmp_path / "out" / "main.csv", "method,lpips\nalpha,0.111\nbeta,0.222\ngamma,0.399\ndelta,0.444\n")
    _w(tmp_path / "report.md", table(["方法", "感知距离"], [[k, f"{v:.3f}"] for k, v in methods.items()]))
    _, ch = check(tmp_path)
    assert status_of(ch, "gamma", "感知距离") == CONFLICTING
    assert status_of(ch, "alpha", "感知距离") == VERIFIED


def test_similar_columns_are_not_treated_as_copies(tmp_path: Path) -> None:
    """Conditional and unconditional gain coincide on two rows only: different quantities, not a disagreement."""
    methods = {"alpha": (0.25, 0.25), "beta": (0.48, 0.48), "gamma": (0.27, 0.62), "delta": (0.42, 0.60)}
    _w(tmp_path / "r.json", {"methods": {k: {"gain": a, "conditional_gain": b} for k, (a, b) in methods.items()}})
    _w(tmp_path / "report.md", table(["方法", "收益"], [[k, f"{a:.2f}"] for k, (a, _) in methods.items()]))
    _, ch = check(tmp_path)
    assert all(status_of(ch, k, "收益") == VERIFIED for k in methods)


def test_a_minority_of_rows_cannot_map_a_column(tmp_path: Path) -> None:
    _w(tmp_path / "r.json", {"methods": {"alpha": {"score": 0.111}, "beta": {"score": 0.222}}})
    _w(tmp_path / "report.md", table(["方法", "得分"], [["alpha", "0.111"], ["beta", "0.222"], ["gamma", "0.5"], ["delta", "0.6"],
                                                        ["epsilon", "0.7"]]))
    _, ch = check(tmp_path)
    assert not ch.col_maps
    assert status_of(ch, "alpha", "得分") == INSUFFICIENT


def test_zeros_do_not_establish_a_mapping(tmp_path: Path) -> None:
    _w(tmp_path / "r.json", {"methods": {"alpha": {"delta": 0.0, "gain": 0.61}, "beta": {"delta": 0.0, "gain": 0.72}}})
    _w(tmp_path / "report.md", table(["方法", "差值"], [["alpha", "0.00"], ["beta", "0.00"]]))
    _, ch = check(tmp_path)
    assert not ch.col_maps
