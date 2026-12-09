"""Generic table cells: column mapping, label gate, conditions, units, derived columns (synthetic data)."""

from __future__ import annotations

import json
from pathlib import Path

from researchbridge import locate, mutation, report as rpt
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


def test_swap_of_columns_outside_the_vocabulary_is_a_documented_limit(tmp_path: Path) -> None:
    """The mapping follows the values and the vocabulary knows neither name, so nothing can catch this."""
    _w(tmp_path / "r.json", {"methods": {"alpha": {"style_gain": 0.91, "content_cost": 0.72},
                                         "beta": {"style_gain": 0.83, "content_cost": 0.64}}})
    _w(tmp_path / "report.md", table(["方法", "风格增益", "内容代价"], [["alpha", "0.72", "0.91"], ["beta", "0.64", "0.83"]]))
    _, ch = check(tmp_path)
    assert status_of(ch, "alpha", "风格增益") == VERIFIED  # if this ever fails, update the limit in the report text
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


# ---------------------------------------------------------------- false matches found on held-out data


def test_integer_cell_needs_an_exact_match(tmp_path: Path) -> None:
    """3.37 rounds to 3, but a rating of 3 is not evidence of a ratio of 3.37."""
    _w(tmp_path / "r.json", {"pairs": {"alpha": {"ratio": 3.37}, "beta": {"ratio": 4.21}, "gamma": {"ratio": 2.18}}})
    _w(tmp_path / "report.md", table(["条目", "评分"], [["alpha", 3], ["beta", 4], ["gamma", 2]]))
    _, ch = check(tmp_path)
    assert not ch.col_maps
    assert status_of(ch, "alpha", "评分") == INSUFFICIENT


def test_rating_sheet_with_a_shared_row_prefix(tmp_path: Path) -> None:
    """Every row shares "P01", other reviewers' sheets share the schema, and noisy ratios sit nearby."""
    head = "item,style,content\n"
    mine = "".join(f"P01-c{i},{s},{c}\n" for i, (s, c) in enumerate(((4, 3), (5, 2), (3, 4), (2, 5), (4, 4), (1, 3)), 1))
    other = "".join(f"P01-c{i},{s},{c}\n" for i, (s, c) in enumerate(((2, 5), (1, 3), (5, 1), (4, 2), (3, 2), (5, 4)), 1))
    _w(tmp_path / "reviews" / "mine.csv", head + mine)
    _w(tmp_path / "reviews" / "other.csv", head + other)
    _w(tmp_path / "diag.json", {f"P01-c{i}": {"seam": v} for i, v in enumerate((4.2, 5.1, 3.3, 2.4, 4.4, 1.2), 1)})
    rows = [[f"P01-c{i}", s, c] for i, (s, c) in enumerate(((4, 3), (5, 2), (3, 4), (2, 5), (4, 4), (1, 3)), 1)]
    _w(tmp_path / "report.md", table(["条目", "风格", "内容"], rows))
    _, ch = check(tmp_path)
    assert {f.status for f in ch.findings if f.check == "table_value"} == {VERIFIED}
    assert all(m["path"] == "reviews/mine.csv" for m in ch.col_maps.values())


def test_half_of_the_rows_can_map_a_column(tmp_path: Path) -> None:
    """Two rows swapped out of four: the wrong cells must show up, and the right ones must still verify."""
    _w(tmp_path / "r.json", {"methods": {"alpha": {"f1": 0.71}, "beta": {"f1": 0.83}, "gamma": {"f1": 0.65}, "delta": {"f1": 0.77}}})
    _w(tmp_path / "report.md", table(["方法", "F1"], [["alpha", "0.83"], ["beta", "0.71"], ["gamma", "0.65"], ["delta", "0.77"]]))
    _, ch = check(tmp_path)
    assert status_of(ch, "alpha", "F1") == CONFLICTING
    assert status_of(ch, "gamma", "F1") == VERIFIED


# ---------------------------------------------------------------- cell parsing


def test_numbered_rows_keep_their_number_in_the_label(tmp_path: Path) -> None:
    _w(tmp_path / "r.json", {"cases": {"animal": {"gain": 0.21}, "human": {"gain": 0.34}}})
    _w(tmp_path / "report.md", table(["编号", "类别", "收益"], [["1", "animal", "0.21"], ["2", "human", "0.34"]]))
    claims, ch = check(tmp_path)
    assert {c.context["row"] for c in claims} == {"1 animal", "2 human"}
    assert status_of(ch, "1 animal", "收益") == VERIFIED


def test_bold_cell_is_a_number_not_part_of_the_row_name(tmp_path: Path) -> None:
    _w(tmp_path / "r.json", {"methods": {"alpha": {"f1": 0.912}, "beta": {"f1": 0.854}}})
    _w(tmp_path / "report.md", table(["方法", "F1"], [["alpha", "**0.912**"], ["beta", "0.854"]]))
    claims, ch = check(tmp_path)
    assert {c.context["row"] for c in claims} == {"alpha", "beta"}
    assert status_of(ch, "alpha", "F1") == VERIFIED


def test_percent_in_the_cell_counts_as_percent(tmp_path: Path) -> None:
    _w(tmp_path / "r.json", {"methods": {"alpha": {"acc": 0.8531}, "beta": {"acc": 0.9102}}})
    _w(tmp_path / "report.md", table(["方法", "准确率"], [["alpha", "85.31%"], ["beta", "91.02%"]]))
    _, ch = check(tmp_path)
    assert status_of(ch, "alpha", "准确率") == VERIFIED


def test_latex_claim_cites_the_line_of_its_own_row(tmp_path: Path) -> None:
    """Rule lines before the first data row used to shift its location by one."""
    _w(tmp_path / "r.json", {"methods": {"alpha": {"f1": 0.912}, "beta": {"f1": 0.854}}})
    lines = [r"\begin{tabular}{lc}", r"\toprule", r"Method & F1 \\", r"\midrule", r"alpha & 0.912 \\", r"beta & 0.854 \\", r"\end{tabular}", ""]
    _w(tmp_path / "paper.tex", "\n".join(lines))
    claims, _ = check(tmp_path, "paper.tex")
    assert {c.context["row"]: c.locator.line for c in claims} == {"alpha": 5, "beta": 6}


def test_formatter_rounding_ties_are_not_conflicts(tmp_path: Path) -> None:
    _w(tmp_path / "r.json", {"methods": {"alpha": {"err": 0.125}, "beta": {"err": 0.375}, "gamma": {"err": 0.625}}})
    _w(tmp_path / "report.md", table(["方法", "误差"], [["alpha", f"{0.125:.2f}"], ["beta", f"{0.375:.2f}"], ["gamma", f"{0.625:.2f}"]]))
    _, ch = check(tmp_path)
    assert {f.status for f in ch.findings if f.check == "table_value"} == {VERIFIED}


# ---------------------------------------------------------------- means nothing stores


def seeds_project(tmp_path: Path, beta: str = "0.72 ± 0.02") -> Path:
    for seed, (a, b, c) in {1: (0.80, 0.70, 0.60), 2: (0.82, 0.72, 0.62), 3: (0.84, 0.74, 0.64)}.items():
        _w(tmp_path / f"seed_{seed}.json", {"methods": {"alpha": {"f1": a}, "beta": {"f1": b}, "gamma": {"f1": c}}})
    _w(tmp_path / "report.md", table(["方法", "F1"], [["alpha", "0.82 ± 0.02"], ["beta", beta], ["gamma", "0.62 ± 0.02"]]))
    return tmp_path


def test_mean_and_spread_are_recomputed_from_the_seeds(tmp_path: Path) -> None:
    _, ch = check(seeds_project(tmp_path))
    assert status_of(ch, "beta", "F1") == VERIFIED


def test_wrong_mean_is_a_conflict(tmp_path: Path) -> None:
    _, ch = check(seeds_project(tmp_path, beta="0.75 ± 0.02"))
    assert status_of(ch, "beta", "F1") == CONFLICTING


def test_right_mean_with_a_wrong_spread_is_a_conflict(tmp_path: Path) -> None:
    _, ch = check(seeds_project(tmp_path, beta="0.72 ± 0.09"))
    assert status_of(ch, "beta", "F1") == CONFLICTING


def printed_log(path: Path, blocks: list[dict[str, float]]) -> None:
    """A run log that prints one pandas table per seed, model names right-aligned in the first column."""
    lines = ["=" * 60, "Dataset: demo", "=" * 60, "  samples=1000, features=10, classes=2"]
    for block in blocks:
        lines.append(f"{'model':>12}  {'time':>8}  {'f1_macro':>8}")
        lines += [f"{name:>12}  {12.5:>8.4f}  {v:>8.6f}" for name, v in block.items()]
    _w(path, "\n".join(lines) + "\n")


def mixed_names_project(tmp_path: Path, plain: str = "0.70 ± 0.01") -> Path:
    """Each seed's block lists MLP, MLP-TwoStage and MVT-MLP; the report calls the first one "Plain MLP"."""
    printed_log(tmp_path / "results" / "run.log", [{"MLP": a, "MLP-TwoStage": b, "MVT-MLP": c} for a, b, c in
                                                   ((0.70, 0.75, 0.80), (0.71, 0.76, 0.82), (0.69, 0.74, 0.78))])
    _w(tmp_path / "report.md", table(["模型", "F1 (mean ± std)"],
                                     [["MLP-TwoStage", "0.75 ± 0.01"], ["MVT-MLP", "0.80 ± 0.02"], ["Plain MLP", plain]]))
    return tmp_path


def test_a_mean_uses_only_its_own_rows_records(tmp_path: Path) -> None:
    """"Plain MLP" names MLP, MLP-TwoStage and MVT-MLP by one word each. Averaging all nine records gave 0.75, a false
    conflict (WebLogin_Anomaly_Detection). Only MLP adds no word the row lacks."""
    _, ch = check(mixed_names_project(tmp_path))
    assert status_of(ch, "Plain MLP", "F1 (mean ± std)") == VERIFIED
    f = next(f for f in ch.findings if "“Plain MLP”" in f.facts[0])
    assert "3 条记录的均值" in f.facts[2]


def test_a_wrong_mean_with_mixed_names_is_still_a_conflict(tmp_path: Path) -> None:
    _, ch = check(mixed_names_project(tmp_path, plain="0.73 ± 0.01"))
    assert status_of(ch, "Plain MLP", "F1 (mean ± std)") == CONFLICTING


