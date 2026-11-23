"""Addresses a model can write: list items and CSV rows picked by their fields, printed lines by name and block,
another cell of the same report row, and keys that depend on both the row and the column. Code resolves each to one
record, and the rules of the gate still decide."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from researchbridge import agent, locate
from researchbridge.ingest import ingest
from researchbridge.model import INSUFFICIENT

from .fixtures import _w
from .test_agent import setup, table_id

RUNS = [{"method": m, "seed": seed, "f1": f1, "auc": auc} for seed, rows in (
    (42, (("home_M1", 0.8918, 0.9832), ("home_M2", 0.7203, 0.8816), ("home_M3", 0.5838, 0.8360))),
    (43, (("home_M1", 0.9152, 0.9886), ("home_M2", 0.7512, 0.9142), ("home_M3", 0.5828, 0.8346)))) for m, f1, auc in rows]
LISTED = {"source": "out/summary.json", "pointer": "/runs/[method={row}][seed=42]/{column}",
          "row_keys": {"M1-home": "home_M1", "M2-home": "home_M2", "M3-home": "home_M3"}, "column_keys": {"F1": "f1", "AUC": "auc"}}


def listed(root: Path, f1: tuple[str, ...] = ("0.8918", "0.7203", "0.5838"), runs: list | None = None) -> Path:
    """One list of runs; each method appears under two seeds, a number the rules do not read as a name."""
    _w(root / "out" / "summary.json", {"runs": RUNS if runs is None else runs})
    _w(root / "report.md", "## Grid detail\n\nThese come from the first of the two runs.\n\n| Run | F1 | AUC |\n|---|---|---|\n"
       + "\n".join(f"| {r} | {f} | {a} |" for r, f, a in zip(("M1-home", "M2-home", "M3-home"), f1, ("0.9832", "0.8816", "0.8360"))) + "\n")
    return root


def assess(root: Path, mapping: dict[str, Any]) -> agent.Assessment:
    files, claims, checker = setup(root)
    return agent.assess(mapping, agent._unit(files, table_id(claims), claims), files, checker.index)


# ---------------------------------------------------------------- what the new addresses reach
def test_a_list_item_is_picked_by_its_field(tmp_path: Path) -> None:
    verdict = assess(listed(tmp_path), LISTED)
    assert verdict.accepted and verdict.matches == 6
    assert {x["entry"].pointer for x in verdict.cells} == {f"/runs/{i}/{k}" for i in range(3) for k in ("f1", "auc")}


def test_a_wrong_number_under_a_picked_item_is_a_mismatch(tmp_path: Path) -> None:
    verdict = assess(listed(tmp_path, f1=("0.8918", "0.7203", "0.6000")), LISTED)
    assert verdict.accepted and [x["entry"].pointer for x in verdict.cells if not x["fits"]] == ["/runs/2/f1"]


def test_a_part_of_an_object_key_that_addresses_nothing_names_nothing(tmp_path: Path) -> None:
    """A model could pad a key with the row's own words. Only the parts the template uses count as its name."""
    keys = {"M1-home": {"m": "x1", "note": "M1 home"}, "M2-home": {"m": "x2", "note": "M2 home"}, "M3-home": {"m": "x3", "note": "M3 home"}}
    runs = [dict(r, method=f"x{i % 3 + 1}") for i, r in enumerate(RUNS)]
    verdict = assess(listed(tmp_path, runs=runs), {**LISTED, "pointer": "/runs/[method={row.m}][seed=42]/{column}", "row_keys": keys})
    assert not verdict.accepted and set(verdict.needs_person) == {"M1-home", "M2-home", "M3-home"}


def test_an_item_that_is_not_unique_is_not_a_record(tmp_path: Path) -> None:
    verdict = assess(listed(tmp_path, runs=RUNS + [dict(RUNS[0], f1=0.1)]), LISTED)
    assert verdict.missing == 2 and "M1-home" not in {x["claim"].context["row"] for x in verdict.cells}


