"""Command line entry point.

  python -m researchbridge scan   PROJECT
  python -m researchbridge check  PROJECT [--report FILE ...] [--claims claims.json]
                                          [--agent [--allow-llm-upload] | --agent-replay report.json]
  python -m researchbridge review PROJECT
  python -m researchbridge decide PROJECT (--claim CID --run RUN | --ack FID) --note TEXT
  python -m researchbridge verify-report PROJECT

The project directory is only read. Reports, decisions and the audit log live in the state directory
($RESEARCHBRIDGE_HOME, default <repo>/var/researchbridge/<project>-<hash>/).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from . import agent, llm
from . import report as rpt
from .claims import extract
from .ingest import ingest
from .model import STATUS_ZH
from .resolve import discover_runs
from .verify import run_checks

REPO = Path(__file__).resolve().parents[1]
# Instructions for people or coding agents, not research reports: never mined for claims by default.
REPORT_DIRS = {"docs", "doc", "report", "reports", "paper", "papers", "tables", "results"}
INSTRUCTION_FILES = re.compile(r"^(AGENTS|CLAUDE|CODEX[\w-]*|GEMINI|CONTRIBUTING|CODE_OF_CONDUCT|[\w-]*TASK[\w-]*)\.md$", re.I)


def state_dir(project: Path) -> Path:
    base = Path(os.environ.get("RESEARCHBRIDGE_HOME", REPO / "var" / "researchbridge"))
    tag = hashlib.sha1(str(project.resolve()).encode()).hexdigest()[:8]
    return base / f"{project.resolve().name}-{tag}"


def load_decisions(state: Path) -> dict[str, Any]:
    p = state / "decisions.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def default_reports(files: dict, runs: dict | None = None) -> list[str]:
    """Markdown at the project root, plus Markdown in folders that directly contain runs (experiment folders)."""
    from pathlib import PurePosixPath

    folders = {"."} | {str(PurePosixPath(r.path).parent) for r in (runs or {}).values()}

    def is_report(rel: str, p) -> bool:
        parts = PurePosixPath(rel).parts
        in_docs = len(parts) <= 3 and any(part.lower() in REPORT_DIRS for part in parts[:-1])
        if INSTRUCTION_FILES.match(parts[-1]):
            return False
        if p.artifact.kind == "markdown":
            return str(PurePosixPath(rel).parent) in folders or in_docs
        # LaTeX: only files that hold tables (paper prose is not mined)
        return p.artifact.kind == "latex" and in_docs and any("\\begin{tabular" in l for l in p.lines)

    return sorted(rel for rel, p in files.items() if is_report(rel, p))


def analyse(project: Path, reports: list[str] | None, claims_file: Path | None, decisions: dict[str, Any],
            investigation: Callable[[dict[str, Any], list[Any], Any], dict[str, Any]] | None = None):
    files = ingest(project)
    runs = discover_runs(files)
    reports = reports or default_reports(files, runs)
    missing = [r for r in reports if r not in files]
    if missing:
        raise SystemExit(f"找不到报告文件：{missing}")
    claims, unextracted = extract(files, reports, claims_file)
    checker = run_checks(files, runs, claims, decisions, project.resolve())
    account = investigation(files, claims, checker) if investigation else None
    rep = rpt.build(project, files, runs, claims, unextracted, checker.findings, checker.tools, decisions, reports)
    if account:
        rep["agent"] = account
    return files, claims, rep


def _investigation(args: argparse.Namespace) -> Callable[[dict[str, Any], list[Any], Any], dict[str, Any]] | None:
    """Model calls happen only here, and only with an explicit flag. A replay reads stored proposals and calls nothing."""
    if args.agent_replay:
        stored = json.loads(args.agent_replay.read_text(encoding="utf-8"))
        proposals = stored.get("agent", stored).get("proposals", [])

        def replay(files: dict[str, Any], claims: list[Any], checker: Any) -> dict[str, Any]:
            return {"mode": "replay", "proposals": proposals, "results": agent.apply_proposals(checker, claims, proposals)}
        return replay
    if not args.agent:
        return None

    def live(files: dict[str, Any], claims: list[Any], checker: Any) -> dict[str, Any]:
        if not args.allow_llm_upload:
            raise SystemExit(agent.describe_scope(files, claims, checker))
        try:
            model = llm.open_model(Path(os.environ.get("RESEARCHBRIDGE_HOME", REPO / "var" / "researchbridge")) / "llm_ledger.jsonl")
        except llm.ModelError as e:
            raise SystemExit(str(e)) from None
        account = agent.investigate(files, claims, checker, model)
        account["mode"] = "live"
        account["results"] = agent.apply_proposals(checker, claims, account["proposals"])
        return account
    return live


def cmd_scan(args: argparse.Namespace) -> int:
    files = ingest(args.project)
    runs = discover_runs(files)
    by = Counter(p.artifact.parse_status for p in files.values())
    kinds = Counter(p.artifact.kind for p in files.values())
    print(f"{len(files)} 个文件：" + "，".join(f"{k} {v}" for k, v in sorted(by.items())))
    print("类型：" + "，".join(f"{k} {v}" for k, v in kinds.most_common()))
    for p in files.values():
        if p.artifact.parse_status == "failed" or p.artifact.error:
            print(f"  解析问题 {p.artifact.path}: {p.artifact.error}")
    print(f"{len(runs)} 个运行：")
    for r in sorted(runs.values(), key=lambda r: r.id):
        a = r.attrs
        print(f"  {r.kind:5} {r.id:28} fraction={a.get('fraction')} epoch={a.get('epoch')} "
              f"{'完整' if r.complete else ('部分指标' if r.metrics else '')} {'；'.join(r.notes)[:80]}")
    print("报告候选：" + ", ".join(default_reports(files, runs)))
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    state = state_dir(args.project)
    decisions = load_decisions(state)
    _, _, rep = analyse(args.project, args.report, args.claims, decisions, _investigation(args))
    out = Path(args.out) if args.out else state
    j, m = rpt.write(rep, out)
    state.mkdir(parents=True, exist_ok=True)
    with (state / "runs.jsonl").open("a", encoding="utf-8") as f:  # audit log: when, what, with which inputs
        f.write(json.dumps({"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "command": "check",
                            "project": str(args.project.resolve()), "reports": rep["reports"],
                            "input_fingerprint": rep["input_fingerprint"], "summary": rep["summary"],
                            "output": str(j)}, ensure_ascii=False) + "\n")
    s = rep["summary"]
    print("，".join(f"{STATUS_ZH[k]} {v}" for k, v in s.items()) + f"；需要确认 {len(rep['needs_review'])} 项")
    print(f"报告：{m}\n数据：{j}")
    return 0


def cmd_review(args: argparse.Namespace) -> int:
    j = state_dir(args.project) / "report.json"
    if not j.exists():
        raise SystemExit("还没有报告，请先运行 check")
    rep = json.loads(j.read_text(encoding="utf-8"))
    pending = [f for f in rep["findings"] if f["needs_review"] and f["key"] not in rep["decisions"].get("ack", {})]
    if not pending:
        print("没有待确认的事项")
    for f in pending:
        print(f"{f['id']} [{f['check']}] " + " / ".join(f["facts"]))
        print(f"    建议：{f['action']}")
    print("\n裁定方式：decide PROJECT --claim CID --run RUN_ID --note ...（指定主张对应的运行）"
          "\n          decide PROJECT --ack FID --note ... [--status verified]（确认已知情况）")
    return 0


def cmd_decide(args: argparse.Namespace) -> int:
    """Decisions are stored under stable content keys; the visible ids (C012, F154) are only shortcuts."""
    state = state_dir(args.project)
    state.mkdir(parents=True, exist_ok=True)
    decisions = load_decisions(state)
    j = state / "report.json"
    rep = json.loads(j.read_text(encoding="utf-8")) if j.exists() else {"claims": [], "findings": []}
    at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    if args.status and args.status not in STATUS_ZH:
        raise SystemExit(f"--status 只能是 {', '.join(STATUS_ZH)}")
    if args.claim and args.run:
        claim = next((c for c in rep["claims"] if args.claim in (c["id"], c["key"])), None)
        if claim is None:
            raise SystemExit(f"最新报告中没有主张 {args.claim}，请先运行 check")
        decisions.setdefault("claim_run", {})[claim["key"]] = args.run
        decisions.setdefault("log", []).append({"at": at, "claim": claim["key"], "claim_text": claim["text"][:120],
                                                "run": args.run, "note": args.note})
    elif args.ack:
        finding = next((f for f in rep["findings"] if args.ack in (f["id"], f["key"])), None)
        if finding is None:
            raise SystemExit(f"最新报告中没有发现 {args.ack}，请先运行 check")
        entry = {"note": args.note, "at": at}
        if args.status:
            entry["status"] = args.status
        decisions.setdefault("ack", {})[finding["key"]] = entry
        decisions.setdefault("log", []).append({"at": at, "ack": finding["key"], "check": finding["check"],
                                                "note": args.note, "status": args.status})
    else:
        raise SystemExit("需要 --claim 和 --run，或 --ack")
    (state / "decisions.json").write_text(json.dumps(decisions, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("已记录。重新运行 check 让裁定生效。")
    return 0


def cmd_verify_report(args: argparse.Namespace) -> int:
    state = state_dir(args.project)
    j = state / "report.json"
    if not j.exists():
        raise SystemExit("还没有报告，请先运行 check")
    saved = json.loads(j.read_text(encoding="utf-8"))
    files, claims, _ = analyse(args.project, saved["reports"], None, load_decisions(state))
    problems = rpt.verify_report(j, rpt.fingerprint(files, claims, load_decisions(state)))
    print("报告与当前输入一致" if not problems else "\n".join(problems))
    return 1 if problems else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="researchbridge", description="研究证据与可复现性核验（只读）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("scan", "check", "review", "decide", "verify-report"):
        p = sub.add_parser(name)
        p.add_argument("project", type=Path)
        if name == "check":
            p.add_argument("--report", nargs="*", help="要核验的报告（相对项目根目录）；默认根目录下的 .md")
            p.add_argument("--claims", type=Path, help="补充主张的 JSON 文件")
            p.add_argument("--out", help="报告输出目录（默认状态目录）")
            p.add_argument("--agent", action="store_true", help="让模型调查规则判证据不足的表（默认不调用任何模型）")
            p.add_argument("--allow-llm-upload", action="store_true", help="确认可以把表格和项目文件内容发送给外部模型")
            p.add_argument("--agent-replay", type=Path, help="用已保存的 report.json 或提议重新计算，不调用模型")
        if name == "decide":
            p.add_argument("--claim")
            p.add_argument("--run")
            p.add_argument("--ack")
            p.add_argument("--status", help="人工裁定后的状态，例如 verified（会在报告中注明）")
            p.add_argument("--note", default="")
    args = ap.parse_args(argv)
    if not args.project.is_dir():
        raise SystemExit(f"不是目录：{args.project}")
    return {"scan": cmd_scan, "check": cmd_check, "review": cmd_review, "decide": cmd_decide,
            "verify-report": cmd_verify_report}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