def test_a_row_that_names_several_records_equally_has_no_mean(tmp_path: Path) -> None:
    """"Net" fits Net-A and Net-B equally and both add a word: which one is meant is unknown, so no conflict."""
    printed_log(tmp_path / "results" / "run.log", [{"Net-A": a, "Net-B": b, "Tree": c} for a, b, c in
                                                   ((0.60, 0.70, 0.80), (0.62, 0.72, 0.82), (0.64, 0.74, 0.84))])
    _w(tmp_path / "report.md", table(["模型", "F1 (mean ± std)"],
                                     [["Net-A", "0.62 ± 0.02"], ["Tree", "0.82 ± 0.02"], ["Net", "0.99 ± 0.02"]]))
    _, ch = check(tmp_path)
    assert status_of(ch, "Net-A", "F1 (mean ± std)") == VERIFIED
    assert status_of(ch, "Net", "F1 (mean ± std)") != CONFLICTING


def summary_log(path: Path, rows: dict[str, tuple[float, float]]) -> None:
    """The summary pandas prints with its default index: a position, the dataset, the model, mean and std."""
    lines = ["Full results: results/summary.csv", "=" * 60, f"{'dataset':>9} {'model':>8} {'mean':>7} {'std':>7}"]
    lines += [f"{i:<2} {'demo':>6} {name:>8} {m:>7.4f} {s:>7.4f}" for i, (name, (m, s)) in enumerate(rows.items())]
    _w(path, "\n".join(lines) + "\n")


def test_a_pandas_index_is_not_part_of_the_row_name(tmp_path: Path) -> None:
    """"0  demo  alpha  0.8013  0.0210": the 0 is the row's position. Read as a name it hid every row (WebLogin)."""
    summary_log(tmp_path / "run.log", {"alpha": (0.8013, 0.0210), "beta": (0.7244, 0.0102), "gamma": (0.6512, 0.0331)})
    _w(tmp_path / "report.md", table(["模型", "F1 (mean ± std)"],
                                     [["alpha", "0.8013 ± 0.0210"], ["beta", "0.7244 ± 0.0102"], ["gamma", "0.6512 ± 0.0399"]]))
    _, ch = check(tmp_path)
    assert status_of(ch, "alpha", "F1 (mean ± std)") == VERIFIED
    assert status_of(ch, "gamma", "F1 (mean ± std)") == CONFLICTING  # right mean, wrong spread


def test_a_numbered_row_that_fills_the_columns_keeps_its_number() -> None:
    """Only a line with one word more than the columns has an index in front of it."""
    assert locate._aligned_row("3  0.51  0.62", ["epoch", "loss", "acc"], False) is None
    assert locate._aligned_row("0  demo  alpha  0.80  0.02", ["dataset", "model", "mean", "std"], False) == \
        (["demo", "alpha"], {"mean": 0.80, "std": 0.02})


def test_common_model_abbreviations_name_the_same_row(tmp_path: Path) -> None:
    """Reports write XGBoost, Random Forest and LightGBM; code writes XGB, RF and LGBM."""
    _w(tmp_path / "r.json", {"models": {"XGB": {"f1": 0.912}, "RF": {"f1": 0.874}, "LGBM": {"f1": 0.903}, "LogReg": {"f1": 0.801}}})
    _w(tmp_path / "report.md", table(["模型", "F1"], [["XGBoost", "0.912"], ["Random Forest", "0.874"], ["LightGBM", "0.903"],
                                                      ["Logistic Regression", "0.801"]]))
    _, ch = check(tmp_path)
    assert {f.status for f in ch.findings if f.check == "table_value"} == {VERIFIED}
    assert locate.tokens("LR") == ["lr"]  # a learning rate as often as a model


def test_mean_is_not_tried_unless_the_report_says_it_is_one(tmp_path: Path) -> None:
    """Without ± or "mean", a value that happens to equal the average of some records is not evidence."""
    for seed, v in {1: 0.80, 2: 0.84}.items():
        _w(tmp_path / f"seed_{seed}.json", {"methods": {"alpha": {"f1": v}, "beta": {"f1": v - 0.1}}})
    _w(tmp_path / "report.md", table(["方法", "F1"], [["alpha", "0.82"], ["beta", "0.72"]]))
    _, ch = check(tmp_path)
    assert not ch.aggregates
    assert status_of(ch, "alpha", "F1") == INSUFFICIENT


# ---------------------------------------------------------------- free-text sources


def test_yaml_values_verify_a_config_table(tmp_path: Path) -> None:
    _w(tmp_path / "config.yaml", "learning_rate: 0.0003\nbatch_size: 64\nweight_decay: 0.01\n")
    _w(tmp_path / "report.md", table(["超参数", "取值"], [["learning_rate", "0.0003"], ["batch_size", "64"], ["weight_decay", "0.01"]]))
    _, ch = check(tmp_path)
    assert status_of(ch, "batch_size", "取值") == VERIFIED


def test_log_file_named_after_the_row(tmp_path: Path) -> None:
    for name, acc in (("alpha", 0.9123), ("beta", 0.8877)):
        _w(tmp_path / "logs" / f"{name}.log", f"epoch 10 done\nfinal test_acc={acc}\n")
    _w(tmp_path / "report.md", table(["方法", "测试准确率"], [["alpha", "0.9123"], ["beta", "0.9999"]]))
    _, ch = check(tmp_path)
    assert status_of(ch, "alpha", "测试准确率") == INSUFFICIENT  # one row cannot establish the column
    _w(tmp_path / "report.md", table(["方法", "测试准确率"], [["alpha", "0.9123"], ["beta", "0.8877"]]))
    _, ch = check(tmp_path)
    assert status_of(ch, "beta", "测试准确率") == VERIFIED
    f = next(f for f in ch.findings if f.check == "table_value" and "beta" in f.facts[0])
    assert any(e.locator.path == "logs/beta.log" and e.locator.line == 2 for e in f.evidence)


def pdf_project(tmp_path: Path, shown: str = "25.85") -> dict:
    """pypdf has no text writer, so the extracted pages are supplied the way ingest would produce them."""
    from researchbridge.ingest import Parsed
    from researchbridge.model import Artifact

    _w(tmp_path / "report.md", table(["方法", "收益"], [["Uniform", shown], ["ROI", "48.83"], ["Edge", "27.02"]]))
    files = ingest(tmp_path)
    page = "Table I\nUniform 25.85 [22.26, 29.41] 100.00\nROI 48.83 [43.13, 54.50] 100.00\nEdge 27.02 [24.00, 30.10] 43.23\n"
    files["paper.pdf"] = Parsed(Artifact("paper.pdf", "pdf", 9 * 1024 * 1024, "", "0" * 64, "parsed"), data=["unrelated", "", "", page])
    return files


def test_pdf_table_maps_by_position_and_cites_the_page(tmp_path: Path) -> None:
    files = pdf_project(tmp_path)
    claims, _ = extract(files, ["report.md"])
    ch = run_checks(files, {}, claims, {}, tmp_path)
    assert status_of(ch, "ROI", "收益") == VERIFIED
    f = next(f for f in ch.findings if f.check == "table_value" and "ROI" in f.facts[0])
    assert any(e.locator.path == "paper.pdf" and e.locator.page == 4 for e in f.evidence)


def test_wrong_number_against_a_pdf_table_is_a_conflict(tmp_path: Path) -> None:
    files = pdf_project(tmp_path, shown="28.35")
    claims, _ = extract(files, ["report.md"])
    ch = run_checks(files, {}, claims, {}, tmp_path)
    assert status_of(ch, "Uniform", "收益") == CONFLICTING


def test_project_tool_metadata_is_not_evidence(tmp_path: Path) -> None:
    _w(tmp_path / ".fieldnotes" / "project.json", {"methods": {"alpha": {"f1": 0.71}, "beta": {"f1": 0.83}}})
    _w(tmp_path / "report.md", table(["方法", "F1"], [["alpha", "0.71"], ["beta", "0.83"]]))
    _, ch = check(tmp_path)
    assert status_of(ch, "alpha", "F1") == INSUFFICIENT


# ---------------------------------------------------------------- what the record itself says


def test_value_from_a_failed_run_is_not_final(tmp_path: Path) -> None:
    _w(tmp_path / "r.json", {"runs": [{"method": "alpha", "status": "completed", "f1": 0.81}, {"method": "beta", "status": "failed", "f1": 0.52},
                                      {"method": "gamma", "status": "completed", "f1": 0.74}]})
    _w(tmp_path / "report.md", table(["方法", "F1"], [["alpha", "0.81"], ["beta", "0.52"], ["gamma", "0.74"]]))
    _, ch = check(tmp_path)
    assert status_of(ch, "beta", "F1") == INSUFFICIENT
    assert status_of(ch, "alpha", "F1") == VERIFIED


def test_stored_metric_must_follow_from_its_counts(tmp_path: Path) -> None:
    _w(tmp_path / "r.json", {"methods": {"alpha": {"tp": 80, "fp": 20, "fn": 20, "f1": 0.8}, "beta": {"tp": 60, "fp": 40, "fn": 40, "f1": 0.75},
                                         "gamma": {"tp": 90, "fp": 10, "fn": 10, "f1": 90.0}}})
    _w(tmp_path / "report.md", table(["方法", "F1"], [["alpha", "0.80"], ["beta", "0.75"]]))
    _, ch = check(tmp_path)
    assert status_of(ch, "beta", "F1") == CONFLICTING
    assert status_of(ch, "alpha", "F1") == VERIFIED


def test_summary_is_checked_against_per_row_raw_files(tmp_path: Path) -> None:
    _w(tmp_path / "summary.json", {"methods": {"alpha": {"f1": 0.71}, "beta": {"f1": 0.83}, "gamma": {"f1": 0.65}}})
    for k, v in (("alpha", 0.71), ("beta", 0.79), ("gamma", 0.65)):
        _w(tmp_path / "raw" / k / "metrics.json", {"f1": v})
    _w(tmp_path / "report.md", table(["方法", "F1"], [["alpha", "0.71"], ["beta", "0.83"], ["gamma", "0.65"]]))
    _, ch = check(tmp_path)
    assert status_of(ch, "beta", "F1") == CONFLICTING
    assert status_of(ch, "gamma", "F1") == VERIFIED


# ---------------------------------------------------------------- column header against the mapped location