def csv_project(root: Path, steam_f1: str = "0.718855") -> Path:
    """Rows share a dataset name and differ by m, a number in another column of the report."""
    _w(root / "summary.csv", "dataset,negative_ratio,f1_mean,f1_sd\nml-1m,1,0.679413,0.006154\nml-1m,2,0.538276,0.002573\n"
       "steam,1,0.718855,0.007037\nsteam,2,0.594629,0.010659\nbooks,1,0.411200,0.001000\nbooks,2,0.322300,0.002000\n")
    _w(root / "report.md", "## F1 seed averages\n\n| dataset | m | F1 |\n|---|---:|---:|\n| ml-1m | 1 | 0.679413 |\n| ml-1m | 2 | 0.538276 |\n"
       f"| steam | 1 | {steam_f1} |\n| steam | 2 | 0.594629 |\n| books | 1 | 0.411200 |\n| books | 2 | 0.322300 |\n")
    return root


CSV = {"source": "summary.csv", "pointer": "[dataset={row}][negative_ratio={col:m}]/{column}",
       "row_keys": {"ml-1m": "ml-1m", "steam": "steam", "books": "books"}, "column_keys": {"F1": "f1_mean"}}


def test_a_csv_row_is_picked_by_its_fields_and_another_cell_of_the_report_row(tmp_path: Path) -> None:
    verdict = assess(csv_project(tmp_path), CSV)
    assert verdict.accepted and verdict.matches == 6 and verdict.missing == 0
    assert {x["entry"].pointer for x in verdict.cells} == {f"line {n}/f1_mean" for n in range(2, 8)}


def test_a_csv_mismatch_is_found_on_the_right_row(tmp_path: Path) -> None:
    verdict = assess(csv_project(tmp_path, steam_f1="0.700000"), CSV)
    assert verdict.accepted and verdict.mismatches == 1
    wrong = [x for x in verdict.cells if not x["fits"]]
    assert wrong[0]["entry"].pointer == "line 4/f1_mean"


def printed(root: Path) -> Path:
    """Two blocks print the same names, as the ptls reports do; the report's epoch column says which line."""
    def block(split: str, name: str, a: str, b: str) -> str:
        return (f"split_name                 {split}\n                                  auroc   t_pm    std\n"
                f"model_name feature_name\nlgbm       {name}__010       {a} 0.0033 0.0027\n           {name}__020       {b} 0.0036 0.0029\n")
    for name, valid, test in (("contrastive", ("0.7900", "0.7910"), ("0.7925", "0.7933")), ("softmax", ("0.7930", "0.7940"), ("0.7955", "0.7953"))):
        text = 'Metric: "auroc"\n' + block("scores_valid", name, *valid) + "\n" + block("scores_test", name, *test)
        (root / f"epochs_{name}.txt").write_text(text, encoding="utf-8")
    _w(root / "report.md", "## Fixed epoch (auroc)\n\n| loss | epoch | AUROC |\n|---|---|---|\n| contrastive | 10 | 0.7925 |\n"
       "| contrastive | 20 | 0.7933 |\n| softmax | 10 | 0.7955 |\n| softmax | 20 | 0.7953 |\n")
    return root


PRINTED = {"source": "epochs_{row}.txt", "pointer": "[block=scores_test][name={row}__{col:epoch:03}]/{column}",
           "row_keys": {"contrastive": "contrastive", "softmax": "softmax"}, "column_keys": {"AUROC": "auroc"}}


def test_a_printed_line_is_picked_by_its_name_and_block(tmp_path: Path) -> None:
    verdict = assess(printed(tmp_path), PRINTED)
    assert verdict.accepted and verdict.matches == 4
    assert all(x["entry"].line > 6 for x in verdict.cells), "the scores_test block, not scores_valid"


def test_without_the_block_a_printed_name_is_ambiguous(tmp_path: Path) -> None:
    verdict = assess(printed(tmp_path), {**PRINTED, "pointer": "[name={row}__{col:epoch:03}]/{column}"})
    assert not verdict.accepted and verdict.missing == 4


