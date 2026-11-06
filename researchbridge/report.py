"""Markdown + JSON reports with an evidence index, and a check that a report still matches its inputs.

The report body contains no timestamps: the same files, claims and decisions give byte-identical output.
When a check ran is recorded separately in runs.jsonl (the audit log).
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any

from . import __version__
from .ingest import Parsed
from .model import (CONFLICTING, INSUFFICIENT, NOT_CHECKED, STATUS_ZH, VERIFIED, Claim, Finding, Locator, Run,
                    to_jsonable)

ORDER = [CONFLICTING, INSUFFICIENT, NOT_CHECKED, VERIFIED]


def fingerprint(files: dict[str, Parsed], claims: list[Claim], decisions: dict[str, Any]) -> str:
    h = hashlib.sha256()
    for rel, p in sorted(files.items()):
        h.update(f"{rel}\0{p.artifact.sha256 or p.artifact.size}\0".encode())
    h.update(json.dumps(to_jsonable(claims), sort_keys=True, ensure_ascii=False).encode())
    h.update(json.dumps(decisions, sort_keys=True, ensure_ascii=False).encode())
    h.update(__version__.encode())
    return h.hexdigest()


def build(project: Path, files: dict[str, Parsed], runs: dict[str, Run], claims: list[Claim],
          unextracted: list[Locator], findings: list[Finding], tools: list, decisions: dict[str, Any],
          reports: list[str]) -> dict[str, Any]:
    arts = [p.artifact for p in files.values()]
    return {
        "tool": f"researchbridge {__version__}",
        "project": project.name,
        "input_fingerprint": fingerprint(files, claims, decisions),
        "reports": reports,
        "artifacts": {"total": len(arts), "by_status": dict(sorted(Counter(a.parse_status for a in arts).items()))},
        "summary": {s: sum(1 for f in findings if f.status == s) for s in ORDER},
        "needs_review": [f.id for f in findings if f.needs_review],
        "claims": to_jsonable(claims),
        "unextracted": to_jsonable(unextracted),
        "findings": to_jsonable(findings),
        "runs": to_jsonable(sorted(runs.values(), key=lambda r: r.id)),
        "decisions": decisions,
        "tool_executions": to_jsonable(tools),
        "artifact_index": to_jsonable(sorted(arts, key=lambda a: a.path)),
    }


def render_md(rep: dict[str, Any]) -> str:
    claims = {c["id"]: c for c in rep["claims"]}
    s = rep["summary"]
    out = [f"# ResearchBridge 核验报告：{rep['project']}", "",
           f"{rep['tool']} · 输入指纹 `{rep['input_fingerprint'][:16]}` · 核验的报告：{', '.join(rep['reports'])}", "",
           f"文件 {rep['artifacts']['total']} 个（" + "，".join(f"{k} {v}" for k, v in rep["artifacts"]["by_status"].items()) + "）。"
           "研究目录只读，未做任何修改。", "",
           "## 结论概览", "",
           "| 状态 | 数量 |", "|---|---|"]
    out += [f"| {STATUS_ZH[k]} | {s[k]} |" for k in ORDER]
    out += ["", "“已验证”表示报告内容与本目录中的原始运行记录一致并通过了确定性检查，不等于实验已被复现。", ""]

    review = [f for f in rep["findings"] if f["needs_review"]]
    if review:
        out += ["## 需要你确认", ""]
        for f in review:
            out += _finding_md(f, claims)
    for status in (CONFLICTING, INSUFFICIENT, NOT_CHECKED):
        group = [f for f in rep["findings"] if f["status"] == status and not f["needs_review"]]
        if group:
            out += [f"## {STATUS_ZH[status]}", ""]
            cells = [f for f in group if f["check"] == "table_value" and status == INSUFFICIENT]
            for f in group:
                if f not in cells:
                    out += _finding_md(f, claims)
            out += _unlocated_tables(cells, claims)

    verified = [f for f in rep["findings"] if f["status"] == VERIFIED]
    metric_rows = [f for f in verified if f["check"] in ("metric_value", "table_value")]
    if metric_rows:
        out += ["## 已验证：指标数值", "",
                "| 主张位置 | 指标 | 报告值 | 运行记录 | 原始值 | 逐篇重算 |", "|---|---|---|---|---|---|"]
        for f in metric_rows:
            c = claims[f["claim_id"]]
            prim = next((e for e in f["evidence"] if e["role"] in ("primary", "secondary") and e["locator"]["pointer"]), None)
            rec = next((e for e in f["evidence"] if e["role"] == "recomputed"), None)
            name = f"{c['context']['row']} · {c['metric']}" if c["kind"] == "table_value" else c["metric"]
            out.append(f"| {_loc(c['locator'])} | {name} | {c.get('display') or f['evidence'][0]['value']} | "
                       f"{_loc(prim['locator']) if prim else '—'} | {_num(prim['value']) if prim else '—'} | "
                       f"{'一致' if rec else ('—' if c['kind'] == 'table_value' else '未重算')} |")
        out.append("")
    others = [f for f in verified if f["check"] not in ("metric_value", "table_value")]
    if others:
        out += ["## 已验证：其他检查", ""]
        for f in others:
            out += _finding_md(f, claims, brief=True)

    if rep["unextracted"]:
        out += ["## 未抽取为主张的陈述（尚未检查）", ""]
        out += [f"- {_loc(l)}：{(l.get('text') or '')[:120]}" for l in rep["unextracted"]] + [""]

    if rep.get("agent"):
        a = rep["agent"]
        accepted = sum(1 for r in a.get("results", []) if r.get("accepted"))
        out += ["## 模型调查", "", "模型只提出对应关系，所有状态由代码比较数值后决定。提议保存在 JSON 中，可用 `--agent-replay` 不调用模型重新计算。", ""]
        if a.get("mode") == "live":
            out += [f"- 模型 {a.get('model')}：{a.get('requests', 0)} 次请求，输入 {a.get('input_tokens', 0)} 词元，输出 {a.get('output_tokens', 0)} 词元，"
                    f"发送约 {a.get('chars_sent', 0)} 字符，读取 {len(a.get('files_read', {}))} 个文件，耗时 {a.get('seconds', 0)} 秒，结束原因 {a.get('stop')}。"]
        else:
            out += ["- 这次由保存的提议重新计算，没有调用模型。"]
        out += [f"- 提议 {len(a.get('results', []))} 个，接受 {accepted} 个。", ""]
        out += [f"- {r.get('table')}：{'接受' if r.get('accepted') else '拒绝'}，{r.get('reason')}" for r in a.get("results", [])] + [""]

    out += ["## 运行清单", "", "| 运行 | 类型 | 训练比例 | 轮次 | 指标 | 备注 |", "|---|---|---|---|---|---|"]
    for r in rep["runs"]:
        a = r["attrs"]
        out.append(f"| {r['id']} | {r['kind']} | {a.get('fraction', '—')} | {a.get('epoch', '—')} | "
                   f"{'完整' if r['complete'] else ('部分' if r['metrics'] else '—')} | {'；'.join(r['notes'])[:80]} |")
    tools = Counter(t["tool"] for t in rep["tool_executions"])
    failed = [t for t in rep["tool_executions"] if not t["ok"]]
    out += ["", "## 工具执行", "",
            "共 " + str(len(rep["tool_executions"])) + " 次：" + "，".join(f"{k} {v}" for k, v in sorted(tools.items()))
            + (f"；失败 {len(failed)} 次" if failed else "；无失败") + "。完整参数与结果见 JSON 报告。", ""]
    if rep["decisions"]:
        by_key = {c["key"]: c for c in rep["claims"]}
        fby_key = {f["key"]: f for f in rep["findings"]}
        out += ["## 人工裁定", ""]
        for key, run in sorted(rep["decisions"].get("claim_run", {}).items()):
            c = by_key.get(key)
            out.append(f"- 主张 {c['id'] + ' ' + _loc(c['locator']) if c else key + '（当前报告中已无此主张）'} 对应运行 {run}")
        for key, d in sorted(rep["decisions"].get("ack", {}).items()):
            f = fby_key.get(key)
            label = f"{f['id']} {f['check']}" if f else f"{key}（当前报告中已无此发现）"
            out.append(f"- {label}：{d.get('note', '')}" + (f"（状态定为{STATUS_ZH.get(d['status'], d['status'])}）" if d.get("status") else ""))
        out.append("")
    out += ["## 局限", "",
            "- 主张由规则从报告表格和固定句式中抽取；未抽取的陈述列在上方，没有被检查。",
            "- 表格列与结果字段的对应关系由多行数值推断。列标题只用一个小词表核对划分和常见指标名；词表以外的列（如“风格增益”）两列整体互换时，映射会跟随数值，不会报错。",
            "- 转置表（列是模型、行是指标）只做验证：数字对不上时判证据不足，不判冲突。",
            "- 数值核对不判断报告说的对象是否正确：例如报告说是评审人 A 的评分，而相符的文件其实属于评审人 B。",
            "- 只核对本目录内的记录：找不到证据不代表结果错误，也不能排除目录外存在其他记录。",
            "- 没有重新训练或重新运行评估；“逐篇重算”只是用已保存的逐篇计数重新计算指标。", ""]
    return "\n".join(out)


def _finding_md(f: dict[str, Any], claims: dict[str, Any], brief: bool = False) -> list[str]:
    c = claims.get(f["claim_id"]) if f["claim_id"] else None
    head = f"**{f['id']} · {STATUS_ZH[f['status']]} · {f['check']}**" + (f" — 主张 {c['id']}，{_loc(c['locator'])}" if c else "（项目级检查）")
    lines = [head, ""]
    lines += [f"- 事实：{x}" for x in f["facts"] if x]
    if f["inference"]:
        lines.append(f"- 判断：{f['inference']}")
    if f["action"] and not brief:
        lines.append(f"- 建议：{f['action']}")
    ev = [e for e in f["evidence"] if e["locator"]["path"] != (c["locator"]["path"] if c else None) or e["locator"]["pointer"]]
    if ev and not brief:
        lines.append("- 证据：" + "；".join(f"{_loc(e['locator'])}" + (f"（{e['role']}）" if e["role"] != "primary" else "")
                                       + (f" sha256 {e['sha256'][:12]}" if e.get("sha256") else "") for e in ev[:4]))
    return lines + [""]


def _unlocated_tables(cells: list[dict[str, Any]], claims: dict[str, Any]) -> list[str]:
    """Table cells without a source, one line per table: the table is what a reader acts on, not each cell."""
    tables: dict[str, list[dict[str, Any]]] = {}
    for f in cells:
        tables.setdefault(claims[f["claim_id"]]["context"]["table"], []).append(f)
    if not tables:
        return []
    out = ["**未能定位来源的表格单元格**（逐格结果见 JSON 报告）", ""]
    for table, fs in sorted(tables.items()):
        cs = [claims[f["claim_id"]] for f in fs]
        lines = sorted(c["locator"]["line"] for c in cs)
        sample = "；".join(f"{c['context']['row']} · {c['metric']} = {c.get('display')}" for c in cs[:2])
        out.append(f"- {table}（第 {lines[0]}–{lines[-1]} 行）：{len(fs)} 格，例如 {sample}。{fs[0]['inference']}")
    return out + [""]


def _loc(l: dict[str, Any]) -> str:
    return Locator(**{k: l.get(k) for k in ("path", "line", "pointer", "cell", "page", "text")}).short()


def _num(v: Any) -> str:
    return f"{v:.6g}" if isinstance(v, float) else str(v)


def write(rep: dict[str, Any], out_dir: Path) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    j, m = out_dir / "report.json", out_dir / "report.md"
    j.write_text(json.dumps(rep, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    m.write_text(render_md(rep), encoding="utf-8")
    return j, m


def verify_report(report_json: Path, current_fingerprint: str) -> list[str]:
    """Problems with a saved report: inputs changed since, or the Markdown no longer matches the JSON."""
    rep = json.loads(report_json.read_text(encoding="utf-8"))
    problems = []
    if rep["input_fingerprint"] != current_fingerprint:
        problems.append("研究目录、主张或裁定在报告生成后发生了变化，报告已过期")
    md = report_json.with_name("report.md")
    if not md.exists() or md.read_text(encoding="utf-8") != render_md(rep):
        problems.append("report.md 与 report.json 不一致（可能被手动修改）")
    counted = {s: sum(1 for f in rep["findings"] if f["status"] == s) for s in ORDER}
    if counted != rep["summary"]:
        problems.append("报告摘要与逐项发现的数量不一致")
    return problems