def test_header_says_test_but_values_are_validation(tmp_path: Path) -> None:
    _w(tmp_path / "r.json", {"validation": {"alpha": {"f1": 0.84}, "beta": {"f1": 0.79}}, "test": {"alpha": {"f1": 0.77}, "beta": {"f1": 0.72}}})
    _w(tmp_path / "report.md", table(["方法", "测试集 F1"], [["alpha", "0.84"], ["beta", "0.79"]]))
    _, ch = check(tmp_path)
    assert status_of(ch, "alpha", "测试集 F1") == CONFLICTING


def test_precision_and_recall_columns_swapped(tmp_path: Path) -> None:
    _w(tmp_path / "r.json", {"methods": {"alpha": {"precision": 0.91, "recall": 0.72}, "beta": {"precision": 0.83, "recall": 0.64}}})
    _w(tmp_path / "report.md", table(["方法", "precision", "recall"], [["alpha", "0.72", "0.91"], ["beta", "0.64", "0.83"]]))
    _, ch = check(tmp_path)
    assert status_of(ch, "alpha", "precision") == CONFLICTING


def test_metric_column_found_in_a_hyperparameter_is_not_evidence(tmp_path: Path) -> None:
    _w(tmp_path / "c.json", {"train": {"momentum": 0.9}, "val": {"momentum": 0.85}})
    _w(tmp_path / "report.md", table(["划分", "准确率"], [["train", "0.90"], ["val", "0.85"]]))
    _, ch = check(tmp_path)
    assert status_of(ch, "train", "准确率") == INSUFFICIENT


def test_folder_names_do_not_count_as_the_split(tmp_path: Path) -> None:
    """A run folder called train_010 can hold test results."""
    _w(tmp_path / "train_010" / "metrics.json", {"methods": {"alpha": {"test_f1": 0.77}, "beta": {"test_f1": 0.72}}})
    _w(tmp_path / "report.md", table(["方法", "测试集 F1"], [["alpha", "0.77"], ["beta", "0.72"]]))
    _, ch = check(tmp_path)
    assert status_of(ch, "alpha", "测试集 F1") == VERIFIED


def test_unknown_words_can_never_cause_a_meaning_finding() -> None:
    from researchbridge.locate import meaning_mismatch

    assert meaning_mismatch("风格增益", "summary /methods/*/style_gain") is None
    assert meaning_mismatch("F1", "summary /methods/*/score") is None
    assert meaning_mismatch("风格增益", "summary /validation/*/gain") is None
    assert meaning_mismatch("校准后风险 MAE", "results /signals/*/calibrated_test_risk/mae") is None


def test_stored_mean_is_used_directly_and_its_spread_is_compared(tmp_path: Path) -> None:
    """A record with its own mean and std needs no recomputing, but the reported spread still has to match."""
    _w(tmp_path / "r.json", {"methods": {"alpha": {"f1": {"mean": 0.82, "std": 0.02}}, "beta": {"f1": {"mean": 0.72, "std": 0.03}}}})
    _w(tmp_path / "report.md", table(["方法", "F1"], [["alpha", "0.82 ± 0.02"], ["beta", "0.72 ± 0.09"]]))
    _, ch = check(tmp_path)
    assert status_of(ch, "alpha", "F1") == VERIFIED
    assert status_of(ch, "beta", "F1") == CONFLICTING


# ---------------------------------------------------------------- free text is weak evidence


def results_with_a_prose_copy(tmp_path: Path) -> Path:
    _w(tmp_path / "summary.json", {"methods": {"alpha": {"gain": 0.2585}, "beta": {"gain": 0.4883}, "gamma": {"gain": 0.6316}, "delta": {"gain": 0.2702}}})
    _w(tmp_path / "paper.txt", "alpha 25.85 gain\nbeta 48.83 gain\ngamma 63.16 gain\ndelta 70.31 gain\n"
                               "Overall alpha, beta, gamma and delta reached 70.31 and 0.31 in the follow-up.\n")
    _w(tmp_path / "report.md", table(["方法", "收益%"], [["alpha", "25.85"], ["beta", "48.83"], ["gamma", "63.16"], ["delta", "27.02"]]))
    return tmp_path


def test_free_text_never_contradicts_a_structured_result(tmp_path: Path) -> None:
    """paper.txt agrees on three rows and says 70.31 for delta. summary.json agrees with the report on all four."""
    _, ch = check(results_with_a_prose_copy(tmp_path))
    assert list(ch.col_maps.values())[0]["path"] == "summary.json"
    assert {f.status for f in ch.findings if f.check == "table_value"} == {VERIFIED}


def test_structured_source_wins_even_with_fewer_rows_than_text(tmp_path: Path) -> None:
    _w(tmp_path / "summary.json", {"methods": {"alpha": {"gain": 0.11}, "beta": {"gain": 0.22}, "gamma": {"gain": 0.39}}})
    _w(tmp_path / "paper.txt", "alpha 0.11\nbeta 0.22\ngamma 0.33\n")
    _w(tmp_path / "report.md", table(["方法", "收益"], [["alpha", "0.11"], ["beta", "0.22"], ["gamma", "0.33"]]))
    _, ch = check(tmp_path)
    assert list(ch.col_maps.values())[0]["path"] == "summary.json"
    assert status_of(ch, "gamma", "收益") == CONFLICTING


def test_a_sentence_about_many_rows_is_not_a_record_of_one(tmp_path: Path) -> None:
    _w(tmp_path / "notes.txt", "alpha and beta reached 0.71 and 0.83 respectively.\nalpha and beta reached 0.72 and 0.84 later.\n")
    _w(tmp_path / "report.md", table(["方法", "收益"], [["alpha", "0.71"], ["beta", "0.83"]]))
    _, ch = check(tmp_path)
    assert not ch.col_maps
    assert status_of(ch, "alpha", "收益") == INSUFFICIENT


def test_recomputing_a_derived_column_beats_a_free_text_copy(tmp_path: Path) -> None:
    gains = {"uniform": 0.653233, "random": 0.434662, "edge": 0.2305}
    _w(tmp_path / "r.json", {"methods": {k: {"gain": v} for k, v in gains.items()}})
    _w(tmp_path / "paper.txt", "random 43.47 -21.86\nedge 23.05 -42.27\nuniform 65.32 0.00\n")
    _w(tmp_path / "report.md", table(["方法", "增益%", "相对uniform差"], [["uniform", "65.32", "+0.00"], ["random", "43.47", "-21.86"], ["edge", "23.05", "-42.27"]]))
    _, ch = check(tmp_path)
    assert ch.derived
    assert status_of(ch, "random", "相对uniform差") == VERIFIED


def test_scattered_numbers_in_a_paper_do_not_verify_a_defaults_table(tmp_path: Path) -> None:
    """Each row name turns up on some line with a matching first number, but two of four rows is no table."""
    _w(tmp_path / "paper.txt", "images were resized so the max side is 256 pixels\nthe tv weight of 0.08 was kept fixed\nnothing about the others\n")
    _w(tmp_path / "report.md", table(["参数", "默认值"], [["max-side", "256"], ["grid", "24"], ["budget", "0.5"], ["tv-weight", "0.08"]]))
    _, ch = check(tmp_path)
    assert not ch.col_maps
    assert status_of(ch, "max-side", "默认值") == INSUFFICIENT


def test_row_name_after_the_number_does_not_count(tmp_path: Path) -> None:
    _w(tmp_path / "notes.txt", "0.71 was reached by alpha\n0.83 was reached by beta\n0.65 was reached by gamma\n")
    _w(tmp_path / "report.md", table(["方法", "收益"], [["alpha", "0.71"], ["beta", "0.83"], ["gamma", "0.65"]]))
    _, ch = check(tmp_path)
    assert status_of(ch, "alpha", "收益") == INSUFFICIENT


def test_file_name_words_do_not_make_every_line_about_another_row(tmp_path: Path) -> None:
    """"local" names the E-local row and also appears in the file name; the file still holds the Uniform row."""
    _w(tmp_path / "when_local_budgets.txt", "Uniform 25.85 100.00\nROI 48.83 100.00\nE-local 27.02 43.23\n")
    _w(tmp_path / "report.md", table(["方法", "收益"], [["Uniform", "25.85"], ["ROI", "48.83"], ["E-local", "27.02"]]))
    _, ch = check(tmp_path)
    assert status_of(ch, "Uniform", "收益") == VERIFIED
    assert status_of(ch, "E-local", "收益") == VERIFIED


def test_large_integers_can_show_a_second_record(tmp_path: Path) -> None:
    """Parameter counts stored twice under different names, disagreeing on one row: 1346 is no coincidence."""
    params = {"image": 1314, "feature": 1346, "attention": 1422, "combined": 1698}
    _w(tmp_path / "training.json", {"training": {k: {"parameters": v} for k, v in params.items()}})
    _w(tmp_path / "models.json", {"models": {k: {"n_params": (1999 if k == "feature" else v)} for k, v in params.items()}})
    _w(tmp_path / "report.md", table(["输入", "参数数"], [[k, v] for k, v in params.items()]))
    _, ch = check(tmp_path)
    assert status_of(ch, "feature", "参数数") == CONFLICTING
    assert status_of(ch, "image", "参数数") == VERIFIED


# ---------------------------------------------------------------- defects found by the second held-out run


def test_latex_header_on_the_same_line_as_begin_tabular(tmp_path: Path) -> None:
    _w(tmp_path / "r.json", {"methods": {"alpha": {"lpips": 0.912}, "beta": {"lpips": 0.854}}})
    _w(tmp_path / "paper.tex", "\n".join([
        r"\begin{table*}[t]\caption{x}\begin{tabular}{lr}\toprule Method & LPIPS\\\midrule", "", r"alpha & 0.912\\", "", r"beta & 0.854\\", "",
        r"\bottomrule\end{tabular}\end{table*}", ""]))
    claims, ch = check(tmp_path, "paper.tex")
    assert {c.context["row"]: (c.context["column"], c.locator.line) for c in claims} == {"alpha": ("LPIPS", 3), "beta": ("LPIPS", 5)}
    assert {f.status for f in ch.findings if f.check == "table_value"} == {VERIFIED}


def test_tabularx_and_a_width_argument_are_parsed(tmp_path: Path) -> None:
    _w(tmp_path / "paper.tex", "\n".join([r"\begin{tabularx}{\linewidth}{l>{\raggedleft}X}", r"\toprule", r"Method & F1\\", r"\midrule", r"alpha & 0.912\\",
                                          r"\end{tabularx}", ""]))
    claims, _ = check(tmp_path, "paper.tex")
    assert [(c.context["row"], c.locator.line) for c in claims] == [("alpha", 5)]