def cells_project(root: Path, names: dict[tuple[str, str], str]) -> Path:
    """The record's file and name depend on the row and the column together."""
    value = {k: f"{0.79 + 0.001 * len(stem) + (k[1] == 'hidden 2048') * 0.003:.4f}" for k, stem in names.items()}
    for k, stem in names.items():
        (root / f"epochs_{stem}.txt").write_text(f"name mean std\n{stem}__010 {value[k]} 0.001\n{stem}__020 0.7{len(stem)}1 0.001\n", encoding="utf-8")
    lines = [f"| {row} | 10 | {value[(row, 'hidden 1024')]} | {value[(row, 'hidden 2048')]} |" for row in ("contrastive", "softmax")]
    _w(root / "report.md", "## Fixed epoch\n\n| loss | epoch | hidden 1024 | hidden 2048 |\n|---|---|---|---|\n" + "\n".join(lines) + "\n")
    return root


def test_a_key_that_depends_on_row_and_column_is_one_cell_key(tmp_path: Path) -> None:
    names = {("contrastive", "hidden 1024"): "contrastive_1024", ("contrastive", "hidden 2048"): "contrastive_2048",
             ("softmax", "hidden 1024"): "softmax_1024_b", ("softmax", "hidden 2048"): "softmax_2048_bb"}
    cells_project(tmp_path, names)
    mapping = {"source": "epochs_{cell}.txt", "pointer": "[name={cell}__{col:epoch:03}]/mean",
               "cell_keys": {r: {c: names[(r, c)] for c in ("hidden 1024", "hidden 2048")} for r in ("contrastive", "softmax")}}
    verdict = assess(tmp_path, mapping)
    assert verdict.accepted and verdict.matches == 4 and not verdict.needs_person


def test_cell_keys_that_share_no_word_with_the_column_go_to_a_person(tmp_path: Path) -> None:
    """mles_orig5 is the 1024 run only by convention: nothing in the files says so, so a person decides."""
    names = {("contrastive", "hidden 1024"): "orig5", ("contrastive", "hidden 2048"): "hs2048",
             ("softmax", "hidden 1024"): "softmax6", ("softmax", "hidden 2048"): "softmax5_3_h2048"}
    cells_project(tmp_path, names)
    mapping = {"source": "epochs_{cell}.txt", "pointer": "[name={cell}__{col:epoch:03}]/mean",
               "cell_keys": {r: {c: names[(r, c)] for c in ("hidden 1024", "hidden 2048")} for r in ("contrastive", "softmax")}}
    verdict = assess(tmp_path, mapping)
    assert not verdict.accepted and verdict.needs_person


def test_an_object_key_fills_named_parts(tmp_path: Path) -> None:
    _w(tmp_path / "runs" / "a" / "summary.json", [{"method": "M1_home", "f1": 0.8918, "auc": 0.9832}, {"method": "M2_home", "f1": 0.7203, "auc": 0.8816}])
    _w(tmp_path / "runs" / "b" / "summary.json", [{"method": "M3_home", "f1": 0.5838, "auc": 0.8360}, {"method": "M1_home", "f1": 0.1, "auc": 0.2}])
    _w(tmp_path / "report.md", "## Grid\n\n| Run | F1 | AUC |\n|---|---|---|\n| M1-home | 0.8918 | 0.9832 |\n| M2-home | 0.7203 | 0.8816 |\n| M3-home | 0.5838 | 0.8360 |\n")
    mapping = {"source": "runs/{row.run}/summary.json", "pointer": "/[method={row.method}]/{column}", "column_keys": {"F1": "f1", "AUC": "auc"},
               "row_keys": {"M1-home": {"run": "a", "method": "M1_home"}, "M2-home": {"run": "a", "method": "M2_home"},
                            "M3-home": {"run": "b", "method": "M3_home"}}}
    verdict = assess(tmp_path, mapping)
    assert verdict.accepted and verdict.matches == 6


# ---------------------------------------------------------------- what they must not allow
def test_a_record_cannot_be_picked_by_the_reported_number(tmp_path: Path) -> None:
    csv_project(tmp_path)
    by_value = {**CSV, "pointer": "[f1_mean={col:F1}]/{column}"}
    assert "小数" in assess(tmp_path, by_value).reason or "要核对" in assess(tmp_path, by_value).reason
    literal = {**CSV, "pointer": "[dataset={row}][f1_mean=0.679413]/{column}"}
    assert not assess(tmp_path, literal).accepted and "数值" in assess(tmp_path, literal).reason


