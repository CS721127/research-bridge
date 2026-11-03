"""Deterministic checks: claims against runs, and project-level consistency checks.

Status rules (transition doc §3):
  verified              a matching raw run record exists and the deterministic check passes
  conflicting           two locatable sources give incompatible records for the same thing
  insufficient_evidence the claim may be right, but the material to check it is missing or ambiguous
  not_checked           material exists but no check was run (e.g. a statement the extractor cannot parse)
Absence of evidence is reported as insufficient, never as conflicting.
"""

from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal
from pathlib import PurePosixPath
from typing import Any, Callable

from .ingest import Parsed
from .model import (CONFLICTING, INSUFFICIENT, NOT_CHECKED, VERIFIED, Claim, Evidence, Finding, Locator, Run,
                    ToolExecution)
from .resolve import basename

COMPARABLE_KEYS = ("model", "revision", "script_sha256", "protocol", "seed", "inference_precision", "generation_settings")
ITEM_FILES = {"predictions": "predictions.jsonl", "error_details": "error_details.json",
              "verification": "verification.json"}


class Checker:
    def __init__(self, files: dict[str, Parsed], runs: dict[str, Run], decisions: dict[str, Any] | None = None):
        self.files = files
        self.runs = runs
        self.decisions = decisions or {}
        self.findings: list[Finding] = []
        self.tools: list[ToolExecution] = []
        self.excluded: set[float] = set()
        self._field_notes: dict[str, list[str]] = {}
        self.plan = self._find_plan()

    # ------------------------------------------------------------ helpers
    def tool(self, name: str, args: dict[str, Any], fn: Callable[[], Any]) -> Any:
        """Run one read-only check and keep a trace of it (arguments, result or error)."""
        try:
            result = fn()
            self.tools.append(ToolExecution(name, args, _summ(result)))
            return result
        except Exception as e:
            self.tools.append(ToolExecution(name, args, None, ok=False, error=f"{type(e).__name__}: {e}"))
            return None

    def add(self, claim: Claim | None, check: str, status: str, facts: list[str], inference: str = "",
            action: str = "", evidence: list[Evidence] | None = None, severity: str | None = None,
            needs_review: bool = False) -> Finding:
        sev = severity or {CONFLICTING: "error", INSUFFICIENT: "warning"}.get(status, "info")
        f = Finding(id=f"F{len(self.findings) + 1:03d}", claim_id=claim.id if claim else None, check=check,
                    status=status, facts=facts, inference=inference, action=action, evidence=evidence or [],
                    severity=sev, needs_review=needs_review)
        self.findings.append(f)
        return f

    def sha(self, path: str) -> str | None:
        p = self.files.get(path)
        return p.artifact.sha256 if p else None

    def ev(self, path: str, value: Any = None, role: str = "primary", **loc: Any) -> Evidence:
        return Evidence(Locator(path, **loc), value=value, sha256=self.sha(path), role=role)

    def _find_plan(self) -> dict[str, Any]:
        for rel in sorted(self.files):
            p = self.files[rel]
            if PurePosixPath(rel).name in ("plan.json", "protocol.json") and isinstance(p.data, dict):
                if "candidate_epochs" in p.data or "epochs" in p.data:
                    return {**p.data, "_path": rel}
        return {}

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
        chosen = self.decisions.get("claim_run", {}).get(claim.id)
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
        logs = [rel for rel in self.files if rel.startswith("logs/") and f"_{int(round(frac * 100)):03d}_" in rel]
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
        pattern = c.context["path"]
        rx = re.compile("^" + re.escape(pattern).replace("XXX", r"\d+").replace("N", r"\d+").replace(r"\*", r"[^/]+") + "$")
        dirs = sorted({str(PurePosixPath(rel).parent) for rel in self.files if rx.match(str(PurePosixPath(rel).parent))})
        if not dirs and pattern.rstrip("/").endswith("logs"):
            dirs = ["logs"]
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
                facts.append(f"checkpoints：{len(have)}/{len(train_runs)} 个训练目录有 checkpoint 子目录；"
                             f"{n_w}/{n_ckpt} 个 checkpoint 含权重文件")
                # A model checkpoint without weights cannot be loaded, so folders alone do not support the claim.
                if len(have) < len(train_runs) or not train_runs or n_w < n_ckpt:
                    absent.append(item)
            elif item in ("weights", "optimizer"):
                fname = ("adapter_model.safetensors", "model.safetensors", "pytorch_model.bin") if item == "weights" else ("optimizer.pt",)
                targets = dirs if dirs is not None else [f"{r.path}/checkpoints/checkpoint-{s}" for r in train_runs for s in r.attrs.get("checkpoints", [])]
                have = [d for d in targets if any(f"{d}/{n}" in self.files for n in fname)]
                facts.append(f"{item}：{len(have)}/{len(targets)} 个 checkpoint 目录含 {'/'.join(fname)}")
                if len(have) < len(targets) or not targets:
                    absent.append(item)
            elif item == "code":
                have = [rel for rel in self.files if rel.endswith((".py", ".ipynb"))]
                facts.append(f"code：{len(have)} 个 .py/.ipynb 文件")
                if not have:
                    absent.append(item)
            elif item == "logs":
                have = [rel for rel in self.files if rel.endswith(".log")]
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
        if {"weights", "checkpoints"} & set(absent) and "without_weights" in "".join(self.files):
            inference += " 本目录名/文件名包含 without_weights，权重可能被单独打包。"
        self.add(c, "retained", status, facts, inference, "" if status == VERIFIED else "确认这些文件的保存位置",
                 [Evidence(c.locator)])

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
        for r in sorted(self.runs.values(), key=lambda r: r.id):
            amb = [n for n in r.notes if "fraction=" in n and "training_fraction" in n]
            if amb:
                self._field_notes.setdefault("评估配置中 fraction 与 training_fraction 取值不同", []).append(
                    f"{r.id}（{amb[0].split('；')[0].replace('config.json 中 ', '')}）")
        for note, ids in sorted(self._field_notes.items()):
            self.add(None, "field_ambiguity", INSUFFICIENT,
                     [f"{note}：共 {len(ids)} 个评估运行，例如 {ids[0]}",
                      "目录名与 training_fraction 一致，因此本报告按 training_fraction 判断训练比例"],
                     "同一配置里有两个都可能表示“比例”的字段且取值不同，含义需要确认。",
                     "确认评估配置中 fraction 字段的含义；若是记录错误，可在之后的运行中修正",
                     [self.ev(f"{ids[0].split('（')[0]}/config.json", pointer="/fraction")], severity="warning", needs_review=True)
        failed = [p.artifact for p in self.files.values() if p.artifact.parse_status == "failed" or p.artifact.error]
        for a in failed:
            self.add(None, "parse", INSUFFICIENT, [f"{a.path}：{a.error}"], "该文件不能作为证据使用。", "检查文件是否完整",
                     [Evidence(Locator(a.path), sha256=a.sha256)])

    def _summary(self, s: dict[str, Any]) -> None:
        mismatches, checked, missing, ckpt_bad = [], 0, [], []
        for i, rec in enumerate(s["records"]):
            rid = basename(str(rec["evaluation"]))
            run = self.runs.get(rid)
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
                train = next((t for t in self.runs.values() if t.kind == "train"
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

    def _comparability(self) -> None:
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
               decisions: dict[str, Any] | None = None) -> Checker:
    ch = Checker(files, runs, decisions)
    ch.check(claims)
    return ch