def compiled_paper(tmp_path: Path, shown: str = "0.71") -> dict:
    """The .tex holds a wrong number and the PDF built from it repeats that number."""
    from researchbridge.ingest import Parsed
    from researchbridge.model import Artifact

    _w(tmp_path / "paper" / "main.tex", "\n".join([r"\begin{tabular}{lr}", r"\toprule", r"Method & Gain\\", r"\midrule", f"alpha & {shown}\\\\",
                                                   r"beta & 0.83\\", r"gamma & 0.65\\", r"\bottomrule", r"\end{tabular}", ""]))
    files = ingest(tmp_path)
    page = f"alpha {shown}\nbeta 0.83\ngamma 0.65\n"
    files["output/pdf/paper.pdf"] = Parsed(Artifact("output/pdf/paper.pdf", "pdf", 1000, "", "0" * 64, "parsed"), data=[page])
    files["other/copy.pdf"] = Parsed(Artifact("other/copy.pdf", "pdf", 1000, "", "1" * 64, "parsed"), data=[page])
    return files


def test_latex_table_cannot_verify_against_a_pdf(tmp_path: Path) -> None:
    files = compiled_paper(tmp_path, shown="0.99")
    claims, _ = extract(files, ["paper/main.tex"])
    ch = run_checks(files, {}, claims, {}, tmp_path)
    assert not ch.col_maps
    assert status_of(ch, "alpha", "Gain") == INSUFFICIENT


def test_markdown_report_can_cite_a_paper_but_not_its_own_output(tmp_path: Path) -> None:
    from researchbridge.ingest import Parsed
    from researchbridge.model import Artifact

    rows = [["alpha", "0.71"], ["beta", "0.83"], ["gamma", "0.65"]]
    _w(tmp_path / "audit.md", table(["方法", "收益"], rows))
    page = "alpha 0.71\nbeta 0.83\ngamma 0.65\n"
    files = ingest(tmp_path)
    make = lambda p: Parsed(Artifact(p, "pdf", 1000, "", "0" * 64, "parsed"), data=[page])
    for path, expected in (("assets/original_paper.pdf", VERIFIED), ("audit.pdf", INSUFFICIENT), ("build/whatever.pdf", INSUFFICIENT)):
        scoped = {**files, path: make(path)}
        claims, _ = extract(scoped, ["audit.md"])
        ch = run_checks(scoped, {}, claims, {}, tmp_path)
        assert status_of(ch, "alpha", "收益") == expected, path


def test_verification_against_a_document_says_so(tmp_path: Path) -> None:
    from researchbridge.ingest import Parsed
    from researchbridge.model import Artifact

    _w(tmp_path / "audit.md", table(["方法", "收益"], [["alpha", "0.71"], ["beta", "0.83"]]))
    files = ingest(tmp_path)
    files["assets/paper.pdf"] = Parsed(Artifact("assets/paper.pdf", "pdf", 1000, "", "0" * 64, "parsed"), data=["alpha 0.71\nbeta 0.83\n"])
    claims, _ = extract(files, ["audit.md"])
    ch = run_checks(files, {}, claims, {}, tmp_path)
    f = next(f for f in ch.findings if f.check == "table_value")
    assert any("不是运行记录" in x for x in f.facts)
    assert any(e.role == "secondary" for e in f.evidence)


def run_reports(tmp_path: Path) -> Path:
    """Two runs that agree except on one row, each with its own report. Same rows, same schema."""
    for run, delta in (("old", 0.79), ("new", 0.77)):
        _w(tmp_path / "runs" / run / "evaluation.json", {"methods": {"alpha": {"f1": 0.71}, "beta": {"f1": 0.83}, "gamma": {"f1": 0.65}, "delta": {"f1": delta}}})
        _w(tmp_path / "runs" / run / "report.md", table(["方法", "F1"], [["alpha", "0.71"], ["beta", "0.83"], ["gamma", "0.65"], ["delta", f"{delta:.2f}"]]))
    return tmp_path


def test_a_run_report_is_checked_against_its_own_run(tmp_path: Path) -> None:
    _, ch = check(run_reports(tmp_path), "runs/old/report.md")
    assert {f.status for f in ch.findings if f.check == "table_value"} == {VERIFIED}
    for f in ch.findings:
        if f.check == "table_value":
            assert any(e.locator.path == "runs/old/evaluation.json" for e in f.evidence)


def test_a_run_report_that_disagrees_with_its_own_run_is_a_conflict(tmp_path: Path) -> None:
    """Matching the other run must not rescue it."""
    run_reports(tmp_path)
    _w(tmp_path / "runs" / "old" / "report.md", table(["方法", "F1"], [["alpha", "0.71"], ["beta", "0.83"], ["gamma", "0.65"], ["delta", "0.77"]]))
    _, ch = check(tmp_path, "runs/old/report.md")
    assert status_of(ch, "delta", "F1") == CONFLICTING


def test_a_report_elsewhere_still_flags_runs_that_differ(tmp_path: Path) -> None:
    """Nothing ties this report to either run, so the disagreement is the reader's to settle."""
    run_reports(tmp_path)
    _w(tmp_path / "docs" / "report.md", table(["方法", "F1"], [["alpha", "0.71"], ["beta", "0.83"], ["gamma", "0.65"], ["delta", "0.77"]]))
    _, ch = check(tmp_path, "docs/report.md")
    assert status_of(ch, "delta", "F1") == CONFLICTING
    assert status_of(ch, "alpha", "F1") == VERIFIED


def test_field_name_containing_the_row_name_stays_one_column(tmp_path: Path) -> None:
    """For the Uniform row, vgg_delta_uniform is still the delta column."""
    _w(tmp_path / "r.json", {"main": {k: {"vgg_delta_uniform": v} for k, v in (("uniform", 0.0), ("random", -0.2186), ("edge", -0.4227))}})
    _w(tmp_path / "report.md", table(["方法", "差值"], [["uniform", "+0.00"], ["random", "-0.2186"], ["edge", "-0.4227"]]))
    _, ch = check(tmp_path)
    assert status_of(ch, "uniform", "差值") == VERIFIED


def test_file_name_sharing_one_word_with_a_row_does_not_split_the_column(tmp_path: Path) -> None:
    _w(tmp_path / "when_local_budgets.json", {"methods": {"uniform": {"gain": 0.11}, "e_local": {"gain": 0.22}, "roi": {"gain": 0.33}}})
    _w(tmp_path / "report.md", table(["方法", "收益"], [["uniform", "0.11"], ["e_local", "0.22"], ["roi", "0.33"]]))
    _, ch = check(tmp_path)
    assert list(ch.col_maps.values())[0]["support"] == 3


def test_second_record_is_compared_even_when_only_the_mapped_file_has_the_condition(tmp_path: Path) -> None:
    """main.csv needs backbone=netx to pick a row; summary.json keeps the backbone in its path and has no such field."""
    rows = {"alpha": (0.111, 0.511), "beta": (0.222, 0.622), "gamma": (0.333, 0.733), "delta": (0.444, 0.844)}
    _w(tmp_path / "main.csv", "backbone,method,gain\n" + "".join(f"netx,{k},{a}\nnety,{k},{b}\n" for k, (a, b) in rows.items()))
    summary = {"netx": {k: {"gain": (0.399 if k == "gamma" else a)} for k, (a, _) in rows.items()}, "nety": {k: {"gain": b} for k, (_, b) in rows.items()}}
    _w(tmp_path / "summary.json", {"backbones": {b: {"methods": m} for b, m in summary.items()}})
    _w(tmp_path / "report.md", table(["方法", "收益"], [[k, f"{a:.3f}"] for k, (a, _) in rows.items()]))
    _, ch = check(tmp_path)
    assert list(ch.col_maps.values())[0]["condition"] == {"backbone": "'netx'"}
    assert status_of(ch, "gamma", "收益") == CONFLICTING
    assert status_of(ch, "alpha", "收益") == VERIFIED


# ---- found by the third held-out measurement: engineering docs, not paper tables


def test_cell_with_several_numbers_checks_each(tmp_path: Path) -> None:
    _w(tmp_path / "out.json", {"alpha": {"right": 85, "wrong": 7, "abstain": 10}, "beta": {"right": 87, "wrong": 5, "abstain": 12},
                               "gamma": {"right": 93, "wrong": 2, "abstain": 7}})
    _w(tmp_path / "report.md", table(["配置", "right/wrong/abstain"], [["alpha", "85/7/10"], ["beta", "87/5/12"], ["gamma", "93/2/7"]]))
    claims, ch = check(tmp_path)
    alpha = [c for c in claims if c.context["row"] == "alpha"]
    assert [int(c.value) for c in alpha] == [85, 7, 10] and {c.context["cell"] for c in alpha} == {1}
    assert all(f.status == VERIFIED for f in ch.findings if f.check == "table_value")


def test_one_wrong_number_in_a_cell_is_not_verified(tmp_path: Path) -> None:
    _w(tmp_path / "out.json", {"alpha": {"right": 85.5, "wrong": 7.5}, "beta": {"right": 87.5, "wrong": 5.5}, "gamma": {"right": 93.5, "wrong": 2.5}})
    _w(tmp_path / "report.md", table(["配置", "right/wrong"], [["alpha", "85.5/7.5"], ["beta", "87.5/5.5"], ["gamma", "93.5/9.5"]]))
    claims, ch = check(tmp_path)
    by_id = {f.claim_id: f.status for f in ch.findings}
    gamma = {int(c.context["part"]): by_id[c.id] for c in claims if c.context["row"] == "gamma"}
    assert gamma == {0: VERIFIED, 1: CONFLICTING}


def test_names_and_dates_are_not_number_lists(tmp_path: Path) -> None:
    _w(tmp_path / "report.md", table(["方法", "日期", "说明", "分数"], [["a", "2026-11-01", "230 L1", "0.5"], ["b", "11/01/2026", "16GB", "0.6"]]))
    files = ingest(tmp_path)
    claims, unextracted = extract(files, ["report.md"])
    assert {str(c.value) for c in claims} == {"0.5", "0.6"}
    assert "16GB" not in {u.text for u in unextracted}