def test_a_record_cannot_be_picked_by_the_field_it_reads(tmp_path: Path) -> None:
    csv_project(tmp_path)
    verdict = assess(tmp_path, {**CSV, "pointer": "[dataset={row}][f1_mean={row}]/f1_mean"})
    assert not verdict.accepted and "同时被用来选记录" in verdict.reason


def test_a_column_being_checked_cannot_pick_the_record(tmp_path: Path) -> None:
    csv_project(tmp_path)
    mapping = {**CSV, "pointer": "[dataset={row}][negative_ratio={col:m}]/f1_mean", "column_keys": {}}
    verdict = assess(tmp_path, mapping)
    assert not verdict.accepted and "也在要核对的列里" in verdict.reason


def test_one_record_cannot_answer_two_cells(tmp_path: Path) -> None:
    keys = {"M1-home": {"m": "home_M1", "x": "a"}, "M2-home": {"m": "home_M1", "x": "b"}, "M3-home": {"m": "home_M3", "x": "c"}}
    verdict = assess(listed(tmp_path), {**LISTED, "pointer": "/runs/[method={row.m}][seed=42]/{column}", "row_keys": keys})
    assert not verdict.accepted and "两格" in verdict.reason


def test_a_template_that_ignores_the_column_is_rejected(tmp_path: Path) -> None:
    verdict = assess(listed(tmp_path), {**LISTED, "pointer": "/runs/[method={row}][seed=42]/f1"})
    assert not verdict.accepted and "不随列变化" in verdict.reason


def test_rows_told_apart_only_by_another_cell_need_that_cell(tmp_path: Path) -> None:
    """Without {col:m}, two report rows named ml-1m match two CSV rows: no record is unique."""
    verdict = assess(csv_project(tmp_path), {**CSV, "pointer": "[dataset={row}]/{column}"})
    assert not verdict.accepted and verdict.missing == 6


def test_a_rule_finding_is_never_touched_by_a_selector(tmp_path: Path) -> None:
    files, claims, checker = setup(csv_project(tmp_path))
    before = {f.claim_id: f.status for f in checker.findings if f.claim_id and f.status != INSUFFICIENT}
    agent.apply_proposals(checker, claims, [{"table": table_id(claims), "proposal": CSV}])
    after = {f.claim_id: f.status for f in checker.findings if f.claim_id in before}
    assert after == before


def test_read_json_shows_the_names_a_selector_can_use(tmp_path: Path) -> None:
    files, claims, checker = setup(listed(tmp_path))
    shown = agent.Tools(files, checker.index, agent.Limits()).run("read_json", {"path": "out/summary.json", "pointer": "/runs"})
    assert "home_M3" in shown and "[field=value]" in shown


def test_a_cell_key_cannot_be_the_whole_address(tmp_path: Path) -> None:
    """Otherwise every cell could pick any file that happens to hold its number."""
    names = {("contrastive", "hidden 1024"): "contrastive_1024", ("contrastive", "hidden 2048"): "contrastive_2048",
             ("softmax", "hidden 1024"): "softmax_1024_b", ("softmax", "hidden 2048"): "softmax_2048_bb"}
    cells_project(tmp_path, names)
    free = {"source": "{cell.path}", "pointer": "{cell.at}",
            "cell_keys": {r: {c: {"path": f"epochs_{names[(r, c)]}.txt", "at": "line 2/mean"} for c in ("hidden 1024", "hidden 2048")} for r in ("contrastive", "softmax")}}
    assert "固定的部分" in assess(tmp_path, free).reason
    moved = {"source": "x/{cell.path}", "pointer": "[name={cell.name}__010]/mean",
             "cell_keys": {r: {c: {"path": f"../epochs_{names[(r, c)]}.txt", "name": names[(r, c)]} for c in ("hidden 1024", "hidden 2048")} for r in ("contrastive", "softmax")}}
    assert "文件夹" in assess(tmp_path, moved).reason


