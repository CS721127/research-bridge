"""Score a checker against hand-labelled claims (transition doc §7).

  python -m researchbridge.evaluate [--labels DIR] [--no-synthetic] [--out DIR]

A label says what a careful person concludes after reading the files, written without looking at the tool's output.
A system is any function (project, reports, overlays) -> report dict, so Phase 2 agents are scored by the same code
as the rule baseline. Decisions are never applied: human review must not improve the score.

Overlays replace lines of a report in memory, so errors can be planted in real reports without writing to the project.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import tempfile
import time
from collections import Counter
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Callable

from . import __version__, agent
from . import report as rpt
from .claims import extract
from .ingest import ingest
from .model import CONFLICTING, INSUFFICIENT, NOT_CHECKED, VERIFIED
from .resolve import discover_runs
from .verify import run_checks

NOT_EXTRACTED = "not_extracted"
SEVERITY = [CONFLICTING, INSUFFICIENT, NOT_CHECKED, VERIFIED]  # a claim with several findings takes the first listed
NUMERIC_KINDS = {"table_value", "metric", "count", "best_epoch"}

System = Callable[[Path, list[str], list[dict[str, Any]]], dict[str, Any]]


def predict_rules(project: Path, reports: list[str], overlays: list[dict[str, Any]]) -> dict[str, Any]:
    """The deterministic baseline."""
    files = ingest(project)
    for o in overlays:
        lines = files[o["path"]].lines
        if lines[o["line"] - 1] != o["old"]:
            raise ValueError(f"覆盖内容与文件不符：{o['path']}:{o['line']}")
        lines[o["line"] - 1] = o["new"]
    runs = discover_runs(files)
    claims, unextracted = extract(files, reports)
    checker = run_checks(files, runs, claims, {}, project)
    return rpt.build(project, files, runs, claims, unextracted, checker.findings, checker.tools, {}, reports)


def predict_replay(stored: Path) -> System:
    """The rules plus a model's stored proposals: <stored>/<project folder>.json holds a report or a list of proposals.

    Nothing here calls a model. Scoring and re-scoring an investigation is free and gives the same result every time."""

    def system(project: Path, reports: list[str], overlays: list[dict[str, Any]]) -> dict[str, Any]:
        path = stored / f"{project.name}.json"
        files = ingest(project)
        for o in overlays:
            files[o["path"]].lines[o["line"] - 1] = o["new"]
        runs = discover_runs(files)
        claims, unextracted = extract(files, reports)
        checker = run_checks(files, runs, claims, {}, project)
        results = None
        if path.is_file():
            data = json.loads(path.read_text(encoding="utf-8"))
            results = agent.apply_proposals(checker, claims, data.get("agent", data).get("proposals", []))
        rep = rpt.build(project, files, runs, claims, unextracted, checker.findings, checker.tools, {}, reports)
        if results is not None:
            rep["agent"] = {"mode": "replay", "results": results}
        return rep
    return system


def _norm(text: Any) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[*`$]", "", str(text))).strip().lower()


def _number(x: Any) -> Decimal | None:
    """The first number in a cell, whatever markup surrounds it (**0.91**, \\textbf{0.91}, 85.3%)."""
    m = re.search(r"[-−+]?(?:\d+(?:\.\d+)?|\.\d+)", str(x).replace(",", ""))
    try:
        return Decimal(m[0].replace("−", "-")) if m else None
    except InvalidOperation:
        return None


def _same_number(a: Any, b: Any) -> bool:
    x, y = _number(a), _number(b)
    return x is not None and x == y


def find_claims(rep: dict[str, Any], case: dict[str, Any]) -> list[dict[str, Any]]:
    """A labelled table cell can hold several numbers, and each is its own claim. Non-table cases have one."""
    first = find_claim(rep, case)
    if first is None or first["kind"] != "table_value" or "part" not in first["context"]:
        return [first] if first else []
    return [c for c in rep["claims"] if c["locator"]["path"] == case["report"] and c["locator"]["line"] == case["line"]
            and c["kind"] == "table_value" and c["context"].get("cell") == case["col"]]


def find_claim(rep: dict[str, Any], case: dict[str, Any]) -> dict[str, Any] | None:
    for c in rep["claims"]:
        if c["locator"]["path"] != case["report"] or c["locator"]["line"] != case["line"]:
            continue
        if case.get("metric"):
            if c["kind"] == case.get("kind", "metric") and c.get("metric") == case["metric"]:
                return c
        elif case.get("kind") == "best_epoch":
            if c["kind"] == "best_epoch":
                return c
        elif c["kind"] == "table_value" and c["context"].get("cell", c["context"].get("col")) == case["col"]:
            return c
    return None


def _status(rep: dict[str, Any], claims: list[dict[str, Any]]) -> tuple[str, list[dict[str, Any]]]:
    """The cell's status is its worst number's: every number must be supported for the cell to be verified."""
    if not claims:
        return NOT_EXTRACTED, []
    ids = {c["id"] for c in claims}
    found = [f for f in rep["findings"] if f["claim_id"] in ids]
    if len({f["claim_id"] for f in found}) < len(ids):
        return NOT_CHECKED, found
    return next(s for s in SEVERITY if any(f["status"] == s for f in found)), found


def _fields_ok(case: dict[str, Any], claim: dict[str, Any]) -> bool:
    if "value" in case and not _same_number(case["value"], claim.get("display") or claim.get("value")):
        return False
    if "row" in case and _norm(case["row"]) != _norm(claim["context"].get("row", "")):
        return False
    return "column" not in case or _norm(case["column"]) == _norm(claim["context"].get("column", ""))


def _cited(case: dict[str, Any], findings: list[dict[str, Any]]) -> bool:
    """Does every number in the cell point at a location the label accepts as the source?"""
    by_claim: dict[str, list[dict[str, Any]]] = {}
    for f in findings:
        by_claim.setdefault(f.get("claim_id", ""), []).append(f)
    return bool(by_claim) and all(_any_cited(case, fs) for fs in by_claim.values())


def _any_cited(case: dict[str, Any], findings: list[dict[str, Any]]) -> bool:
    for f in findings:
        for e in f["evidence"]:
            loc = e["locator"]
            if loc["path"] == case["report"]:
                continue
            for s in case["sources"]:
                if loc["path"] == s["path"] and all(s.get(k) is None or s[k] == loc.get(k) for k in ("pointer", "page")):
                    return True
    return False


def _predicted_run(rep: dict[str, Any], findings: list[dict[str, Any]]) -> str | None:
    folders = {r["path"]: r["path"].rstrip("/").split("/")[-1] for r in rep["runs"]}
    for f in findings:
        for e in f["evidence"]:
            for path, name in folders.items():
                if e["locator"]["path"].startswith(path + "/"):
                    return name
    return None


def score_project(project: dict[str, Any], system: System) -> list[dict[str, Any]]:
    start = time.perf_counter()
    rep = system(Path(project["project"]), project["reports"], project.get("overlays", []))
    seconds = time.perf_counter() - start
    rows, used = [], set()
    for case in project["cases"]:
        claims = find_claims(rep, case)
        claim = claims[0] if claims else None
        pred, findings = _status(rep, claims)
        used.update(c["id"] for c in claims)
        row = {"id": case["id"], "truth": case["truth"], "pred": pred, "tag": case.get("tag", ""),
               "origin": project["origin"], "split": project["split"], "project": project["name"],
               "extracted": claim is not None, "fields_ok": bool(claim) and _fields_ok(case, claim),
               "needs_review": any(f["needs_review"] for f in findings), "basis": case.get("basis", "")}
        if case.get("sources"):
            row["cited"] = _cited(case, findings)
        if "run" in case:
            row["true_run"], row["pred_run"] = case["run"], _predicted_run(rep, findings)
        rows.append(row)
    if rows:
        rows[0]["project_seconds"] = seconds
        if project.get("exhaustive"):
            reports = set(project["reports"])
            rows[0]["spurious"] = sum(1 for c in rep["claims"] if c["kind"] in NUMERIC_KINDS and c["id"] not in used
                                      and c["locator"]["path"] in reports)
    return rows


def wilson_upper(hits: int, n: int, z: float = 1.96) -> float | None:
    """Upper end of the 95% Wilson interval: with few cases, zero observed errors still leaves room for many."""
    if n == 0:
        return None
    p = hits / n
    return (p + z * z / (2 * n) + z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))) / (1 + z * z / n)


def _ratio(a: int, b: int) -> float | None:
    return a / b if b else None


def metrics(rows: list[dict[str, Any]]) -> dict[str, Any]:
    pairs = Counter((r["truth"], r["pred"]) for r in rows)
    truth = Counter(r["truth"] for r in rows)
    pred = Counter(r["pred"] for r in rows)
    negatives = sum(n for t, n in truth.items() if t != VERIFIED)
    false_verified = sum(n for (t, p), n in pairs.items() if p == VERIFIED and t != VERIFIED)
    extracted = [r for r in rows if r["extracted"]]
    cited = [r for r in rows if r["pred"] == VERIFIED and r["truth"] == VERIFIED and "cited" in r]
    runs = [r for r in rows if "true_run" in r]
    predicted_runs = [r for r in runs if r["pred_run"]]
    true_runs = [r for r in runs if r["true_run"]]
    right_runs = [r for r in runs if r["true_run"] and r["pred_run"] == r["true_run"]]
    return {
        "cases": len(rows),
        "truth": dict(sorted(truth.items())),
        "confusion": {f"{t} -> {p}": n for (t, p), n in sorted(pairs.items())},
        "extraction_recall": _ratio(len(extracted), len(rows)),
        "field_accuracy": _ratio(sum(r["fields_ok"] for r in extracted), len(extracted)),
        "spurious_claims": sum(r.get("spurious", 0) for r in rows),
        "status_accuracy": _ratio(sum(r["truth"] == r["pred"] for r in rows), len(rows)),
        "false_verified": false_verified,
        "negatives": negatives,
        "false_verified_rate": _ratio(false_verified, negatives),
        "false_verified_rate_upper95": wilson_upper(false_verified, negatives),
        "verified_precision": _ratio(pairs[(VERIFIED, VERIFIED)], pred[VERIFIED]),
        "verified_recall": _ratio(pairs[(VERIFIED, VERIFIED)], truth[VERIFIED]),
        "conflict_precision": _ratio(pairs[(CONFLICTING, CONFLICTING)], pred[CONFLICTING]),
        "conflict_recall": _ratio(pairs[(CONFLICTING, CONFLICTING)], truth[CONFLICTING]),
        "false_conflicts": pairs[(VERIFIED, CONFLICTING)],
        "citation_accuracy": _ratio(sum(r["cited"] for r in cited), len(cited)),
        "citation_checked": len(cited),
        "run_match_precision": _ratio(sum(r["pred_run"] == r["true_run"] for r in predicted_runs), len(predicted_runs)),
        "run_match_recall": _ratio(len(right_runs), len(true_runs)),
        "run_cases": len(runs),
        "intervention_rate": _ratio(sum(r["needs_review"] for r in rows), len(rows)),
        "seconds": round(sum(r.get("project_seconds", 0.0) for r in rows), 2),
        "model_cost": 0,
    }


def by_tag(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    tags: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        tags.setdefault(r["tag"] or "(无)", []).append(r)
    out = []
    for tag, rs in sorted(tags.items()):
        out.append({"tag": tag, "cases": len(rs), "truth": dict(Counter(r["truth"] for r in rs).most_common()),
                    "right": sum(r["truth"] == r["pred"] for r in rs),
                    "preds": dict(Counter(r["pred"] for r in rs).most_common())})
    return out


def _fmt(x: Any, key: str = "") -> str:
    if x is None:
        return "—"
    if key == "seconds":
        return f"{x:.1f}"
    return f"{x:.1%}" if isinstance(x, float) else str(x)


METRIC_ROWS = [
    ("案例数", "cases"), ("主张抽取召回", "extraction_recall"), ("字段抽取正确率", "field_accuracy"), ("多余数值主张", "spurious_claims"),
    ("状态正确率", "status_accuracy"), ("错误肯定数", "false_verified"), ("非“已验证”案例数", "negatives"),
    ("错误肯定率", "false_verified_rate"), ("错误肯定率 95% 上界", "false_verified_rate_upper95"),
    ("已验证 precision", "verified_precision"), ("已验证 recall", "verified_recall"),
    ("冲突 precision", "conflict_precision"), ("冲突 recall", "conflict_recall"), ("错报冲突数", "false_conflicts"),
    ("证据引用准确率", "citation_accuracy"), ("其中可核对引用数", "citation_checked"),
    ("实验匹配 precision", "run_match_precision"), ("实验匹配 recall", "run_match_recall"), ("其中运行匹配案例数", "run_cases"),
    ("人工干预率", "intervention_rate"), ("处理时间（秒）", "seconds"), ("模型费用", "model_cost"),
]


def render(result: dict[str, Any]) -> str:
    groups = result["groups"]
    out = [f"# ResearchBridge 案例集评测：{result['system']}", "", f"工具版本 {result['version']}。标注早于工具输出；不应用任何人工裁定。", "",
           "| 指标 | " + " | ".join(groups) + " |", "|---|" + "---:|" * len(groups)]
    for label, key in METRIC_ROWS:
        out.append(f"| {label} | " + " | ".join(_fmt(groups[g][key], key) for g in groups) + " |")
    out += ["", "## 按场景", "", "| 场景 | 真实状态 | 案例 | 正确 | 工具判定 |", "|---|---|---:|---:|---|"]
    for t in result["by_tag"]:
        out.append(f"| {t['tag']} | {'，'.join(f'{k} {v}' for k, v in t['truth'].items())} | {t['cases']} | {t['right']} | "
                   + "，".join(f"{k} {v}" for k, v in t["preds"].items()) + " |")
    return "\n".join(out) + "\n"


def evaluate(projects: list[dict[str, Any]], system: System, name: str = "rules") -> dict[str, Any]:
    rows = [r for p in projects for r in score_project(p, system)]
    groups = {"全部": rows}
    for split in sorted({r["split"] for r in rows}):
        for origin in sorted({r["origin"] for r in rows if r["split"] == split}):
            groups[f"{origin}/{split}"] = [r for r in rows if r["split"] == split and r["origin"] == origin]
    return {"system": name, "version": __version__, "groups": {k: metrics(v) for k, v in groups.items()},
            "by_tag": by_tag(rows), "rows": rows}


def load_labels(directory: Path) -> list[dict[str, Any]]:
    """Real-project labels stay out of the repository: they quote private research results."""
    out = []
    for path in sorted(directory.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        out += data if isinstance(data, list) else [data]
    return out


def main() -> int:
    from .evals import synthetic

    ap = argparse.ArgumentParser(prog="researchbridge.evaluate")
    ap.add_argument("--labels", type=Path, default=Path(__file__).resolve().parents[1] / "var/researchbridge/labels")
    ap.add_argument("--no-synthetic", action="store_true")
    ap.add_argument("--out", type=Path, default=Path(__file__).resolve().parents[1] / "var/researchbridge/eval")
    ap.add_argument("--proposals", type=Path, help="目录，内含 <项目文件夹名>.json：加上模型保存的提议后打分，不调用模型")
    args = ap.parse_args()
    name = "agent" if args.proposals else "rules"
    with tempfile.TemporaryDirectory() as tmp:
        projects = [] if args.no_synthetic else synthetic.build(Path(tmp))
        if args.labels.is_dir():
            projects += load_labels(args.labels)
        result = evaluate(projects, predict_replay(args.proposals) if args.proposals else predict_rules, name)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / f"{name}.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md = render(result)
    (args.out / f"{name}.md").write_text(md, encoding="utf-8")
    print(md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