def test_bare_decimal_is_a_number(tmp_path: Path) -> None:
    _w(tmp_path / "report.md", table(["方法", "分数"], [["a", ".7792"], ["b", "**.125**"]]))
    claims, _ = extract(ingest(tmp_path), ["report.md"])
    assert {(str(c.value), c.places) for c in claims} == {("0.7792", 4), ("0.125", 3)} or {(str(c.value), c.places) for c in claims} == {(".7792", 4), (".125", 3)}


def test_numeric_first_column_names_the_row(tmp_path: Path) -> None:
    _w(tmp_path / "report.md", table(["训练条数", "F1", "覆盖率"], [[20, "0.826", "76.69%"], [50, "0.992", "98.31%"]]))
    claims, unextracted = extract(ingest(tmp_path), ["report.md"])
    assert [(c.context["row"], c.context["col"]) for c in claims][:2] == [("20", 1), ("20", 2)] and not unextracted


def test_a_number_nobody_checked_is_listed(tmp_path: Path) -> None:
    _w(tmp_path / "report.md", table(["方法", "说明", "分数"], [["a", "跑了 12 次", "0.5"]]))
    _, unextracted = extract(ingest(tmp_path), ["report.md"])
    assert [u.text for u in unextracted] == ["跑了 12 次"] and unextracted[0].pointer.startswith("第2列")


def test_one_record_cannot_vote_for_two_rows(tmp_path: Path) -> None:
    """Two rows sharing the word "ensemble" and the value 7 once verified against an unrelated later model."""
    _w(tmp_path / "later.json", {"reports": {"ensemble": {"abstained": 7.5}}})
    _w(tmp_path / "report.md", table(["策略", "分错分支"], [["ensemble accepted", "7.5"], ["single sparse", "0.5"], ["ensemble leaf", "7.5"]]))
    _, ch = check(tmp_path)
    assert all(f.status == INSUFFICIENT for f in ch.findings if f.check == "table_value")


def test_small_counts_do_not_trust_an_abbreviation(tmp_path: Path) -> None:
    _w(tmp_path / "batch.json", {"rows": [{"name": "batch", "size": 3}, {"name": "beta", "size": 4}]})
    _w(tmp_path / "report.md", table(["方法", "错"], [["A 基线", 3], ["B 基线", 3], ["C 基线", 4]]))
    _, ch = check(tmp_path)
    assert not [f for f in ch.findings if f.check == "table_value" and f.status == VERIFIED]


def test_bare_majority_of_small_counts_gives_no_mapping(tmp_path: Path) -> None:
    _w(tmp_path / "out.json", {"reports": {"alpha": {"wrong": 3}, "beta": {"wrong": 5}, "gamma": {"wrong": 4}, "delta": {"wrong": 9}, "eps": {"wrong": 8}}})
    _w(tmp_path / "report.md", table(["方法", "n"], [["alpha", 3], ["beta", 5], ["gamma", 4], ["delta", 2], ["eps", 1]]))
    _, ch = check(tmp_path)
    assert not [f for f in ch.findings if f.check == "table_value" and f.status in (VERIFIED, CONFLICTING)]


def test_meaning_of_counts_is_checked(tmp_path: Path) -> None:
    _w(tmp_path / "out.json", {"alpha": {"abstained": 7.5}, "beta": {"abstained": 6.5}, "gamma": {"abstained": 5.5}})
    _w(tmp_path / "report.md", table(["方法", "错误数"], [["alpha", "7.5"], ["beta", "6.5"], ["gamma", "5.5"]]))
    _, ch = check(tmp_path)
    assert {f.status for f in ch.findings if f.check == "table_value"} == {INSUFFICIENT}


def pivot_project(tmp_path: Path, net_v2: str = "29") -> Path:
    _w(tmp_path / "score.json", {"v1": {"net": 29, "wrong": 3, "right": 34, "subset": {"wrong": 3}},
                                 "v2": {"net": 29, "wrong": 8, "right": 35, "subset": {"wrong": 8}},
                                 "v3": {"net": 47, "wrong": 1, "right": 40, "subset": {"wrong": 1}}})
    _w(tmp_path / "report.md", table(["", "v1", "v2", "v3"], [["净分", 29, net_v2, 47], ["错误", 3, 8, 1], ["通过", 34, 35, 40]]))
    return tmp_path


def test_transposed_table_maps_rows_to_fields(tmp_path: Path) -> None:
    _, ch = check(pivot_project(tmp_path))
    found = [f for f in ch.findings if f.check == "table_value"]
    assert len(found) == 9 and {f.status for f in found} == {VERIFIED}
    assert any(e.locator.pointer == "/v2/wrong" for f in found for e in f.evidence)


def test_transposed_table_wrong_number_is_not_verified(tmp_path: Path) -> None:
    claims, ch = check(pivot_project(tmp_path, net_v2="30"))
    by_id = {f.claim_id: f.status for f in ch.findings}
    assert {by_id[c.id] for c in claims if c.context["row"] == "净分"} != {VERIFIED}
    assert by_id[next(c.id for c in claims if c.context["row"] == "净分" and c.context["column"] == "v2")] != VERIFIED


def test_deeper_field_of_the_same_name_is_not_a_fallback(tmp_path: Path) -> None:
    _w(tmp_path / "score.json", {"v1": {"wrong": 9, "net": 4, "subset": {"wrong": 3}}, "v2": {"wrong": 2, "net": 6, "subset": {"wrong": 8}}})
    _w(tmp_path / "report.md", table(["", "v1", "v2"], [["错误", 3, 8], ["净分", 4, 6]]))
    claims, ch = check(tmp_path)
    by_id = {f.claim_id: f.status for f in ch.findings}
    assert all(by_id[c.id] != VERIFIED for c in claims if c.context["row"] == "错误")


LOG = """ensemble@label:2 [(46, 2, 10), (37, 4, 17), (19, 6, 30)] fine prec 0.76
ensemble@label:32 [(48, 2, 8), (41, 3, 14), (23, 4, 28)] fine prec 0.85
ensemble@hierarchy:32 [(47, 1, 10), (40, 1, 17), (26, 5, 24)] fine prec 0.84
ensemble@hierarchy:32 {'with': {'ok': 15, 'wrong': 1}}
"""


def test_saved_log_lines_are_found_by_name_and_shape(tmp_path: Path) -> None:
    (tmp_path / "summary.txt").write_text(LOG, encoding="utf-8")
    _w(tmp_path / "report.md", table(["候选", "细类正确"], [["ensemble label:2", 19], ["ensemble label:32", 23], ["ensemble hierarchy:32", 26]]))
    _, ch = check(tmp_path)
    assert {f.status for f in ch.findings if f.check == "table_value"} == {VERIFIED}


VECTOR_REPORT = """Vector testing report
Metric: "auroc"
split_name        scores_valid
                  mean   t_pm t_int_l   std                  values
model_name feature_name
lgbm       alpha  0.700 0.010   0.690 0.009  [0.70 0.71 0.69 0.70]
           beta   0.650 0.020   0.630 0.015  [0.65 0.66 0.64 0.65]
           gamma  0.600 0.030   0.570 0.025  [0.60 0.62 0.58 0.60]
split_name        scores_test
                  mean   t_pm t_int_l   std                  values
model_name feature_name
lgbm       alpha  0.810 0.005   0.805 0.004  [0.81 0.81 0.80 0.81]
           beta   0.770 0.006   0.764 0.005  [0.77 0.77 0.76 0.77]
           gamma  0.730 0.007   0.723 0.006  [0.73 0.73 0.72 0.73]
Metric: "accuracy"
split_name        scores_test
                  mean   t_pm t_int_l   std                  values
model_name feature_name
lgbm       alpha  0.510 0.015   0.495 0.014  [0.51 0.51 0.50 0.51]
           beta   0.470 0.016   0.454 0.015  [0.47 0.47 0.46 0.47]
           gamma  0.430 0.017   0.413 0.016  [0.43 0.43 0.42 0.43]
"""


def sectioned_project(root: Path, rows: list[str]) -> None:
    (root / "results").mkdir()
    (root / "results" / "demo_baselines.txt").write_text(VECTOR_REPORT, encoding="utf-8")
    _w(root / "report.md", "| | mean $\\pm$ std |\n|---|---|\n| **Demo** | **AUROC** |\n" + "\n".join(rows) + "\n")


def test_latex_spread_is_read_and_section_rows_are_not_claims(tmp_path: Path) -> None:
    sectioned_project(tmp_path, ["| alpha | 0.810 $\\pm$ 0.004 |", "| beta | 0.770 $\\pm$ 0.005 |"])
    claims, unextracted = extract(ingest(tmp_path), ["report.md"])
    assert [(str(c.value), c.context["std"], c.context["group"]) for c in claims] == [("0.810", "0.004", "AUROC"), ("0.770", "0.005", "AUROC")]
    assert not unextracted


def test_sectioned_report_is_read_by_metric_split_and_column(tmp_path: Path) -> None:
    sectioned_project(tmp_path, ["| alpha | 0.810 $\\pm$ 0.004 |", "| beta | 0.770 $\\pm$ 0.005 |", "| gamma | 0.730 $\\pm$ 0.006 |"])
    _, ch = check(tmp_path)
    found = [f for f in ch.findings if f.check == "table_value"]
    assert {f.status for f in found} == {VERIFIED}
    assert all(e.locator.pointer.endswith("/mean") for f in found for e in f.evidence if e.locator.path != "report.md")


def test_spread_from_another_split_is_a_conflict(tmp_path: Path) -> None:
    """A test mean with the validation split's std: the mean is right and the cell is not."""
    sectioned_project(tmp_path, ["| alpha | 0.810 $\\pm$ 0.009 |", "| beta | 0.770 $\\pm$ 0.015 |", "| gamma | 0.730 $\\pm$ 0.006 |"])
    claims, ch = check(tmp_path)
    by_row = {c.context["row"]: next(f.status for f in ch.findings if f.claim_id == c.id) for c in claims}
    assert by_row == {"alpha": CONFLICTING, "beta": CONFLICTING, "gamma": VERIFIED}


def test_wrong_mean_in_a_mapped_section_is_a_conflict(tmp_path: Path) -> None:
    sectioned_project(tmp_path, ["| alpha | 0.810 $\\pm$ 0.004 |", "| beta | 0.770 $\\pm$ 0.005 |", "| gamma | 0.750 $\\pm$ 0.006 |"])
    claims, ch = check(tmp_path)
    assert next(f.status for f in ch.findings if f.claim_id == claims[2].id) == CONFLICTING


