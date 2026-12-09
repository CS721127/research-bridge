"""Deterministic checks: claims against runs, and project-level consistency checks.

Status rules (transition doc §3):
  verified              a matching raw run record exists and the deterministic check passes
  conflicting           two locatable sources give incompatible records for the same thing
  insufficient_evidence the claim may be right, but the material to check it is missing or ambiguous
  not_checked           material exists but no check was run (e.g. a statement the extractor cannot parse)
Absence of evidence is reported as insufficient, never as conflicting.
"""

from __future__ import annotations

import hashlib
import re
import statistics
import zipfile
from collections import Counter
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path, PurePosixPath
from typing import Any, Callable

from .ingest import Parsed
from .model import (CONFLICTING, INSUFFICIENT, NOT_CHECKED, STATUS_ZH, VERIFIED, Claim, Evidence, Finding, Locator,
                    Run, ToolExecution)
from . import locate
from .claims import parse_number
from .resolve import basename

COMPARABLE_KEYS = ("model", "revision", "script_sha256", "protocol", "seed", "inference_precision", "generation_settings")
ITEM_FILES = {"predictions": "predictions.jsonl", "error_details": "error_details.json",
              "verification": "verification.json"}


class Checker:
    def __init__(self, files: dict[str, Parsed], runs: dict[str, Run], decisions: dict[str, Any] | None = None,
                 root: Path | None = None):
        self.files = files
        self.runs = runs
        self.root = root  # absolute project path, needed only to hash large files on demand
        self.decisions = decisions or {}
        # Runs are referenced by folder name from other files (often with another machine's absolute path).
        self.by_name: dict[str, list[Run]] = {}
        for r in runs.values():
            self.by_name.setdefault(PurePosixPath(r.path).name, []).append(r)
        parents = Counter(str(PurePosixPath(r.path).parent) for r in runs.values() if r.kind == "eval")
        self.exp_dir = parents.most_common(1)[0][0] if parents else "."  # the experiment's own folder
        self.selected = self._selections()
        self.findings: list[Finding] = []
        self.tools: list[ToolExecution] = []
        self.excluded: set[float] = set()
        self._field_notes: dict[str, list[str]] = {}
        self._subject = ""  # what the current project-level check is about (part of the finding's stable key)
        self.index: locate.Index | None = None
        self.col_maps: dict[tuple[str, int], dict[str, Any]] = {}
        self.keyed: dict[str, dict[str, Any]] = {}
        self.columns: dict[tuple[str, Any], list[Claim]] = {}  # every cell of a table column, for checks across rows
        self.pivots: dict[str, dict[str, Any]] = {}
        self.derived: dict[tuple[str, int], dict[str, Any]] = {}
        self.aggregates: dict[tuple[str, int], dict[str, Any]] = {}
        self.plan = self._find_plan()

    # ------------------------------------------------------------ helpers
    def tool(self, name: str, args: dict[str, Any], fn: Callable[[], Any],
             record: Callable[[Any], Any] | None = None) -> Any:
        """Run one read-only check and keep a trace of it (arguments, result or error)."""
        try:
            result = fn()
            self.tools.append(ToolExecution(name, args, record(result) if record else _summ(result)))
            return result
        except Exception as e:
            self.tools.append(ToolExecution(name, args, None, ok=False, error=f"{type(e).__name__}: {e}"))
            return None

    def add(self, claim: Claim | None, check: str, status: str, facts: list[str], inference: str = "",
            action: str = "", evidence: list[Evidence] | None = None, severity: str | None = None,
            needs_review: bool = False, subject: str = "") -> Finding:
        subject = subject or self._subject
        key = f"{check}:{claim.key}" if claim else f"{check}:{subject or (facts[0] if facts else '')}"
        decided = self.decisions.get("ack", {}).get(key)
        if decided:
            # A human decision is shown, never applied silently: the original status stays in the record.
            facts = facts + [f"人工裁定（{decided.get('at', '')}）：{decided.get('note', '')}"]
            if decided.get("status") and decided["status"] != status:
                facts.append(f"状态由“{STATUS_ZH[status]}”改为“{STATUS_ZH[decided['status']]}”（依据人工裁定）")
                status = decided["status"]
            inference = (inference + " " if inference else "") + "此项已由人工裁定处理（见上）。"
            needs_review = False
        sev = severity if severity and not decided else {CONFLICTING: "error", INSUFFICIENT: "warning"}.get(status, "info")
        f = Finding(id=f"F{len(self.findings) + 1:03d}", claim_id=claim.id if claim else None, check=check,
                    status=status, facts=facts, inference=inference, action=action, evidence=evidence or [],
                    severity=sev, needs_review=needs_review, key=key, decided=decided)
        self.findings.append(f)
        return f

    def sha(self, path: str) -> str | None:
        p = self.files.get(path)
        return p.artifact.sha256 if p else None

    def ev(self, path: str, value: Any = None, role: str = "primary", **loc: Any) -> Evidence:
        return Evidence(Locator(path, **loc), value=value, sha256=self.sha(path), role=role)

    def in_exp(self, rel: str) -> bool:
        return self.exp_dir == "." or rel.startswith(self.exp_dir + "/")

    def exp_path(self, rel: str) -> str:
        return rel if self.exp_dir == "." else f"{self.exp_dir}/{rel}"

    def _find_plan(self) -> dict[str, Any]:
        """The plan in the experiment's own folder (not some other plan elsewhere in a larger tree)."""
        for name in ("plan.json", "protocol.json"):
            p = self.files.get(self.exp_path(name))
            if p is not None and isinstance(p.data, dict) and ("candidate_epochs" in p.data or "epochs" in p.data):
                return {**p.data, "_path": p.artifact.path}
        return {}

    def run_by_name(self, name: str) -> Run | None:
        found = self.by_name.get(name, [])
        return found[0] if len(found) == 1 else None

    def hash_file(self, rel: str) -> str | None:
        """SHA-256 of a file; large binaries are only listed at ingest, so hash them here when a record needs it."""
        p = self.files.get(rel)
        if p is not None and p.artifact.sha256:
            return p.artifact.sha256
        if self.root is None:
            return None
        h = hashlib.sha256()
        with open(self.root / rel, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()

    def _selections(self) -> list[dict[str, Any]]:
        """Records that name a selected checkpoint and the hash of its weights (e.g. selection_info.json)."""
        out = []
        for rel in sorted(self.files):
            d = self.files[rel].data
            if isinstance(d, dict) and "checkpoint" in d and "weight_sha256" in d:
                folder = str(PurePosixPath(rel).parent)
                weights = [w for w in self.files if str(PurePosixPath(w).parent) == folder
                           and w.endswith(("adapter_model.safetensors", "model.safetensors", "pytorch_model.bin"))]
                frac = d.get("fraction")
                try:
                    frac = float(frac)
                    frac = frac / 100 if frac > 1 else frac
                except (TypeError, ValueError):
                    frac = None
                out.append({"path": rel, "record": d, "fraction": frac, "epoch": d.get("epoch"),
                            "checkpoint": str(d["checkpoint"]), "weights": weights[0] if weights else None})
        return out

    def eval_runs(self, fraction: float | None = None, epoch: int | None = None) -> list[Run]:
        out = []
        for r in self.runs.values():
            if r.kind != "eval":
                continue
            if fraction is not None and abs(float(r.attrs.get("fraction", -1)) - fraction) > 1e-9:
                continue
            if epoch is not None and r.attrs.get("epoch") != epoch:
                continue
            out.append(r)
        return out

    def resolve_run(self, claim: Claim, candidates: list[Run]) -> tuple[Run | None, str | None]:
        chosen = self.decisions.get("claim_run", {}).get(claim.key)
        if chosen:
            run = next((r for r in candidates if r.id == chosen), None)
            return (run, None) if run else (None, f"人工指定的运行 {chosen} 不在候选中")
        if not candidates:
            return None, "未找到对应的评估运行"
        if len(candidates) > 1:
            return None, "有多个候选运行：" + "、".join(r.id for r in candidates)
        return candidates[0], None

    # ----------------------------------------------------------- recompute
    def recompute(self, run: Run) -> dict[str, Any] | None:
        """Micro P/R/F1 from per-document tp/fp/fn in predictions.jsonl, if the file has them."""
        p = self.files.get(f"{run.path}/predictions.jsonl")
        if p is None or not isinstance(p.data, list) or not p.data:
            return None
        if p.jsonl_errors:
            return {"error": f"predictions.jsonl 有 {len(p.jsonl_errors)} 行无法解析"}
        recs = [r for _, r in p.data]
        if not all(all(k in r for k in ("tp", "fp", "fn")) for r in recs):
            return None
        tp, fp, fn = (sum(int(r[k]) for r in recs) for k in ("tp", "fp", "fn"))
        prec = tp / (tp + fp) if tp + fp else 0.0
        rec = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
        return {"tp": tp, "fp": fp, "fn": fn, "precision": prec, "recall": rec, "f1": f1, "documents": len(recs)}

    # ------------------------------------------------------------- claims
    def check(self, claims: list[Claim]) -> None:
        for sel in self.selected:  # hash selected weights first: retention claims depend on the result
            if sel["weights"]:
                actual = self.tool("hash_file", {"path": sel["weights"]}, lambda sel=sel: self.hash_file(sel["weights"]))
                sel["actual_sha256"] = actual
                sel["hash_ok"] = actual is not None and actual == str(sel["record"]["weight_sha256"]).lower()
        tables = [c for c in claims if c.kind == "table_value"]
        for c in tables:
            self.columns.setdefault((c.context["table"], c.context["col"]), []).append(c)
        if tables:  # value index and column mappings are shared by every table claim
            self.index = self.tool("build_value_index", {"files": "json/csv aggregate results"},
                                   lambda: locate.build_index(self.files),
                                   record=lambda ix: {"files": ix.files, "numbers": ix.entries})
            self.col_maps = self.tool("infer_column_maps", {"claims": len(tables)},
                                      lambda: locate.infer_column_maps(tables, self.index),
                                      record=lambda ms: {":".join(map(str, k)): v for k, v in ms.items()}) or {}
            self.derived = self.tool("infer_derived_columns", {"claims": len(tables)},
                                     lambda: locate.infer_derived_columns(tables, self.index, self.col_maps),
                                     record=lambda ds: {f"{t}:{c}": {k: v for k, v in d.items() if k != "source"}
                                                        for (t, c), d in ds.items()}) or {}
            self.pivots = self.tool("infer_pivots", {"claims": len(tables)},
                                    lambda: locate.infer_pivots(tables, self.index),
                                    record=lambda ps: {cid: {k: v for k, v in x.items() if k != "entry"} for cid, x in ps.items()}) or {}
            self.keyed = self.tool("infer_keyed_rows", {"claims": len(tables)},
                                   lambda: locate.infer_keyed_rows(tables, self.index, self.col_maps, self.pivots),
                                   record=lambda ks: {cid: {"path": x["path"], "support": x["support"], "rows": x["rows"],
                                                            "keys": [e.pointer for e in x["entries"][:3]]}
                                                      for cid, x in ks.items()}) or {}
            for key in self.derived:  # recomputing from stored results beats a position in free text
                self.col_maps.pop(key, None)
            self.aggregates = self.tool("infer_aggregate_columns", {"claims": len(tables)},
                                        lambda: locate.infer_aggregate_columns(tables, self.index, self.col_maps),
                                        record=lambda xs: {f"{t}:{c}": x for (t, c), x in xs.items()}) or {}
        for c in claims:
            if c.kind == "excluded":
                self.excluded.add(float(c.context["fraction"]))
        for c in claims:
            handler = getattr(self, f"check_{c.kind}", None)
            if handler is None:
                self.add(c, c.kind, NOT_CHECKED, [f"没有针对“{c.kind}”类主张的检查"], action="补充对应的检查工具或改写主张")
            else:
                handler(c)
        self.project_checks()

    def check_metric(self, c: Claim) -> None:
        self._value_claim(c, c.metric)

    def check_count(self, c: Claim) -> None:
        if c.metric == "training_documents":
            return self._training_docs(c)
        self._value_claim(c, c.metric)

    def _value_claim(self, c: Claim, key: str) -> None:
        cands = self.tool("find_runs", {"kind": "eval", **c.context},
                          lambda: [r.id for r in self.eval_runs(c.context.get("fraction"), c.context.get("epoch"))])
        run, problem = self.resolve_run(c, [self.runs[i] for i in cands or []])
        claimed = _fmt(c.value, c.places)
        label = f"{key}={claimed}（训练比例 {_pct(c.context.get('fraction'))}，第 {c.context.get('epoch')} 轮）"
        if run is None:
            return self.add(c, "metric_source", INSUFFICIENT, [f"报告写 {label}", problem],
                            "无法确定这项指标来自哪次运行。", "补充对应评估目录，或在 decisions.json 中指定运行",
                            [Evidence(c.locator)], needs_review=bool(cands and len(cands) > 1))
        if run.metrics is None:
            return self.add(c, "metric_source", INSUFFICIENT, [f"报告写 {label}", f"{run.id} 没有可读的指标文件"] + run.notes,
                            "运行存在，但没有可核对的指标。", "检查该运行的 metrics 文件", [Evidence(c.locator)])
        if not run.complete:
            return self.add(c, "metric_source", INSUFFICIENT,
                            [f"报告写 {label}", f"{run.id} 只有 {run.metrics_source}（未完成的评估）"],
                            "不能用未完成评估的部分结果支持报告中的最终指标。", "确认评估是否完成并保存最终 metrics.json",
                            [Evidence(c.locator), self.ev(run.metrics_source)])
        if key not in run.metrics:
            return self.add(c, "metric_source", INSUFFICIENT, [f"报告写 {label}", f"{run.metrics_source} 中没有字段 {key}"],
                            action="确认指标名称", evidence=[Evidence(c.locator), self.ev(run.metrics_source)])
        actual = run.metrics[key]
        ok = self.tool("compare_value", {"claimed": claimed, "actual": actual, "places": c.places},
                       lambda: _matches(c.value, c.places, actual))
        evidence = [Evidence(c.locator, claimed), self.ev(run.metrics_source, actual, pointer=f"/{key}")]
        facts = [f"报告写 {label}", f"{run.metrics_source}#/{key} = {actual}（按报告精度为 {_round(actual, c.places)}）"]
        if not ok:
            return self.add(c, "metric_value", CONFLICTING, facts, "报告数值与运行输出不一致。",
                            "核对报告中的数值是否来自另一次运行或旧版本", evidence)
        recomputed = self.tool("recompute_metrics", {"run": run.id}, lambda: self.recompute(run))
        if recomputed and "error" not in recomputed and key in recomputed:
            facts.append(f"由 {run.path}/predictions.jsonl 逐篇 TP/FP/FN 重算 {key} = {recomputed[key]}")
            evidence.append(self.ev(f"{run.path}/predictions.jsonl", recomputed[key], role="recomputed"))
            if abs(float(recomputed[key]) - float(actual)) > 1e-9:
                return self.add(c, "metric_recompute", CONFLICTING, facts,
                                "指标文件与逐篇预测重算结果不一致。", "检查评分脚本或预测文件是否被替换", evidence)
            inference = "报告数值与该运行的指标文件一致，且可由逐篇预测重算得到。"
        else:
            facts.append("未能由逐篇预测重算（文件缺失或不含 tp/fp/fn）")
            inference = "报告数值与该运行的指标文件一致；未做独立重算。"
        ver = run.attrs.get("verification")
        if isinstance(ver, dict) and ver.get("verified") is False:
            facts.append(f"{run.path}/verification.json 记录 verified=false")
            return self.add(c, "metric_value", CONFLICTING, facts, "运行自己的评分核对没有通过。",
                            "查看该运行的 verification.json", evidence)
        self.add(c, "metric_value", VERIFIED, facts, inference + " 这只说明报告与开发集评估记录一致，不等于结果已被复现。",
                 evidence=evidence)

    def _training_docs(self, c: Claim) -> None:
        frac = c.context.get("fraction")
        trains = [r for r in self.runs.values() if r.kind == "train"
                  and abs(float(r.attrs.get("fraction", -1)) - float(frac or -1)) < 1e-9]
        evals = self.eval_runs(frac)
        vals = {r.id: r.attrs.get("training_documents") for r in trains + evals if r.attrs.get("training_documents") is not None}
        claimed = int(c.value)
        if not vals:
            return self.add(c, "training_documents", INSUFFICIENT, [f"报告写训练篇数 {claimed}", "运行配置中没有训练文档数"],
                            evidence=[Evidence(c.locator)])
        distinct = set(vals.values())
        facts = [f"报告写训练比例 {_pct(frac)} 的训练篇数为 {claimed}",
                 "运行记录：" + "、".join(f"{k}={v}" for k, v in sorted(vals.items())[:4]) + ("…" if len(vals) > 4 else "")]
        ev = [Evidence(c.locator, claimed)] + [self.ev(f"{k}/config.json", v) for k, v in sorted(vals.items())[:3]]
        if distinct == {claimed}:
            self.add(c, "training_documents", VERIFIED, facts, "训练与评估配置中的训练篇数一致。", evidence=ev)
        else:
            self.add(c, "training_documents", CONFLICTING, facts, "报告或运行之间的训练篇数不一致。",
                     "核对数据抽样与报告", ev)

    def check_table_value(self, c: Claim) -> None:
        ctx = c.context
        target, places = locate.scaled_target(c.value, c.places, ctx.get("scale", "1"))
        ctoks = locate.claim_tokens(c)
        label = f"“{ctx['row']}”·“{c.metric}” = {c.display}"
        claim_ev = Evidence(c.locator, c.display)
        if self.index is None:
            return self.add(c, "table_value", INSUFFICIENT, [f"报告写 {label}", "没有可检索的结构化结果文件"], evidence=[claim_ev])
        a = self.aggregates.get((ctx["table"], ctx["col"]))
        if a:  # the report says this is an aggregate, so a single run that equals it is not its source
            return self.check_aggregate_cell(c, a, label, claim_ev)
        # A column that already maps stays with its record: a second route to a copy would hide a change to the first.
        m = locate.column_map(self.col_maps, ctx)
        pivot = self.pivots.get(c.id) if m is None else None
        if pivot:
            e = pivot["entry"]
            return self.add(c, "table_value", VERIFIED,
                            [f"报告写 {label}", f"转置表：列名是 {pivot['path']} 中的键，这一行对应字段 {pivot['template']}（全部列一致）",
                             f"{e.path}#{e.pointer} = {e.value:.6g}"],
                            "报告数值与结果文件一致；行与字段的对应由同一行所有列的数值一致推断，没有核对行的文字含义。",
                            evidence=[claim_ev, self._entry_ev(e)])
        if m:
            target, places = locate.scaled_target(c.value, c.places, m["scale"])
            mapping = f"列“{c.metric}”按 {m['support']}/{m['rows']} 行的数值与行标签一致，推断对应 {m['path']} 中的 {m['template']}"
            if m.get("block"):
                mapping = (f"列“{c.metric}”在不同分块对应不同字段；在“{m['block']}”分块中按 {m['support']}/{m['rows']} 行"
                           f"的数值与行标签一致，推断对应 {m['path']} 中的 {m['template']}")
            if m.get("own_folder"):
                mapping += "（与报告在同一目录）"
            if m["scale"] != ctx.get("scale", "1"):
                mapping += "；单位换算同样由多行推断（" + {"e-3": "报告为毫秒，文件为秒", "1": "文件已按报告单位存储"}.get(m["scale"], m["scale"]) + "）"
            if m["also"]:
                mapping += f"（{', '.join(m['also'][:2])} 也有相同数值）"
            if m.get("condition"):
                mapping += "；条件由多行数值推断：" + "，".join(f"{k}={v}" for k, v in sorted(m["condition"].items()))
            best, elsewhere = locate.row_entries(self.index, m, c)
            if elsewhere:
                path, k, here, agrees, theirs = elsewhere
                if not agrees:
                    return self.add(c, "table_value", INSUFFICIENT,
                                    [f"报告写 {label}", mapping,
                                     f"同一目录下 {path} 中同一字段的记录更符合这一行的名字（{k} 个词对 {here} 个）："
                                     + "；".join(f"{e.pointer}={e.value:.6g}" for e in theirs[:3]) + "，与报告不一致"],
                                    "推断文件里的记录对这一行的名字对得不全，名字更符合的文件又与报告不一致：这个文件是按一行的名字选的，"
                                    "不能单独判冲突，也不能用前者核实。", "确认这一行对应的结果记录",
                                    [claim_ev] + [self._entry_ev(e) for e in theirs[:1]], needs_review=True)
                mapping += f"；{path} 中同一字段的记录更符合这一行的名字（{k} 个词对 {here} 个），改用这个文件"
            if not best:
                return self.add(c, "table_value", INSUFFICIENT, [f"报告写 {label}", mapping, f"{m['path']} 中没有与该行标签匹配的条目"],
                                "该行在推断的结果字段中找不到对应条目。", "确认该行对应的结果记录", [claim_ev])
            distinct = {Decimal(repr(e.value)).quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP) for e in best}
            if len(distinct) > 1:
                return self.add(c, "table_value", INSUFFICIENT,
                                [f"报告写 {label}", mapping, "多个条目与该行标签同样匹配且数值不同："
                                 + "；".join(f"{e.pointer}={e.value:.6g}" for e in best[:3])],
                                "无法唯一确定该行对应哪条结果。", "用 decide 说明对应关系", [claim_ev], needs_review=True)
            e = best[0]
            ok = locate._rounds_to(e.value, target, places)
            facts = [f"报告写 {label}", mapping, f"{e.path}#{e.pointer} = {e.value:.6g}（按报告精度 {'一致' if ok else '不一致'}）"]
            ev = [claim_ev, self._entry_ev(e)]
            if ok:
                said = ctx.get("part_name") or ctx["column"]
                if ctx.get("section"):  # | **Gender** | **AUROC** |: the section row says what this column measures here
                    said = f"{ctx.get('group', '')} {said}"
                mismatch = locate.meaning_mismatch(said, f"{PurePosixPath(e.path).stem} {m['template']}")
                if mismatch:
                    if mismatch[0] in ("超参数", "计数"):
                        return self.add(c, "table_value", INSUFFICIENT, facts + [mismatch[1]],
                                        "数值和行标签都相符，但找到的是另一种量，不能作为这一列的证据。", "补充这一列的结果记录", ev)
                    return self.add(c, "table_value", CONFLICTING, facts + [mismatch[1]],
                                    f"数值与结果文件相符，但{mismatch[0]}对不上：报告可能把一种结果写成了另一种。", "核对这一列的含义", ev, needs_review=True)
                spread = locate.stored_spread_disagrees(e, ctx["std"], m["scale"]) if ctx.get("std") else None
                if spread:
                    return self.add(c, "table_value", CONFLICTING, facts + [f"报告写 ± {ctx['std']}，同一记录的 {spread[0]} = {spread[1]:.6g}"],
                                    "均值相符，但报告写的波动范围与记录不一致。", "核对波动范围的计算方式", ev)
                if ctx.get("std") and not locate.has_stored_spread(e):
                    facts.append(f"报告还写了 ± {ctx['std']}，这条记录没有对应字段，只核对了均值")
                problem = locate.record_problem(e)
                if problem:
                    return self.add(c, "table_value", INSUFFICIENT, facts + [f"同一记录写明 {problem}"],
                                    "数值与记录相符，但这条记录表明运行没有正常完成，不能作为最终结果。", "确认这个数值的来源，或补充完成的运行", ev)
                wrong = locate.counts_disagree(e)
                if wrong:
                    return self.add(c, "table_value", CONFLICTING, facts + [f"同一记录的 TP/FP/FN 给出 {wrong[0]} = {wrong[1]:.6g}"],
                                    "报告与记录相符，但记录中的指标与它自己的计数矛盾。", "核对这条记录是怎么生成的", ev)
                other = self._disagreeing_copy(c, m, ctoks)
                if other:
                    a, _ = other
                    return self.add(c, "table_value", CONFLICTING,
                                    facts + [f"另一处记录 {a.path}#{a.pointer} = {a.value:.6g}（该位置在其他行与此列一致，这一行不同）",
                                             f"修改时间：{e.path} {self.files[e.path].artifact.mtime}；"
                                             f"{a.path} {self.files[a.path].artifact.mtime}"],
                                    "项目中有两处记录在这一行不同，报告与其中一处相符。仅凭文件无法判断它们是同一结果的两份副本，"
                                    "还是不同次运行；修改时间只作参考。",
                                    "确认哪一处是报告依据：如为旧运行，用 decide --ack --status verified 记录；如应一致，检查结果文件",
                                    ev + [self._entry_ev(a)], needs_review=True)
                if locate.is_document(e.path):
                    return self.add(c, "table_value", VERIFIED, facts + ["来源是文档文本，不是运行记录"],
                                    "报告与这份文档一致，只能说明两份文档相符，不能说明数值来自实际运行。", evidence=ev)
                return self.add(c, "table_value", VERIFIED, facts,
                                "报告数值与结果文件一致；列的对应关系由多行数值一致推断，没有核对列的文字含义。", evidence=ev)
            if not m.get("can_contradict", True):
                return self.add(c, "table_value", INSUFFICIENT, facts,
                                "这一列的对应关系只靠少数几个小整数推断，不足以判断是报告错了还是对应错了。", "确认该数值的来源", ev)
            rival = locate.equally_named_holder(c, locate.apply_condition(locate.names_row(c, locate.entries_for(self.index, m["path"], m["template"], ctoks)), m.get("condition") or {}), e, target, places)
            if rival:
                return self.add(c, "table_value", INSUFFICIENT, facts + [f"{rival.path}#{rival.pointer} = {rival.value:.6g} 同样匹配这一行，且与报告一致"],
                                "有另一条同样匹配这一行的记录与报告相符，不能断定报告错了，也不能确定它指哪一条。", "用 decide 说明对应关系", ev + [self._entry_ev(rival)], needs_review=True)
            owner = self._another_rows_record(c, e, m["scale"], ctoks)
            if owner:
                return self.add(c, "table_value", INSUFFICIENT,
                                facts + [f"这条记录与“{owner.context['row']}”一行报告的 {owner.display} 一致，"
                                         "而且对那一行名字的符合程度不低于这一行"],
                                "选到的记录更像是另一行的：这一行可能没有自己的记录，或者行和记录对错了，不能断定报告错了。",
                                "确认这一行对应的结果记录", ev, needs_review=True)
            return self.add(c, "table_value", CONFLICTING, facts,
                            "同一列其他行与该结果字段一致，这一行不一致。", "核对该行数值或结果文件", ev)
        d = self.derived.get((ctx["table"], ctx["col"]))
        if d:
            return self.check_derived_cell(c, d, label, claim_ev)
        k = self.keyed.get(c.id)
        if k:
            return self.check_keyed_cell(c, k, label, claim_ev)
        hits = self.index.matching(target, places)
        _, best = locate.best_by_label(ctoks, hits)
        if best:
            return self.add(c, "table_value", INSUFFICIENT,
                            [f"报告写 {label}", "该列无法从多行推断出一致的结果字段",
                             "按行标签与数值找到候选：" + "；".join(f"{e.path}#{e.pointer}" for e in best[:3])],
                            "有候选来源，但无法确定列的对应关系。", "确认该数值的来源", [claim_ev])
        if hits:
            return self.add(c, "table_value", INSUFFICIENT,
                            [f"报告写 {label}", f"只找到 {len(hits)} 处数值相同但行标签不符的位置（可能是巧合），不作为证据"],
                            "没有可靠的结构化来源。", "补充该数值的结果文件或在报告中注明来源", [claim_ev])
        self.add(c, "table_value", INSUFFICIENT, [f"报告写 {label}", f"在 {self.index.files} 个结构化结果文件中没有找到该数值"],
                 "该数值没有可定位的结构化来源（可能在笔记本输出、日志或未保存的计算中）。", "补充来源", [claim_ev])

    def _entry_ev(self, e: locate.Entry) -> Evidence:
        role = "secondary" if locate.is_document(e.path) else "primary"
        return self.ev(e.path, e.value, role=role, pointer=e.pointer, page=e.page, line=e.line, cell=e.cell)

    def check_keyed_cell(self, c: Claim, k: dict[str, Any], label: str, claim_ev: Evidence) -> None:
        """A row of a | Metric | Value | table: the file comes from many rows, the field from this row's name."""
        rule = f"表中 {k['support']}/{k['rows']} 行的数值都在 {k['path']} 中以行名为键的字段里，推断这张表对应这个文件，每一行对应名字最符合的字段"
        es = k["entries"]
        if not es:
            return self.add(c, "table_value", INSUFFICIENT, [f"报告写 {label}", rule, f"{k['path']} 中没有以这一行的名字为键的字段"],
                            "这一行在推断的文件里没有对应字段。", "确认这一行对应的结果记录", [claim_ev])
        scales = {sc for e in es for sc in locate.unit_scales(c, e)}
        if len({e.value for e in es}) > 1 or not scales:
            why = "多个字段与这一行的名字同样符合且数值不同" if len({e.value for e in es}) > 1 else "单位对不上"
            return self.add(c, "table_value", INSUFFICIENT,
                            [f"报告写 {label}", rule, why + "：" + "；".join(f"{e.pointer}={e.value:.6g}" for e in es[:3])],
                            "无法确定这一行对应哪个字段。", "确认这一行对应的结果记录", [claim_ev], needs_review=True)
        e = es[0]
        ok = any(locate._rounds_to(e.value, *locate.scaled_target(c.value, c.places, sc)) for sc in locate.unit_scales(c, e))
        unit = c.context.get("unit")
        stored = locate.key_unit(e)
        shown = f"{e.path}#{e.pointer} = {e.value:.6g}" + (f"（字段单位 {stored}，报告单位 {unit}）" if unit and stored and unit != stored else "")
        facts = [f"报告写 {label}", rule, shown + f"（按报告精度 {'一致' if ok else '不一致'}）"]
        ev = [claim_ev, self._entry_ev(e)]
        if ok:
            return self.add(c, "table_value", VERIFIED, facts, "报告数值与以这一行的名字为键的字段一致；表与文件的对应由多行推断。", evidence=ev)
        if k.get("full"):
            return self.add(c, "table_value", CONFLICTING, facts,
                            "这张表的其他行与这个文件一致，以这一行的全部名字为键的字段与报告不一致。", "核对这一行的数值或结果文件", ev)
        self.add(c, "table_value", INSUFFICIENT, facts + ["字段名只对上了这一行名字的一部分"],
                 "数值不一致，但字段和这一行的对应不够确定，不能断定报告错了。", "确认这一行对应的结果记录", ev, needs_review=True)

    def check_aggregate_cell(self, c: Claim, a: dict[str, Any], label: str, claim_ev: Evidence) -> None:
        """A mean, optionally with a spread, that no file stores: recompute it from the records it summarises."""
        es = locate.aggregate_entries(self.index, a, c)
        rule = f"列“{c.metric}”按 {a['support']}/{a['rows']} 行的数值推断为多条记录的均值（{a['group'][0]} 中的 {a['group'][1]}）"
        if not es:
            return self.add(c, "table_value", INSUFFICIENT, [f"报告写 {label}", rule, "该行没有可汇总的记录"],
                            "无法重新计算这一格。", "确认该行对应的结果记录", [claim_ev])
        values = [e.value for e in es]
        mean = statistics.fmean(values)
        target, places = locate.scaled_target(c.value, c.places, a["scale"])
        ok = locate._rounds_to(mean, target, places)
        facts = [f"报告写 {label}", rule, f"{len(values)} 条记录的均值 = {mean:.6g}（按报告精度 {'一致' if ok else '不一致'}）"]
        shown = c.context.get("std")
        if ok and shown:
            parsed = parse_number(shown)
            spread = [statistics.stdev(values), statistics.pstdev(values)]
            std_target, std_places = locate.scaled_target(parsed[0], parsed[1], a["scale"])
            ok = any(locate._rounds_to(s, std_target, std_places) for s in spread)
            facts.append(f"样本标准差 {spread[0]:.6g}，总体标准差 {spread[1]:.6g}，报告写 ± {shown}（{'一致' if ok else '不一致'}）")
        ev = [claim_ev] + [self._entry_ev(e) for e in es[:5]]
        if ok:
            return self.add(c, "table_value", VERIFIED, facts, "由各条记录重新计算的结果与报告一致；汇总关系由多行数值推断。", evidence=ev)
        self.add(c, "table_value", CONFLICTING, facts, "同一列其他行符合这一计算关系，这一行不符合。", "核对该行数值", ev)

    def _another_rows_record(self, c: Claim, e: locate.Entry, scale: str, ctoks: set[str]) -> Claim | None:
        """Another row of this column whose reported number the record holds, and whose name it fits at least as well.

        A row whose run was never committed still finds the nearest record by name ("none" matches no method, so the
        history-only run wins), and that record is another row's. Every word of this row that the record carries must
        belong to the other row too: a record named mles_longformer is this row's, however well mles_embeddings fits.
        Rows swapped by mistake do not pass either: each record names its own row by a word the other row lacks. And a
        record that names every word of this row is this row's, even when another row happens to report its number."""
        if all(any(locate._token_matches(t, u) for u in e.labels) for t in locate.tokens(c.context["row"])):
            return None
        here = {t for t in ctoks if any(locate._token_matches(t, u) for u in e.labels)}
        for o in self.columns.get((c.context["table"], c.context["col"]), []):
            if o is c or o.context["row"] == c.context["row"] or o.locator.path != c.locator.path:
                continue
            theirs = locate.claim_tokens(o)
            if not all(any(locate._token_matches(t, u) for u in theirs) for t in here):
                continue
            target, places = locate.scaled_target(o.value, o.places, scale)
            if locate._rounds_to(e.value, target, places) and locate._matched(theirs, e) >= len(here):
                return o
        return None

    def _disagreeing_copy(self, c: Claim, m: dict[str, Any], ctoks: set[str]) -> tuple[locate.Entry, str] | None:
        for alt in m.get("alternates", []):
            # The condition belongs to the mapped location. A record that keeps it in its path has no such field,
            # so it applies only where this location holds several values for the row.
            a = locate.mapped_entry(self.index, {**alt, "condition": None}, ctoks) or \
                locate.mapped_entry(self.index, {**alt, "condition": m.get("condition")}, ctoks)
            if a is None:
                continue
            target, places = locate.scaled_target(c.value, c.places, alt["scale"])
            if not locate._rounds_to(a.value, target, places):
                return a, alt["scale"]
        return None

    def check_derived_cell(self, c: Claim, d: dict[str, Any], label: str, claim_ev: Evidence) -> None:
        """A cell computed from another column: recompute it from the stored values, not the rounded report."""
        scale = f" × {d['k']}" if d["k"] != 1 else ""
        rule = (f"列“{c.metric}”按 {d['support']}/{d['rows']} 行的数值推断为"
                f"（“{d['source_header']}” − “{d['base']}”行）{scale}")
        src = d["source"]
        e = locate.mapped_entry(self.index, src, locate.claim_tokens(c))
        b = locate.mapped_entry(self.index, src, d["base_tokens"])
        if e is None or b is None:
            return self.add(c, "table_value", INSUFFICIENT, [f"报告写 {label}", rule, "该行或基准行没有唯一的结果记录"],
                            "无法重新计算这一格。", "确认该行对应的结果记录", [claim_ev])
        got = d["k"] * (e.value - b.value)
        ok = locate._rounds_to(got, c.value, c.places)
        facts = [f"报告写 {label}", rule, f"用 {src['path']} 重新计算：{d['k']} × ({e.value:.6g} − {b.value:.6g}) = {got:.6g}"
                 f"（按报告精度 {'一致' if ok else '不一致'}）"]
        ev = [claim_ev, self._entry_ev(e), self._entry_ev(b)]
        if ok:
            return self.add(c, "table_value", VERIFIED, facts, "由结果文件重新计算的差值与报告一致；计算关系由多行数值推断。", evidence=ev)
        self.add(c, "table_value", CONFLICTING, facts, "同一列其他行符合这一计算关系，这一行不符合。", "核对该行数值", ev)

    def check_best_epoch(self, c: Claim) -> None:
        frac, claimed = c.context["fraction"], int(c.value)
        planned = self.plan.get("candidate_epochs") or list(range(1, int(self.plan.get("epochs", 0)) + 1))
        runs = self.eval_runs(frac)
        by_epoch = {r.attrs.get("epoch"): r for r in runs if r.complete and r.metrics and "f1" in r.metrics}
        facts = [f"报告写训练比例 {_pct(frac)} 的最佳轮次为第 {claimed} 轮"]
        missing = [e for e in planned if e not in by_epoch] if planned else []
        if not by_epoch or missing:
            facts.append(f"计划候选轮次 {planned}，缺少完整评估的轮次 {missing}" if planned else "未找到计划的候选轮次")
            return self.add(c, "best_epoch", INSUFFICIENT, facts, "候选轮次没有全部完成评估，无法确认选择结果。",
                            "补齐缺少的评估", [Evidence(c.locator)])
        best = self.tool("select_best", {"fraction": frac, "rule": "max F1, earliest on ties"},
                         lambda: min(by_epoch, key=lambda e: (-float(by_epoch[e].metrics["f1"]), e)))
        f1s = "；".join(f"第{e}轮 {float(by_epoch[e].metrics['f1']):.4f}" for e in sorted(by_epoch))
        facts.append(f"按“最高 F1、同分取较早”在 {len(by_epoch)} 个完整评估中重新选择：第 {best} 轮（{f1s}）")
        ev = [Evidence(c.locator, claimed)] + [self.ev(by_epoch[e].metrics_source, by_epoch[e].metrics["f1"], pointer="/f1")
                                               for e in sorted(by_epoch)]
        if self.plan:
            ev.append(self.ev(self.plan["_path"], self.plan.get("selection"), pointer="/selection"))
        if best == claimed:
            self.add(c, "best_epoch", VERIFIED, facts, "按记录的选择规则，从全部候选轮次的评估中重新选择，结果与报告一致。",
                     evidence=ev)
        else:
            self.add(c, "best_epoch", CONFLICTING, facts, "按记录的选择规则重新选择，结果与报告不同。",
                     "核对报告或选择规则", ev)

    def check_selection_complete(self, c: Claim) -> None:
        frac = c.context["fraction"]
        planned = self.plan.get("candidate_epochs") or []
        done = sorted(r.attrs.get("epoch") for r in self.eval_runs(frac) if r.complete)
        facts = [f"报告写训练比例 {_pct(frac)} 已完成全部轮次", f"完整评估的轮次：{done}；计划：{planned}"]
        if planned and set(planned) <= set(done):
            self.add(c, "selection_complete", VERIFIED, facts, "计划中的每个候选轮次都有完整评估。",
                     evidence=[Evidence(c.locator)])
        else:
            self.add(c, "selection_complete", INSUFFICIENT, facts, "缺少计划或部分轮次的完整评估。",
                     "补齐评估或说明原因", [Evidence(c.locator)])

    def check_selection_rule(self, c: Claim) -> None:
        recorded = []
        for rel in sorted(self.files):
            d = self.files[rel].data
            if isinstance(d, dict):
                for k in ("selection", "selection_rule"):
                    if isinstance(d.get(k), str):
                        recorded.append((rel, k, d[k]))
                for v in d.values() if isinstance(d, dict) else []:
                    if isinstance(v, dict) and isinstance(v.get("selection_rule"), str):
                        recorded.append((rel, "*/selection_rule", v["selection_rule"]))
        consistent = [r for r in recorded if re.search(r"max|最高", r[2], re.I) and re.search(r"earliest|较早", r[2], re.I)]
        distinct: dict[str, list[str]] = {}
        for p, k, v in recorded:
            distinct.setdefault(v, []).append(p)
        facts = [f"报告中的选择规则：{c.text[:80]}"] + [f"记录的规则“{v}”（{', '.join(sorted(set(ps)))}）"
                                                      for v, ps in sorted(distinct.items())]
        if recorded and len(consistent) == len(recorded):
            self.add(c, "selection_rule", VERIFIED, facts,
                     "运行记录中保存的选择规则与报告一致；各比例的最佳轮次检查按此规则重新选择。",
                     evidence=[Evidence(c.locator)] + [self.ev(p, v) for p, _, v in recorded[:3]])
        elif recorded:
            self.add(c, "selection_rule", CONFLICTING, facts, "运行记录中的选择规则与报告不同。", evidence=[Evidence(c.locator)])
        else:
            self.add(c, "selection_rule", INSUFFICIENT, facts, "运行记录中没有保存选择规则。", evidence=[Evidence(c.locator)])

    def check_verification_count(self, c: Claim) -> None:
        runs = [r for r in self.eval_runs() if float(r.attrs.get("fraction", -1)) not in self.excluded]
        passed = [r for r in runs if r.complete and isinstance(r.attrs.get("verification"), dict)
                  and r.attrs["verification"].get("verified") is True]
        n = int(c.value)
        facts = [f"报告写 {n} 次完整验证均通过", f"找到 {len(runs)} 个评估运行，其中 {len(passed)} 个有完整 metrics.json 且 verification.json 为 verified=true"]
        ev = [Evidence(c.locator, n)] + [self.ev(f"{r.path}/verification.json", True) for r in passed[:3]]
        if len(passed) == n == len(runs):
            self.add(c, "verification_count", VERIFIED, facts, "每个评估运行都保存了通过的评分核对。", evidence=ev)
        elif len(passed) != n:
            self.add(c, "verification_count", CONFLICTING, facts, "通过核对的运行数与报告不一致。", evidence=ev)
        else:
            self.add(c, "verification_count", INSUFFICIENT, facts, "部分评估运行没有通过的核对记录。", evidence=ev)

    def check_test_not_evaluated(self, c: Claim) -> None:
        accessed = {r.id: r.attrs.get("test_accessed") for r in self.runs.values() if "test_accessed" in r.attrs}
        test_files = [rel for rel in self.files if re.search(r"(^|[/_])test([_./]|$)", rel, re.I) and rel.endswith(".json")]
        plan_flag = self.plan.get("test_evaluated")
        facts = [f"{len(accessed)} 个运行配置记录 test_accessed，取值 {sorted(set(map(str, accessed.values())))}",
                 f"计划文件 test_evaluated={plan_flag}" if plan_flag is not None else "计划文件未记录 test_evaluated",
                 f"未发现 test 评估文件" if not test_files else f"发现可能的 test 文件：{test_files[:3]}"]
        if any(v is True for v in accessed.values()) or plan_flag is True:
            return self.add(c, "test_not_evaluated", CONFLICTING, facts, "有记录显示访问过 test。", evidence=[Evidence(c.locator)])
        if accessed and not test_files:
            return self.add(c, "test_not_evaluated", VERIFIED, facts,
                            "本目录中的运行记录都显示没有访问 test；这只能说明本目录内没有 test 评估记录。",
                            evidence=[Evidence(c.locator)] + [self.ev(f"{k}/config.json", v) for k, v in sorted(accessed.items())[:2]])
        self.add(c, "test_not_evaluated", INSUFFICIENT, facts, "没有足够的记录判断。", evidence=[Evidence(c.locator)])

    def check_seed(self, c: Claim) -> None:
        seeds = {r.id: r.attrs.get("seed") for r in self.runs.values() if r.attrs.get("seed") is not None
                 and float(r.attrs.get("fraction", -1)) not in self.excluded}
        n = int(c.value)
        facts = [f"报告写 seed={n}", f"{len(seeds)} 个运行记录 seed，取值 {sorted(set(seeds.values()))}"]
        if not seeds:
            self.add(c, "seed", INSUFFICIENT, facts, evidence=[Evidence(c.locator)])
        elif set(seeds.values()) == {n}:
            self.add(c, "seed", VERIFIED, facts, "所有纳入比较的运行使用同一 seed；这也意味着结果只代表单个随机种子。",
                     evidence=[Evidence(c.locator)])
        else:
            self.add(c, "seed", CONFLICTING, facts, "运行使用了不同的 seed。", evidence=[Evidence(c.locator)])

    def check_dev_size(self, c: Claim) -> None:
        vers = {r.id: r.attrs["verification"] for r in self.eval_runs() if isinstance(r.attrs.get("verification"), dict)}
        docs = {v.get("documents") for v in vers.values()}
        gold = {v.get("gold_mentions") for v in vers.values()}
        n, g = int(c.value), c.context.get("gold_mentions")
        facts = [f"报告写 dev {n} 篇、{g} 个提及", f"{len(vers)} 个评估的 verification.json：documents {sorted(docs)}，gold_mentions {sorted(gold)}"]
        if not vers:
            self.add(c, "dev_size", INSUFFICIENT, facts, evidence=[Evidence(c.locator)])
        elif docs == {n} and (g is None or gold == {g}):
            self.add(c, "dev_size", VERIFIED, facts, "所有评估使用同样规模的 dev 集。", evidence=[Evidence(c.locator)])
        else:
            self.add(c, "dev_size", CONFLICTING, facts, "评估之间或与报告的 dev 规模不一致。", evidence=[Evidence(c.locator)])

    def check_excluded(self, c: Claim) -> None:
        frac = c.context["fraction"]
        evals = self.eval_runs(frac)
        trains = [r.id for r in self.runs.values() if r.kind == "train" and abs(float(r.attrs.get("fraction", -1)) - frac) < 1e-9]
        logs = [rel for rel in self.files if rel.startswith(self.exp_path("logs/")) and f"_{int(round(frac * 100)):03d}_" in rel]
        in_summary = [s["path"] for s in self.summaries() if any(abs(float(rec.get("fraction", -1)) - frac) < 1e-9 for rec in s["records"])]
        facts = [f"报告写训练比例 {_pct(frac)} 被取消、不纳入比较",
                 f"评估运行：{[r.id for r in evals] or '无'}；训练目录：{trains or '无'}；相关日志 {len(logs)} 个",
                 f"出现在汇总文件中：{in_summary or '否'}"]
        if evals or in_summary:
            self.add(c, "excluded", CONFLICTING, facts, "被声明排除的配置仍出现在评估或汇总中。", evidence=[Evidence(c.locator)])
        else:
            self.add(c, "excluded", VERIFIED, facts, "没有该比例的评估结果进入比较；保留的只有训练目录和日志。",
                     evidence=[Evidence(c.locator)] + [self.ev(p) for p in logs[:2]])

    def check_retained(self, c: Claim) -> None:
        self._items(c, c.context["items"], None)

    def check_located(self, c: Claim) -> None:
        # Paths in a report are relative to the report's own folder.
        base = str(PurePosixPath(c.locator.path).parent)
        pattern = c.context["path"] if base == "." else f"{base}/{c.context['path']}"
        rx = re.compile("^" + re.escape(pattern).replace("XXX", r"\d+").replace("N", r"\d+").replace(r"\*", r"[^/]+") + "$")
        dirs = sorted({str(PurePosixPath(rel).parent) for rel in self.files if rx.match(str(PurePosixPath(rel).parent))})
        if not dirs and pattern.rstrip("/").endswith("logs"):
            dirs = [pattern.rstrip("/")]
        self._items(c, c.context["items"], dirs)

    def _items(self, c: Claim, items: list[str], dirs: list[str] | None) -> None:
        facts, problems, absent = [f"报告写保留：{', '.join(items)}" + (f"（位置 {c.context.get('path')}）" if dirs is not None else "")], [], []
        eval_runs = [r for r in self.eval_runs() if float(r.attrs.get("fraction", -1)) not in self.excluded]
        train_runs = [r for r in self.runs.values() if r.kind == "train" and float(r.attrs.get("fraction", -1)) not in self.excluded]
        for item in items:
            if item in ITEM_FILES:
                targets = dirs if dirs is not None else [r.path for r in eval_runs]
                have = [d for d in targets if f"{d}/{ITEM_FILES[item]}" in self.files]
                facts.append(f"{item}：{len(have)}/{len(targets)} 个目录含 {ITEM_FILES[item]}")
                if len(have) < len(targets) or not targets:
                    absent.append(item)
            elif item == "checkpoints":
                have = [r.id for r in train_runs if r.attrs.get("checkpoints")]
                n_ckpt = sum(len(r.attrs.get("checkpoints", [])) for r in train_runs)
                n_w = sum(len(r.attrs.get("checkpoints_with_weights", [])) for r in train_runs)
                elsewhere = self._weights_elsewhere(train_runs)
                facts.append(f"checkpoints：{len(have)}/{len(train_runs)} 个训练目录有 checkpoint 子目录；"
                             f"{n_w}/{n_ckpt} 个 checkpoint 目录内含权重文件")
                if elsewhere:
                    facts.append(f"另有 {len(elsewhere)} 个 checkpoint 的权重单独保存并通过哈希核对：{', '.join(elsewhere)}")
                # A model checkpoint without weights cannot be loaded, so folders alone do not support the claim.
                if len(have) < len(train_runs) or not train_runs or n_w + len(elsewhere) < n_ckpt:
                    absent.append(item)
            elif item in ("weights", "optimizer"):
                fname = ("adapter_model.safetensors", "model.safetensors", "pytorch_model.bin") if item == "weights" else ("optimizer.pt",)
                targets = dirs if dirs is not None else [f"{r.path}/checkpoints/checkpoint-{s}" for r in train_runs for s in r.attrs.get("checkpoints", [])]
                have = [d for d in targets if any(f"{d}/{n}" in self.files for n in fname)]
                facts.append(f"{item}：{len(have)}/{len(targets)} 个 checkpoint 目录含 {'/'.join(fname)}")
                elsewhere = self._weights_elsewhere(train_runs) if item == "weights" else []
                if elsewhere:
                    facts.append(f"另有 {len(elsewhere)} 个 checkpoint 的权重单独保存并通过哈希核对：{', '.join(elsewhere)}")
                if len(have) + len(elsewhere) < len(targets) or not targets:
                    absent.append(item)
            elif item == "code":
                have = [rel for rel in self.files if rel.endswith((".py", ".ipynb")) and self.in_exp(rel)]
                facts.append(f"code：{len(have)} 个 .py/.ipynb 文件")
                if not have:
                    absent.append(item)
            elif item == "logs":
                have = [rel for rel in self.files if rel.endswith(".log") and self.in_exp(rel)]
                facts.append(f"logs：{len(have)} 个 .log 文件")
                if not have:
                    absent.append(item)
            else:
                problems.append(item)
        if problems:
            facts.append(f"没有检查方法的项目：{problems}")
        status = VERIFIED if not absent and not problems else INSUFFICIENT
        inference = ("报告列出的文件在本目录中都能找到。" if status == VERIFIED else
                     f"本目录中找不到完整的 {', '.join(absent or problems)}；这不说明它们不存在，可能另行保存。")
        evidence = [Evidence(c.locator)]
        if {"weights", "checkpoints", "optimizer"} & set(absent):
            stmt = self._exclusion_statement()
            if stmt:
                facts.append(f"{stmt.short()} 说明：{stmt.text}")
                inference += " 打包说明明确写了这些文件被排除在本包之外，因此缺失是有意的，不是丢失。"
                evidence.append(Evidence(stmt, sha256=self.sha(stmt.path)))
        self.add(c, "retained", status, facts, inference, "" if status == VERIFIED else "确认这些文件的保存位置",
                 evidence)

    def _weights_elsewhere(self, train_runs: list[Run]) -> list[str]:
        """Checkpoints whose weights are stored outside the run folder and match a recorded hash."""
        out = []
        for sel in self.selected:
            if not sel.get("hash_ok"):
                continue
            for r in train_runs:
                step = re.match(r"checkpoint-(\d+)$", sel["checkpoint"])
                if (step and sel["fraction"] is not None and abs(float(r.attrs.get("fraction", -1)) - sel["fraction"]) < 1e-9
                        and int(step[1]) in r.attrs.get("checkpoints", [])):
                    out.append(f"{r.id.split('/')[-1]}/{sel['checkpoint']}")
        return sorted(out)

    def _exclusion_statement(self) -> Locator | None:
        """A packaging note saying weights were deliberately left out (e.g. PACKAGE_README.txt)."""
        rx = re.compile(r"weights?[^.\n]{0,120}\bexclud|exclud[^.\n]{0,120}\bweights?|不含权重|权重[^。\n]{0,30}(排除|未包含)", re.I)
        for rel in sorted(self.files):
            p = self.files[rel]
            if p.artifact.kind in ("text", "markdown"):
                for i, line in enumerate(p.lines, 1):
                    for sentence in re.split(r"(?<=[.。])\s+", line):
                        if rx.search(sentence):
                            return Locator(rel, line=i, text=sentence.strip()[:200])
        return None

    # ---------------------------------------------------- project checks
    def summaries(self) -> list[dict[str, Any]]:
        """Secondary files that restate per-run metrics with a reference to the run ('evaluation' path)."""
        out = []
        for rel in sorted(self.files):
            d = self.files[rel].data
            recs = d if isinstance(d, list) else list(d.values()) if isinstance(d, dict) else []
            if isinstance(d, dict) and isinstance(d.get("best_models"), dict):
                recs = list(d["best_models"].values())
            recs = [r for r in recs if isinstance(r, dict) and "evaluation" in r]
            if recs:
                out.append({"path": rel, "records": recs})
        return out

    def project_checks(self) -> None:
        for s in self.summaries():
            self._summary(s)
        self._comparability()
        for sel in self.selected:
            self._selected_weights(sel)
        for rel in sorted(self.files):
            p = self.files[rel]
            d = p.data
            if isinstance(d, list) and len(d) >= 3 and all(isinstance(x, dict) and "path" in x and "sha256" in x for x in d):
                self._manifest(rel, d, package=True)
            elif p.artifact.kind == "text" and p.lines:
                entries = _sha256sum_entries(p.lines)
                if entries:
                    self._manifest(rel, entries, package=False)
        for r in sorted(self.runs.values(), key=lambda r: r.id):
            amb = [n for n in r.notes if "fraction=" in n and "training_fraction" in n]
            if amb:
                self._field_notes.setdefault("评估配置中 fraction 与 training_fraction 取值不同", []).append(
                    f"{r.id}（{amb[0].split('；')[0].replace('config.json 中 ', '')}）")
        for note, ids in sorted(self._field_notes.items()):
            self._subject = note
            self.add(None, "field_ambiguity", INSUFFICIENT,
                     [f"{note}：共 {len(ids)} 个评估运行，例如 {ids[0]}",
                      "目录名与 training_fraction 一致，因此本报告按 training_fraction 判断训练比例"],
                     "同一配置里有两个都可能表示“比例”的字段且取值不同，含义需要确认。",
                     "确认评估配置中 fraction 字段的含义；若是记录错误，可在之后的运行中修正",
                     [self.ev(f"{ids[0].split('（')[0]}/config.json", pointer="/fraction")], severity="warning", needs_review=True)
        failed = [p.artifact for p in self.files.values() if p.artifact.parse_status == "failed" or p.artifact.error]
        for a in failed:
            self._subject = a.path
            self.add(None, "parse", INSUFFICIENT, [f"{a.path}：{a.error}"], "该文件不能作为证据使用。", "检查文件是否完整",
                     [Evidence(Locator(a.path), sha256=a.sha256)])

    def _summary(self, s: dict[str, Any]) -> None:
        self._subject = s["path"]
        mismatches, checked, missing, ckpt_bad = [], 0, [], []
        for i, rec in enumerate(s["records"]):
            rid = basename(str(rec["evaluation"]))
            run = self.run_by_name(rid)
            if run is None or not run.metrics:
                missing.append(rid)
                continue
            for k in ("tp", "fp", "fn", "precision", "recall", "f1"):
                if k in rec and k in run.metrics:
                    checked += 1
                    if abs(float(rec[k]) - float(run.metrics[k])) > 1e-12:
                        mismatches.append(f"{rid}.{k}: 汇总 {rec[k]} ≠ 原始 {run.metrics[k]}")
            if rec.get("adapter"):
                step = basename(str(rec["adapter"]))
                train = next((t for t in self.runs.values() if t.kind == "train" and self.in_exp(t.path)
                              and abs(float(t.attrs.get("fraction", -1)) - float(run.attrs.get("fraction", -2))) < 1e-9), None)
                m = re.match(r"checkpoint-(\d+)$", step)
                if train is None or not m or int(m[1]) not in train.attrs.get("checkpoints", []):
                    ckpt_bad.append(f"{rid} → {step}")
                elif train.attrs.get("checkpoints") and run.attrs.get("epoch"):
                    per_epoch = max(train.attrs["checkpoints"]) / max(int(train.attrs.get("epochs") or 0) or len(train.attrs["checkpoints"]), 1)
                    if abs(int(m[1]) - per_epoch * int(run.attrs["epoch"])) > 0.5:
                        ckpt_bad.append(f"{rid} → {step}（与第 {run.attrs['epoch']} 轮对应的步数 {per_epoch * int(run.attrs['epoch']):.0f} 不符）")
        foreign = [str(r["evaluation"]) for r in s["records"] if re.match(r"^[A-Za-z]:\\|^/", str(r["evaluation"]))]
        facts = [f"{s['path']} 引用 {len(s['records'])} 个运行，逐项比较 {checked} 个数值字段"]
        if foreign:
            facts.append(f"运行路径为另一台机器的绝对路径（如 {foreign[0][:60]}…），按目录名对应")
        if missing:
            facts.append(f"找不到对应运行或指标：{missing[:5]}")
        if ckpt_bad:
            facts.append(f"checkpoint 引用有问题：{ckpt_bad[:3]}")
        facts += mismatches[:5]
        ev = [self.ev(s["path"], role="secondary")]
        if mismatches or ckpt_bad:
            self.add(None, "summary_consistency", CONFLICTING, facts, "汇总文件与原始运行记录不一致。",
                     "以原始运行目录为准，重新生成汇总", ev)
        elif missing:
            self.add(None, "summary_consistency", INSUFFICIENT, facts, "汇总引用的部分运行在本目录中不存在。", evidence=ev)
        else:
            self.add(None, "summary_consistency", VERIFIED, facts,
                     "汇总文件中的数值与对应运行的原始 metrics.json 完全一致，引用的 checkpoint 存在且与轮次对应。", evidence=ev)

    def _selected_weights(self, sel: dict[str, Any]) -> None:
        self._subject = sel["path"]
        rec, facts, problems = sel["record"], [], []
        ev = [self.ev(sel["path"], rec.get("weight_sha256"), pointer="/weight_sha256", role="secondary")]
        facts.append(f"{sel['path']} 记录：训练比例 {_pct(sel['fraction'])}，第 {sel['epoch']} 轮，{sel['checkpoint']}，"
                     f"dev_f1={rec.get('dev_f1')}")
        if not sel["weights"]:
            return self.add(None, "selected_weights", INSUFFICIENT, facts + ["同一目录没有权重文件"],
                            "记录了权重哈希，但找不到权重文件。", "确认权重文件位置", ev)
        size = self.files[sel["weights"]].artifact.size
        facts.append(f"{sel['weights']}（{size / 1e6:.1f} MB）SHA-256 = {(sel.get('actual_sha256') or '无法计算')[:16]}…，"
                     f"记录值 {str(rec['weight_sha256'])[:16]}…")
        ev.append(Evidence(Locator(sel["weights"]), sha256=sel.get("actual_sha256"), role="recomputed"))
        if not sel.get("hash_ok"):
            problems.append("权重文件哈希与记录不一致" if sel.get("actual_sha256") else "无法计算权重哈希")
        run = next(iter(self.eval_runs(sel["fraction"], sel["epoch"])), None) if sel["fraction"] is not None else None
        if run and run.metrics and "f1" in run.metrics and rec.get("dev_f1") is not None:
            same = abs(float(run.metrics["f1"]) - float(rec["dev_f1"])) < 1e-12
            facts.append(f"对应评估 {run.metrics_source}#/f1 = {run.metrics['f1']}（{'一致' if same else '不一致'}）")
            ev.append(self.ev(run.metrics_source, run.metrics["f1"], pointer="/f1"))
            if not same:
                problems.append("dev_f1 与评估结果不一致")
            for key, attr in (("base_model", "model"), ("base_revision", "revision")):
                if rec.get(key) is not None and run.attrs.get(attr) is not None and rec[key] != run.attrs[attr]:
                    problems.append(f"{key} 与评估配置不同")
        else:
            facts.append("找不到对应的完整评估运行")
            problems.append("无法关联评估")
        train = next((t for t in self.runs.values() if t.kind == "train" and sel["fraction"] is not None
                      and abs(float(t.attrs.get("fraction", -1)) - sel["fraction"]) < 1e-9), None)
        step = re.match(r"checkpoint-(\d+)$", sel["checkpoint"])
        if train and step and int(step[1]) in train.attrs.get("checkpoints", []):
            facts.append(f"{train.id}/checkpoints/{sel['checkpoint']} 存在（训练记录中的同一检查点）")
        else:
            problems.append("训练目录中没有对应的 checkpoint")
        for z in self._zip_copies(sel):
            facts.append(z)
        if problems and any("不一致" in p or "不同" in p for p in problems):
            self.add(None, "selected_weights", CONFLICTING, facts + problems, "选定模型的记录与实际文件或评估不一致。",
                     "核对权重文件与选择记录", ev)
        elif problems:
            self.add(None, "selected_weights", INSUFFICIENT, facts + problems, "选定权重无法完整关联到训练与评估记录。",
                     "补充缺失的记录", ev)
        else:
            self.add(None, "selected_weights", VERIFIED, facts,
                     "选定的权重文件与记录的哈希一致，并能对应到训练检查点和该轮的评估结果；这不代表已重新评估。",
                     evidence=ev)

    def _zip_copies(self, sel: dict[str, Any]) -> list[str]:
        """A sibling <folder>.zip that claims to hold the same files: compare names and sizes (zip headers only)."""
        folder = str(PurePosixPath(sel["path"]).parent)
        zrel = f"{folder}.zip"
        if zrel not in self.files or self.root is None:
            return []
        try:
            with zipfile.ZipFile(self.root / zrel) as zf:
                members = {PurePosixPath(i.filename).name: i.file_size for i in zf.infolist() if not i.is_dir()}
        except (zipfile.BadZipFile, OSError) as e:
            return [f"{zrel} 无法读取：{e}"]
        local = {PurePosixPath(r).name: self.files[r].artifact.size for r in self.files
                 if str(PurePosixPath(r).parent) == folder}
        same = {n for n in local if members.get(n) == local[n]}
        self.tools.append(ToolExecution("list_zip", {"path": zrel}, {"members": len(members), "same_name_and_size": len(same)}))
        return [f"{zrel} 含 {len(members)} 个文件，其中 {len(same)}/{len(local)} 个与文件夹中同名文件大小相同"
                + ("（未比较内容哈希）" if same else "")]

    def _manifest(self, rel: str, entries: list[dict[str, Any]], package: bool) -> None:
        """A hash inventory (path + sha256 per file): do the files still match what was recorded?

        package=True: a package manifest, whose folder should contain exactly the listed files.
        package=False: a project inventory (sha256sum format) that only covers the files it names."""
        self._subject = rel
        base = PurePosixPath(rel).parent
        matched, mismatched, missing = 0, [], []
        listed = set()
        for e in entries:
            # Entries are relative to the inventory's folder or to the project root, whichever exists.
            cands = [str(base / e["path"]), str(PurePosixPath(e["path"]))]
            target = next((t for t in cands if t in self.files), cands[0])
            listed.add(target)
            actual = self.tool("hash_file", {"path": target}, lambda t=target: self.hash_file(t)) if target in self.files else None
            if target not in self.files:
                missing.append(e["path"])
            elif actual != str(e["sha256"]).lower():
                mismatched.append(e["path"])
            else:
                matched += 1
        package_files = [r for r in self.files if r.startswith(f"{base}/") and r != rel] if package else []
        unlisted = [r for r in package_files if r not in listed]
        facts = [f"{rel} 列出 {len(entries)} 个文件：{matched} 个哈希一致，{len(mismatched)} 个不一致，{len(missing)} 个缺失"]
        if package:
            facts.append(f"包目录中未列入清单的文件 {len(unlisted)} 个" + (f"：{[PurePosixPath(u).name for u in unlisted[:3]]}" if unlisted else ""))
        facts += [f"不一致：{m}" for m in mismatched[:3]] + [f"缺失：{m}" for m in missing[:3]]
        ev = [self.ev(rel, role="secondary")]
        what = "包内文件" if package else "清单中的文件"
        # A dated or release inventory is a snapshot: later edits mean "no longer that version", not a contradiction.
        snapshot = bool(re.search(r"\d{4}-\d{2}-\d{2}|\d{8}|release|snapshot", PurePosixPath(rel).name, re.I))
        if mismatched and snapshot:
            self.add(None, "manifest_integrity", INSUFFICIENT, facts + ["该清单带日期或发布标记，是某一时刻的快照"],
                     f"{len(mismatched)} 个文件已不是该快照记录的版本，当前文件不能代表那次发布；其余文件未变。",
                     "如需复现该版本，从对应发布包取回原文件，而不是使用当前文件", ev, severity="warning")
        elif mismatched:
            self.add(None, "manifest_integrity", CONFLICTING, facts,
                     f"{what}在记录哈希之后被修改；若是有意更新，应同时更新哈希清单。", "确认改动来源，并更新或保留旧清单", ev)
        elif missing:
            self.add(None, "manifest_integrity", INSUFFICIENT, facts, "清单中的部分文件不在本目录中。", evidence=ev)
        else:
            self.add(None, "manifest_integrity", VERIFIED, facts,
                     f"{what}与记录的哈希逐个一致，记录之后没有被修改" + ("；清单外另有文件，见上。" if unlisted else "。"),
                     evidence=ev)

    def _comparability(self) -> None:
        self._subject = "eval_runs"
        runs = [r for r in self.eval_runs() if float(r.attrs.get("fraction", -1)) not in self.excluded and r.complete]
        if len(runs) < 2:
            return
        diffs = {}
        for k in COMPARABLE_KEYS + ("data_sha256",):
            vals = {repr(r.attrs.get(k)) for r in runs}
            if len(vals) > 1:
                diffs[k] = sorted(vals)[:3]
        facts = [f"比较 {len(runs)} 个纳入比较的评估运行的配置字段：{', '.join(COMPARABLE_KEYS + ('data_sha256',))}"]
        ev = [self.ev(f"{r.path}/config.json") for r in runs[:2]]
        if diffs:
            facts += [f"{k} 不一致：{v}" for k, v in diffs.items()]
            self.add(None, "comparability", CONFLICTING, facts, "被并列比较的运行配置不同，比较结果需要谨慎解读。",
                     "说明差异原因或重新运行", ev, severity="warning")
        else:
            self.add(None, "comparability", VERIFIED, facts,
                     "模型版本、脚本哈希、数据哈希、评分协议、seed 和生成设置一致；训练比例不同是比较的自变量。", evidence=ev)