def test_a_shared_name_is_not_enough_for_a_cell_key(tmp_path: Path) -> None:
    """With one key per row, a name other rows share was believed when several numbers agreed. One key per cell
    fits one number each, so the row needs a name of its own."""
    names = {("contrastive", "hidden 1024"): "loss_1024", ("contrastive", "hidden 2048"): "loss_2048",
             ("softmax", "hidden 1024"): "softmax_loss_1024", ("softmax", "hidden 2048"): "softmax_loss_2048"}
    cells_project(tmp_path, names)
    _w(tmp_path / "report.md", (tmp_path / "report.md").read_text().replace("| contrastive |", "| contrastive loss |").replace("| softmax |", "| softmax loss |"))
    mapping = {"source": "epochs_{cell}.txt", "pointer": "[name={cell}__010]/mean",
               "cell_keys": {f"{r} loss": {c: names[(r, c)] for c in ("hidden 1024", "hidden 2048")} for r in ("contrastive", "softmax")}}
    verdict = assess(tmp_path, mapping)
    assert "contrastive loss" in verdict.needs_person and not verdict.accepted


# ---------------------------------------------------------------- what the model is told when an address finds nothing
VALUES = ("0.7900", "0.7910", "0.7925", "0.7933", "0.7930", "0.7940", "0.7955", "0.7953", "0.79", "0.791")


def told(verdict: agent.Assessment) -> str:
    return json.dumps(verdict.summary(), ensure_ascii=False)


def test_an_address_that_matches_two_lines_says_which_headings_differ(tmp_path: Path) -> None:
    verdict = assess(printed(tmp_path), {**PRINTED, "pointer": "[name={row}__{col:epoch:03}]/{column}"})
    assert verdict.why_missing == {"several": 4}
    assert "scores_test" in told(verdict) and "scores_valid" in told(verdict) and "[block=...]" in told(verdict)


def test_a_printed_table_says_which_fields_it_selects_by(tmp_path: Path) -> None:
    verdict = assess(printed(tmp_path), {**PRINTED, "pointer": "[model_name=lgbm][feature_name={row}__{col:epoch:03}]/{column}"})
    assert verdict.why_missing == {"malformed": 4} and "name and block only" in told(verdict)


def test_text_before_a_selector_is_called_malformed(tmp_path: Path) -> None:
    verdict = assess(printed(tmp_path), {**PRINTED, "pointer": "line [block=scores_test][name={row}__{col:epoch:03}]/{column}"})
    assert verdict.why_missing == {"malformed": 4} and "nothing before the brackets" in told(verdict)


def test_a_list_selector_that_matches_nothing_shows_the_fields_it_could_use(tmp_path: Path) -> None:
    verdict = assess(listed(tmp_path), {**LISTED, "pointer": "/runs/[name={row}][seed=42]/{column}"})
    assert verdict.why_missing == {"none": 6} and "'method'" in told(verdict)


def test_a_csv_address_names_the_columns_it_has(tmp_path: Path) -> None:
    verdict = assess(csv_project(tmp_path), {**CSV, "pointer": "[dataset={row}][m={col:m}]/{column}"})
    assert verdict.why_missing == {"malformed": 6} and "negative_ratio" in told(verdict)


def test_the_explanation_never_carries_a_value(tmp_path: Path) -> None:
    """Saying which numbers differ would invite fitting to the report; saying where an address went wrong does not."""
    printed(tmp_path)
    for pointer in ("[name={row}__{col:epoch:03}]/{column}", "[block=scores_test][name=nope]/{column}", "[block=scores_test][name={row}__{col:epoch:03}]/t_pm"):
        text = told(assess(tmp_path, {**PRINTED, "pointer": pointer}))
        assert not any(v in text for v in VALUES), text


def test_a_line_that_matches_nothing_shows_the_names_there(tmp_path: Path) -> None:
    verdict = assess(printed(tmp_path), {**PRINTED, "pointer": "/[block=scores_test][name=mles_{col:epoch:03}]/{column}"})
    assert verdict.why_missing == {"none": 4} and "contrastive__010" in told(verdict)