def test_one_section_cannot_borrow_another_metric(tmp_path: Path) -> None:
    """The numbers are all in the file, under accuracy. The section says AUROC."""
    sectioned_project(tmp_path, ["| alpha | 0.510 $\\pm$ 0.004 |", "| beta | 0.470 $\\pm$ 0.005 |", "| gamma | 0.430 $\\pm$ 0.006 |"])
    _, ch = check(tmp_path)
    assert VERIFIED not in {f.status for f in ch.findings if f.check == "table_value"}


def test_a_mean_does_not_map_to_the_interval_beside_it(tmp_path: Path) -> None:
    sectioned_project(tmp_path, ["| alpha | 0.805 $\\pm$ 0.004 |", "| beta | 0.764 $\\pm$ 0.005 |", "| gamma | 0.723 $\\pm$ 0.006 |"])
    _, ch = check(tmp_path)
    assert VERIFIED not in {f.status for f in ch.findings if f.check == "table_value"}


def test_a_column_can_ask_for_a_record_field_by_name(tmp_path: Path) -> None:
    (tmp_path / "out.txt").write_text(VECTOR_REPORT, encoding="utf-8")
    _w(tmp_path / "report.md", table(["方法", "std"], [["alpha", "0.004"], ["beta", "0.005"], ["gamma", "0.006"]]))
    claims, ch = check(tmp_path)
    assert {f.status for f in ch.findings if f.check == "table_value"} != {INSUFFICIENT}


def test_a_measurement_cannot_name_a_row(tmp_path: Path) -> None:
    _w(tmp_path / "report.md", table(["rnn", "transformer"], [["0.643 ± 0.004", "0.646 ± 0.003"]]))
    claims, unextracted = extract(ingest(tmp_path), ["report.md"])
    assert not claims and [u.text for u in unextracted] == ["0.643 ± 0.004", "0.646 ± 0.003"]


def test_a_number_in_a_row_name_must_match_whole(tmp_path: Path) -> None:
    (tmp_path / "out.txt").write_text(
        "name mean std\ntemp_0.25 0.866 0.003\ntemp_1.0 0.863 0.004\ntemp_4.0 0.839 0.002\n", encoding="utf-8")
    _w(tmp_path / "report.md", table(["temperature", "auroc"], [["0.2", "0.866"], ["1.0", "0.863"], ["4.0", "0.839"]]))
    claims, ch = check(tmp_path)
    by_row = {c.context["row"]: next(f.status for f in ch.findings if f.claim_id == c.id) for c in claims}
    assert by_row["1.0"] == VERIFIED and by_row["4.0"] == VERIFIED and by_row["0.2"] == INSUFFICIENT


def test_printed_table_in_a_latex_project_is_still_not_evidence_when_it_is_a_document(tmp_path: Path) -> None:
    (tmp_path / "out.txt").write_text("name mean std\nalpha 0.91 0.01\nbeta 0.82 0.02\n", encoding="utf-8")
    _w(tmp_path / "report.tex", "\\begin{tabular}{ll}\nname & score \\\\\n\\midrule\nalpha & 0.91 \\\\\nbeta & 0.82 \\\\\n\\end{tabular}\n")
    _, ch = check(tmp_path, "report.tex")
    assert VERIFIED not in {f.status for f in ch.findings if f.check == "table_value"}


def tally_project(root: Path, notes: list[str]) -> None:
    (root / "review.csv").write_text(
        "outcome,count,note\n"
        f"Semantics preserved = Yes,26,{notes[0]}\nSemantics preserved = No,4,{notes[1]}\n"
        f"Label preserved = Yes,29,{notes[2]}\nLabel preserved = No,1,{notes[3]}\n"
        "Both preserved,26,\nTotal reviewed,30,\n", encoding="utf-8")
    _w(root / "report.md", table(["检查", "通过"], [["Semantics preserved", 26], ["Label preserved", 29], ["Both preserved", 26], ["Total reviewed", 30]]))


def test_a_percentage_beside_a_name_does_not_choose_the_record(tmp_path: Path) -> None:
    """The digits of 13.30% once made "= No" the unique best match, and the correct report a conflict."""
    tally_project(tmp_path, ["86.70%", "13.30%", "96.70%", "3.30%"])
    _, ch = check(tmp_path)
    assert status_of(ch, "Semantics preserved", "通过") == INSUFFICIENT and status_of(ch, "Label preserved", "通过") == INSUFFICIENT
    assert status_of(ch, "Total reviewed", "通过") == VERIFIED


def test_a_record_holding_the_reported_number_stops_a_conflict(tmp_path: Path) -> None:
    """Words in a note can still separate two records. If the other one holds the number, nobody can call the report wrong."""
    tally_project(tmp_path, ["checked every pair", "", "read each label", ""])
    _, ch = check(tmp_path)
    assert status_of(ch, "Semantics preserved", "通过") == INSUFFICIENT and status_of(ch, "Label preserved", "通过") == INSUFFICIENT
    assert any(f.needs_review and "同样匹配这一行" in " ".join(f.facts) for f in ch.findings)


def test_a_number_copied_from_a_more_specific_record_is_still_a_conflict(tmp_path: Path) -> None:
    (tmp_path / "out.txt").write_text(
        "name mean std\nuniform 0.91 0.01\nuniform_delta 0.75 0.02\nbeta 0.82 0.03\ngamma 0.73 0.04\n", encoding="utf-8")
    _w(tmp_path / "report.md", table(["方法", "分数"], [["uniform", "0.75"], ["beta", "0.82"], ["gamma", "0.73"]]))
    _, ch = check(tmp_path)
    assert status_of(ch, "uniform", "分数") == CONFLICTING


def test_a_wrong_number_with_no_record_holding_it_is_still_a_conflict(tmp_path: Path) -> None:
    (tmp_path / "out.txt").write_text("name mean std\nalpha 0.91 0.01\nbeta 0.82 0.02\ngamma 0.73 0.03\n", encoding="utf-8")
    _w(tmp_path / "report.md", table(["方法", "分数"], [["alpha", "0.91"], ["beta", "0.82"], ["gamma", "0.75"]]))
    _, ch = check(tmp_path)
    assert status_of(ch, "gamma", "分数") == CONFLICTING


def test_sample_sd_is_a_stored_spread(tmp_path: Path) -> None:
    _w(tmp_path / "s.json", {"runs": {"alpha": {"f1": {"mean": 0.91, "sample_sd": 0.01}}, "beta": {"f1": {"mean": 0.82, "sample_sd": 0.02}}, "gamma": {"f1": {"mean": 0.73, "sample_sd": 0.03}}}})
    _w(tmp_path / "report.md", table(["方法", "F1"], [["alpha", "0.91 ± 0.01"], ["beta", "0.82 ± 0.02"], ["gamma", "0.73 ± 0.09"]]))
    _, ch = check(tmp_path)
    assert status_of(ch, "alpha", "F1") == VERIFIED and status_of(ch, "gamma", "F1") == CONFLICTING


def test_header_scope_cannot_name_a_row_alone(tmp_path: Path) -> None:
    (tmp_path / "summary.txt").write_text("ensemble [(94, 1, 2)]\nensemble [(87, 1, 2)]\n", encoding="utf-8")
    _w(tmp_path / "report.md", table(["配置（ensemble）", "正确"], [["normalize", 94], ["views", 87]]))
    _, ch = check(tmp_path)
    assert {f.status for f in ch.findings if f.check == "table_value"} == {INSUFFICIENT}


def test_transposed_rows_must_share_a_parent(tmp_path: Path) -> None:
    """A row that only fits under another parent (/v1/subset/ok) fits by coincidence."""
    _w(tmp_path / "score.json", {"v1": {"net": 4, "right": 9, "reject": 7, "subset": {"ok": 6}}, "v2": {"net": 6, "right": 8, "reject": 1, "subset": {"ok": 8}}})
    _w(tmp_path / "report.md", table(["", "v1", "v2"], [["净分", 4, 6], ["通过", 9, 8], ["拒判", 6, 8]]))
    claims, ch = check(tmp_path)
    by_id = {f.claim_id: f.status for f in ch.findings}
    assert all(by_id[c.id] == VERIFIED for c in claims if c.context["row"] != "拒判")
    assert all(by_id[c.id] != VERIFIED for c in claims if c.context["row"] == "拒判")


def ablation_project(root: Path, rows: list[list[object]] | None = None) -> None:
    """A summary-placement ablation: the runs without summaries were never committed, and one record's name drops a word."""
    _w(root / "out" / "aggregate_summary.json", [
        {"method": "base_history_summary_full", "mae_mean": 0.77771},
        {"method": "base_candidate_summary_full", "mae_mean": 0.78042},
        {"method": "base_summary_full", "mae_mean": 0.77383},
        {"method": "traits_summary_full", "mae_mean": 0.98742},
        {"method": "traits_taste_history_summary_full", "mae_mean": 1.05977},
        {"method": "traits_taste_candidate_summary_full", "mae_mean": 1.07518},
    ])
    _w(root / "report.md", table(["method", "summary placement", "MAE"], rows or [
        ["base", "none", "0.7816"],
        ["base", "history only", "0.7777"],
        ["base", "candidate only", "0.7804"],
        ["base", "history + candidate", "0.7738"],
        ["traits", "none", "0.9948"],
        ["traits", "candidate only", "0.9874"],
        ["traits + taste", "history only", "1.0598"],
        ["traits + taste", "candidate only", "1.0752"],
    ]))


def test_a_row_without_its_own_record_is_not_a_conflict_with_another_rows_record(tmp_path: Path) -> None:
    """The 'none' runs were never committed. The nearest record is another row's, and it holds that row's number."""
    ablation_project(tmp_path)
    _, ch = check(tmp_path)
    assert status_of(ch, "base none", "MAE") == INSUFFICIENT
    assert status_of(ch, "traits none", "MAE") == INSUFFICIENT
    assert status_of(ch, "base history only", "MAE") == VERIFIED
    held = [f for f in ch.findings if f.check == "table_value" and "“base none”" in f.facts[0]]
    assert held[0].needs_review and "“base history + candidate”一行" in " ".join(held[0].facts)


def test_a_record_that_fits_another_row_better_is_not_a_conflict(tmp_path: Path) -> None:
    """traits_summary_full is the traits candidate-only run, but traits_taste_candidate names the row's words more fully."""
    ablation_project(tmp_path)
    _, ch = check(tmp_path)
    assert status_of(ch, "traits candidate only", "MAE") != CONFLICTING
    assert status_of(ch, "traits + taste candidate only", "MAE") == VERIFIED