_SHA_LINE = re.compile(r"^([0-9a-fA-F]{64})\s+\*?(\S.*?)\s*$")


def _sha256sum_entries(lines: list[str]) -> list[dict[str, str]]:
    """Parse `sha256sum` output ("<hex>  <path>"). Only treated as an inventory if most lines match."""
    body = [l for l in lines if l.strip() and not l.lstrip().startswith("#")]
    entries = [{"sha256": m[1].lower(), "path": m[2]} for l in body if (m := _SHA_LINE.match(l))]
    return entries if len(entries) >= 2 and len(entries) >= 0.8 * len(body) else []


def _summ(result: Any) -> Any:
    if isinstance(result, list) and len(result) > 10:
        return result[:10] + [f"…共 {len(result)} 项"]
    return result


def _round(actual: Any, places: int | None) -> str:
    d = Decimal(str(actual))
    if places is None:
        return str(d)
    return str(d.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP))


def _matches(claimed: Decimal, places: int | None, actual: Any) -> bool:
    d = Decimal(str(actual))
    if places is None:
        return d == claimed
    return d.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP) == claimed.quantize(Decimal(1).scaleb(-places))


def _fmt(value: Decimal | None, places: int | None) -> str:
    if value is None:
        return "—"
    return str(value.quantize(Decimal(1).scaleb(-places))) if places else str(int(value))


def _pct(f: Any) -> str:
    return "?" if f is None else f"{float(f) * 100:g}%"


def run_checks(files: dict[str, Parsed], runs: dict[str, Run], claims: list[Claim],
               decisions: dict[str, Any] | None = None, root: Path | None = None) -> Checker:
    ch = Checker(files, runs, decisions, root)
    ch.check(claims)
    return ch