def test_the_closest_name_is_shown_first_and_only_from_the_chosen_block(tmp_path: Path) -> None:
    """A single underscore for a double one is what the sixth real run got wrong; the first eight names did not show it."""
    root = printed(tmp_path)
    text = "split_name scores_valid\n          auroc t_pm\n" + "".join(f"lgbm early__{i:03} 0.7{i:03} 0.003\n" for i in range(30))
    (root / "epochs_contrastive.txt").write_text(text + (root / "epochs_contrastive.txt").read_text(encoding="utf-8"), encoding="utf-8")
    verdict = assess(root, {**PRINTED, "pointer": "[block=scores_test][name={row}_{col:epoch:03}]/{column}"})
    first = verdict.summary()["examples"][0]
    assert "are ['contrastive__010'" in first and "early__" not in first


def test_an_unknown_block_is_told_the_headings(tmp_path: Path) -> None:
    verdict = assess(printed(tmp_path), {**PRINTED, "pointer": "[block=test][name={row}__{col:epoch:03}]/{column}"})
    assert "no heading is 'test'" in told(verdict) and "scores_test" in told(verdict)


def test_each_file_gets_its_own_example(tmp_path: Path) -> None:
    verdict = assess(printed(tmp_path), {**PRINTED, "pointer": "[block=scores_test][name=x_{col:epoch:03}]/{column}"})
    examples = verdict.summary()["examples"]
    assert len(examples) == 2 and "epochs_contrastive.txt" in examples[0] and "epochs_softmax.txt" in examples[1]


def test_the_closest_key_of_an_object_is_shown(tmp_path: Path) -> None:
    runs = {f"aaa_{i:02}": {"list": [{"method": "x", "f1": 0.5}]} for i in range(20)} | {"home_M1": {"list": [{"method": "x", "f1": 0.8}]}}
    _w(tmp_path / "s.json", {"runs": runs})
    files = ingest(tmp_path)
    index = locate.build_index(files)
    _, (kind, why) = agent._explain(files, index, "s.json", "/runs/homeM1/list/[method=x]/f1")
    assert kind == "none" and "include ['home_M1'" in why


def test_a_person_is_told_what_the_candidate_record_says_and_the_model_is_not(tmp_path: Path) -> None:
    """The wrong block and the right one used to look the same to the person asked to confirm."""
    root = printed(tmp_path)
    for old, new in (("contrastive", "orig5"), ("softmax", "run6")):
        path = root / f"epochs_{new}.txt"
        path.write_text((root / f"epochs_{old}.txt").read_text(encoding="utf-8").replace(old, new), encoding="utf-8")
        (root / f"epochs_{old}.txt").unlink()
    seen = {}
    for block in ("scores_test", "scores_valid"):
        files, claims, checker = setup(root)
        mapping = {**PRINTED, "pointer": PRINTED["pointer"].replace("scores_test", block), "row_keys": {"contrastive": "orig5", "softmax": "run6"}}
        before = {f.claim_id: f.status for f in checker.findings}
        result = agent.apply_proposals(checker, claims, [{"table": table_id(claims), "proposal": mapping}])[0]
        assert not result["accepted"] and result["rows_needing_a_person"] == ["contrastive", "softmax"]
        assert {f.claim_id: f.status for f in checker.findings} == before
        assert not any(v in json.dumps(result) for v in VALUES)
        seen[block] = [x for f in checker.findings for x in f.facts if x.startswith("模型提出候选")]
    assert len(seen["scores_test"]) == len(seen["scores_valid"]) == 4
    assert all("按报告精度一致。" in x and "4 格按报告精度一致" in x for x in seen["scores_test"])
    assert any("= 0.7925，和报告的 0.7925 按报告精度一致" in x for x in seen["scores_test"])
    assert all("按报告精度不一致" in x and "0 格按报告精度一致" in x for x in seen["scores_valid"])
    assert any("= 0.79，和报告的 0.7925 按报告精度不一致" in x for x in seen["scores_valid"])