def test_two_swapped_rows_are_still_conflicts(tmp_path: Path) -> None:
    """Each record names its own row better than the row it was swapped into, so this stays an error in the report."""
    ablation_project(tmp_path, [
        ["base", "history only", "0.7804"],
        ["base", "candidate only", "0.7777"],
        ["base", "history + candidate", "0.7738"],
        ["traits + taste", "history only", "1.0598"],
        ["traits + taste", "candidate only", "1.0752"],
    ])
    _, ch = check(tmp_path)
    assert status_of(ch, "base history only", "MAE") == CONFLICTING
    assert status_of(ch, "base candidate only", "MAE") == CONFLICTING


def test_a_record_named_for_this_row_stays_a_conflict_when_another_row_holds_its_number(tmp_path: Path) -> None:
    """mles_longformer's record holds mles_embeddings' number, but 'longformer' is this row's word: the report is wrong."""
    (tmp_path / "out.txt").write_text(
        "name mean std\nbaseline 0.629 0.002\nmles_embeddings 0.640 0.004\nmles_longformer 0.640 0.003\n"
        "cpc_embeddings 0.602 0.004\nrtd_embeddings 0.631 0.006\n", encoding="utf-8")
    _w(tmp_path / "report.md", table(["方法", "Accuracy"], [["baseline", "0.629"], ["mles_embeddings", "0.640"],
                                                           ["mles_longformer", "0.630"], ["cpc_embeddings", "0.602"], ["rtd_embeddings", "0.631"]]))
    _, ch = check(tmp_path)
    assert status_of(ch, "mles_longformer", "Accuracy") == CONFLICTING


def test_a_record_naming_the_whole_row_stays_a_conflict_when_another_row_reports_the_same_number(tmp_path: Path) -> None:
    """Uniform's record says 100, and so does ROI-uniform's row. The report's 102.50 for Uniform is still wrong."""
    (tmp_path / "out.txt").write_text(
        "name mean std\nuniform 100.00 0.1\nroi_uniform 100.00 0.2\nlocal 45.73 0.3\ngram 43.49 0.4\nrgb 91.15 0.5\n", encoding="utf-8")
    _w(tmp_path / "report.md", table(["方法", "分数"], [["Uniform", "102.50"], ["ROI-uniform", "100.00"], ["local", "45.73"],
                                                       ["gram", "43.49"], ["rgb", "91.15"]]))
    _, ch = check(tmp_path)
    assert status_of(ch, "Uniform", "分数") == CONFLICTING


def test_the_fast_word_check_agrees_with_the_word_by_word_one() -> None:
    """names_word replaces a loop over every label; it must give the same answer for every kind of word."""
    import random
    rng = random.Random(7)
    pool = ["e", "endpoint", "2", "25", "a", "alpha", "alphabet", "alpine", "m1", "home", "stytr2", "stytr", "styt", "数据", "数",
            "macro", "macroscopic", "mae", "x", "seed42", "seed43", "12345", "12346", "1234", "valid", "validation"]
    for _ in range(4000):
        labels = frozenset(rng.sample(pool, rng.randint(0, 6)))
        t = rng.choice(pool + ["b", "9", "alphz", "macrx"])
        assert locate.names_word(t, labels) == any(locate._token_matches(t, u) for u in labels), (t, labels)


def cell_values(root: Path, cell: str) -> list[str]:
    _w(root / "report.md", table(["Run", "Rows"], [["alpha", cell], ["beta", "0.5"]]))
    claims, _ = extract(ingest(root), ["report.md"])
    return [str(c.value) for c in claims if c.kind == "table_value" and c.context["row"] == "alpha"]


def test_a_thousands_comma_does_not_split_a_number_in_a_cell_of_several(tmp_path: Path) -> None:
    for cell, values in (("10,717 / 1,531 / 3,063", ["10717", "1531", "3063"]), ("0 / 65,798", ["0", "65798"]),
                         ("**2,280 (78.6%)**", ["2280", "78.6"]), ("2,902 (wall-time limit)", ["2902"]),
                         ("1,234,567 / 8", ["1234567", "8"]), ("1,234.5 / 8", ["1234.5", "8"]), ("10,717, 1,531", ["10717", "1531"]), ("10,717", ["10717"])):
        assert cell_values(tmp_path, cell) == values, cell


def test_a_comma_that_separates_still_does(tmp_path: Path) -> None:
    for cell, values in (("0.91, 0.82", ["0.91", "0.82"]), (".7696，错3", ["0.7696", "3"]),
                         ("512,256,64 / 8", ["512", "256", "64", "8"]), ("1234,567 / 8", ["1234", "567", "8"]), ("0,843 / 2", ["0", "843", "2"])):
        assert cell_values(tmp_path, cell) == values, cell


def test_a_count_with_a_unit_is_listed_as_not_checked(tmp_path: Path) -> None:
    """2,000次 used to become the two numbers 2 and 0, and the seed list 0,1,2 the number 12."""
    _w(tmp_path / "report.md", table(["Run", "Samples", "Seeds", "F1"], [["alpha", "2,000次 bootstrap", "0,1,2", "0.4"], ["beta", "3", "97,3,2", "0.5"]]))
    claims, unextracted = extract(ingest(tmp_path), ["report.md"])
    assert [str(c.value) for c in claims if c.kind == "table_value"] == ["0.4", "3", "0.5"]
    assert {"2,000次 bootstrap", "0,1,2", "97,3,2"} <= {u.text for u in unextracted}


def test_a_list_beside_the_row_name_does_not_join_it(tmp_path: Path) -> None:
    _w(tmp_path / "report.md", table(["Run", "Seeds", "F1"], [["alpha", "0,1,2", "0.4"], ["beta", "0,1,2", "0.5"]]))
    claims, unextracted = extract(ingest(tmp_path), ["report.md"])
    assert [(c.context["row"], str(c.value)) for c in claims if c.kind == "table_value"] == [("alpha", "0.4"), ("beta", "0.5")]
    assert [u.text for u in unextracted] == ["0,1,2", "0,1,2"]


def test_row_counts_written_with_commas_are_verified_against_the_records(tmp_path: Path) -> None:
    counts = {"alpha": (10717, 1531, 3063), "beta": (11907, 1705, 3390), "gamma": (12530, 2806, 4676)}
    _w(tmp_path / "rows.json", {k: dict(zip(("train", "val", "test"), v)) for k, v in counts.items()})
    _w(tmp_path / "report.md", table(["Corpus", "train / val / test"], [[k, " / ".join(f"{n:,}" for n in v)] for k, v in counts.items()]))
    claims, checker = check(tmp_path)
    by_id = {f.claim_id: f.status for f in checker.findings}
    assert len(claims) == 9 and {by_id[c.id] for c in claims} == {VERIFIED}


def blocks_project(tmp_path: Path, cell: str = "0.828", stsb: bool = True, bidir_cell: str = "0.698") -> Path:
    """| task | representation | linear |: accuracy for SST-2 rows, Spearman for STS-B rows, as in mini-jepa."""
    tasks = {"sst2": {"jepa": {"linear_accuracy": 0.82798}, "frozen_qwen": {"linear_accuracy": 0.84748},
                      "simcse": {"linear_accuracy": 0.84404}}}
    if stsb:
        tasks["stsb"] = {"jepa": {"linear_spearman": 0.46166}, "frozen_qwen": {"linear_spearman": 0.47874},
                         "simcse": {"linear_spearman": 0.74656}}
    _w(tmp_path / "results" / "probe_results.json", {"tasks": tasks})
    _w(tmp_path / "results" / "probe_bidir_results.json", {"tasks": {"sst2": {"jepa": {"linear_accuracy": 0.69839}},
                                                                    "stsb": {"jepa": {"linear_spearman": 0.06443}}}})
    rows = [["SST-2", "causal JEPA", cell], ["SST-2", "frozen Qwen", "0.847"], ["SST-2", "SimCSE", "0.844"],
            ["STS-B", "causal JEPA", "0.462"], ["STS-B", "frozen Qwen", "0.479"], ["STS-B", "SimCSE", "0.747"],
            ["STS-B", "BERT MLM", "0.550"], ["SST-2", "bidirectional JEPA", bidir_cell]]
    _w(tmp_path / "report.md", table(["task", "representation", "linear"], rows))
    return tmp_path


def test_a_column_can_mean_a_different_field_in_each_block(tmp_path: Path) -> None:
    _, ch = check(blocks_project(tmp_path))
    for row in ("SST-2 causal JEPA", "SST-2 frozen Qwen", "STS-B causal JEPA", "STS-B SimCSE"):
        assert status_of(ch, row, "linear") == VERIFIED
    assert status_of(ch, "STS-B BERT MLM", "linear") == INSUFFICIENT  # no record of its own


def test_a_wrong_cell_in_a_block_is_a_conflict(tmp_path: Path) -> None:
    _, ch = check(blocks_project(tmp_path, cell="0.838"))
    assert status_of(ch, "SST-2 causal JEPA", "linear") == CONFLICTING
    assert status_of(ch, "SST-2 frozen Qwen", "linear") == VERIFIED


def test_one_block_mapping_alone_does_not_split_the_column(tmp_path: Path) -> None:
    _, ch = check(blocks_project(tmp_path, stsb=False))
    assert status_of(ch, "SST-2 causal JEPA", "linear") == INSUFFICIENT


def test_a_number_hyphenated_onto_a_word_is_part_of_the_name(tmp_path: Path) -> None:
    _w(tmp_path / "out" / "models.json", {"models": {"resnet50": {"top1": 0.7613}, "vgg16": {"top1": 0.7159},
                                                     "vit": {"top1": 0.8102}}})
    _w(tmp_path / "report.md", table(["model", "top-1"], [["ResNet-50", "0.7613"], ["VGG-16", "0.7159"],
                                                         ["ViT", "0.8102"], ["ResNet-18", "0.6976"]]))
    _, ch = check(tmp_path)
    assert status_of(ch, "ResNet-50", "top-1") == VERIFIED
    assert status_of(ch, "VGG-16", "top-1") == VERIFIED
    # ResNet-18 has no record: resnet50 is another model, not a wrong number for this one.
    assert status_of(ch, "ResNet-18", "top-1") == INSUFFICIENT


def test_the_same_field_in_a_file_that_names_the_row_better_is_used(tmp_path: Path) -> None:
    _, ch = check(blocks_project(tmp_path))
    assert status_of(ch, "SST-2 bidirectional JEPA", "linear") == VERIFIED
    f = next(f for f in ch.findings if "“SST-2 bidirectional JEPA”" in f.facts[0])
    assert any("probe_bidir_results.json" in (e.locator.path or "") for e in f.evidence)


def test_a_better_named_file_can_confirm_a_number_but_not_contradict_it(tmp_path: Path) -> None:
    # The file is chosen from this row's name alone, so a disagreement there is not a conflict; the row falls back to
    # the mapped file, whose record is the causal row's.
    _, ch = check(blocks_project(tmp_path, bidir_cell="0.708"))
    assert status_of(ch, "SST-2 bidirectional JEPA", "linear") == INSUFFICIENT


def test_a_better_named_file_in_another_folder_is_another_run(tmp_path: Path) -> None:
    root = blocks_project(tmp_path)
    (root / "results" / "probe_bidir_results.json").rename(root / "probe_bidir_results.json")
    _, ch = check(root)
    assert status_of(ch, "SST-2 bidirectional JEPA", "linear") != VERIFIED


def test_two_files_naming_the_row_equally_well_change_nothing(tmp_path: Path) -> None:
    root = blocks_project(tmp_path)
    _w(root / "results" / "probe_bidir_copy.json", {"tasks": {"sst2": {"jepa": {"linear_accuracy": 0.71}}}})
    _, ch = check(root)
    assert status_of(ch, "SST-2 bidirectional JEPA", "linear") != VERIFIED


def test_a_single_letter_does_not_make_another_file_name_the_row_better(tmp_path: Path) -> None:
    # The "b" of STS-B would stand for "bidir" as an initial; the causal row's record is in probe_results.json.
    _, ch = check(blocks_project(tmp_path))
    assert status_of(ch, "STS-B causal JEPA", "linear") == VERIFIED
    f = next(f for f in ch.findings if "“STS-B causal JEPA”" in f.facts[0])
    assert all("bidir" not in (e.locator.path or "") for e in f.evidence)


def test_another_rows_number_is_not_verified_when_a_sibling_file_names_the_row_better(tmp_path: Path) -> None:
    # bidirectional JEPA copied from causal JEPA: probe_results.json's jepa record holds 0.828, but it is not this row's.
    _, ch = check(blocks_project(tmp_path, bidir_cell="0.828"))
    assert status_of(ch, "SST-2 bidirectional JEPA", "linear") == INSUFFICIENT
    f = next(f for f in ch.findings if "“SST-2 bidirectional JEPA”" in f.facts[0])
    assert f.needs_review


def bench_project(tmp_path: Path, load: str = "12.98 s", vram: str = "1,348.9 MB", tokens_cell: str = "0") -> Path:
    """| Metric | Value | with units, as mini-jepa's benchmark tables; two devices in two files."""
    _w(tmp_path / "results" / "benchmark_gpu.json", {
        "model_load_s": 12.9788, "first_request_latency_s": 1.038, "peak_vram_mb": 1348.9,
        "batches": {"1": {"median_s": 0.027996, "p95_s": 0.041013, "throughput_qps": 35.72},
                    "8": {"median_s": 0.029096, "p95_s": 0.031853, "throughput_qps": 274.95}},
        "tokens_generated_per_decision": 0})
    _w(tmp_path / "results" / "benchmark_cpu.json", {
        "model_load_s": 23.04, "first_request_latency_s": 0.1311,
        "batch_1": {"median_s": 0.091265, "p95_s": 0.10792, "throughput_questions_per_s": 10.96}})
    _w(tmp_path / "report.md", "GPU\n\n" + table(["Metric", "Value"], [
        ["Model load", load], ["First request", "1.04 s"], ["Batch 1 median / p95", "28.0 ms / 41.0 ms"],
        ["Batch 1 throughput", "35.7 questions/s"], ["Batch 8 median / p95", "29.1 ms / 31.9 ms"],
        ["Peak inference VRAM", vram], ["Tokens generated per decision", tokens_cell]])
        + "\nCPU\n\n" + table(["Metric", "Value"], [
        ["Model load", "23.04 s"], ["First request", "131.1 ms"], ["Batch 1 median / p95", "91.3 ms / 107.9 ms"],
        ["Batch 1 throughput", "11.0 questions/s"], ["Tokens generated per decision", "0"]]))
    return tmp_path


def keyed_status(ch, row: str, display: str, nth: int = 0) -> tuple[str, str]:
    found = [f for f in ch.findings if f.check == "table_value" and f"“{row}”" in f.facts[0] and f.facts[0].endswith(display)]
    f = found[nth]
    return f.status, next((e.locator.path + "#" + (e.locator.pointer or "") for e in f.evidence[1:]), "")


def test_a_metric_value_table_is_checked_row_by_row_against_one_file(tmp_path: Path) -> None:
    _, ch = check(bench_project(tmp_path))
    assert keyed_status(ch, "Model load", "12.98 s") == (VERIFIED, "results/benchmark_gpu.json#/model_load_s")
    assert keyed_status(ch, "Model load", "23.04 s") == (VERIFIED, "results/benchmark_cpu.json#/model_load_s")
    # milliseconds against a key in seconds; each part of "median / p95" against its own key
    assert keyed_status(ch, "Batch 1 median / p95", "28.0 ms / 41.0 ms", 0) == (VERIFIED, "results/benchmark_gpu.json#/batches/1/median_s")
    assert keyed_status(ch, "Batch 1 median / p95", "28.0 ms / 41.0 ms", 1) == (VERIFIED, "results/benchmark_gpu.json#/batches/1/p95_s")
    assert keyed_status(ch, "First request", "131.1 ms")[0] == VERIFIED
    assert keyed_status(ch, "Batch 1 throughput", "11.0 questions/s") == (
        VERIFIED, "results/benchmark_cpu.json#/batch_1/throughput_questions_per_s")
    assert keyed_status(ch, "Peak inference VRAM", "1,348.9 MB")[0] == VERIFIED  # all row words but one
    assert keyed_status(ch, "Tokens generated per decision", "0", 0)[0] == VERIFIED
    assert keyed_status(ch, "Tokens generated per decision", "0", 1)[0] == INSUFFICIENT  # no such key for the CPU


def test_a_wrong_value_under_a_key_naming_the_whole_row_is_a_conflict(tmp_path: Path) -> None:
    _, ch = check(bench_project(tmp_path, load="13.98 s"))
    assert keyed_status(ch, "Model load", "13.98 s")[0] == CONFLICTING


def test_a_wrong_value_under_a_key_naming_part_of_the_row_needs_a_person(tmp_path: Path) -> None:
    _, ch = check(bench_project(tmp_path, vram="1,448.9 MB"))
    f = next(f for f in ch.findings if "“Peak inference VRAM”" in f.facts[0])
    assert f.status == INSUFFICIENT and f.needs_review


def test_seconds_are_not_compared_with_a_key_in_another_kind_of_unit(tmp_path: Path) -> None:
    _, ch = check(bench_project(tmp_path, vram="1,348.9 s"))
    assert keyed_status(ch, "Peak inference VRAM", "1,348.9 s")[0] != VERIFIED


def test_units_and_scientific_notation_are_extracted(tmp_path: Path) -> None:
    _w(tmp_path / "report.md", table(["方法", "说明", "time", "TV"], [["a", "16GB", "12.98 s", "2.4e-6"]]))
    claims, unextracted = extract(ingest(tmp_path), ["report.md"])
    assert {(float(c.value), c.places, c.context.get("unit", "")) for c in claims} == {(12.98, 2, "s"), (2.4e-6, 7, "")}
    assert not unextracted
    assert next(c for c in claims).context["row"] == "a 16GB"  # a whole number with a unit still names the row


def test_rows_named_by_a_seed_number_are_not_key_value_rows(tmp_path: Path) -> None:
    # Vulnerability-detectors: | 42 | 0.8877 | ... beside per_seed/42/detector_seed = 42. The row's number is not a field.
    _w(tmp_path / "summary.json", {"per_seed": {s: {"detector_seed": int(s), "original": {"f1": f}, "restyled": {"f1": g}}
                                                for s, f, g in (("42", 0.8877, 0.859), ("43", 0.9016, 0.89), ("44", 0.8807, 0.7663))}})
    _w(tmp_path / "report.md", table(["seed", "Original F1", "Restyled F1"],
                                     [["42", "0.8877", "0.8590"], ["43", "0.9016", "0.8900"], ["44", "0.8807", "0.7663"]]))
    _, ch = check(tmp_path)
    assert CONFLICTING not in {f.status for f in ch.findings if f.check == "table_value"}


def test_the_column_header_chooses_among_keys_that_name_the_row(tmp_path: Path) -> None:
    _w(tmp_path / "out.json", {"alpha": {"f1": 0.81, "loss": 1.25, "steps": 9.5}, "beta": {"f1": 0.72, "loss": 1.5, "steps": 8.5},
                               "gamma": {"f1": 0.66, "loss": 1.75, "steps": 7.5}})
    _w(tmp_path / "report.md", table(["name", "loss"], [["alpha loss", "1.25"], ["beta steps", "8.5"], ["gamma f1", "0.67"]]))
    _, ch = check(tmp_path)
    # "gamma f1" under a "loss" header: the key names the row but not the header, so a mismatch is not a conflict
    assert CONFLICTING not in {f.status for f in ch.findings if f.check == "table_value"}


def rank_project(tmp_path: Path, jepa: str = "165") -> Path:
    _w(tmp_path / "probe.json", {"tasks": {r: {"effective_rank": v, "linear": l} for r, v, l in
                                           (("jepa", 165.46, 0.828), ("frozen", 236.2, 0.847), ("random", 157.05, 0.575))}})
    _w(tmp_path / "report.md", table(["representation", "linear", "effective rank"],
                                     [["jepa", "0.828", jepa], ["frozen", "0.847", "236"], ["random", "0.575", "157"]]))
    return tmp_path


def test_a_large_whole_number_is_a_rounded_measurement(tmp_path: Path) -> None:
    _, ch = check(rank_project(tmp_path))
    assert status_of(ch, "jepa", "effective rank") == VERIFIED
    assert status_of(ch, "random", "effective rank") == VERIFIED


def test_a_large_whole_number_off_by_one_is_a_conflict(tmp_path: Path) -> None:
    _, ch = check(rank_project(tmp_path, jepa="166"))
    assert status_of(ch, "jepa", "effective rank") == CONFLICTING
