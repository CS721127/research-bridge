"""Extract checkable claims from research reports (Markdown), plus user-supplied claims.

Phase 1 uses explicit rules: report tables and a short list of sentence patterns. Anything numeric the
rules do not understand is returned as an "unextracted" statement so the report can show it as not checked,
instead of silently ignoring it. Generic prose is never turned into a "result" claim.
"""

from __future__ import annotations

import hashlib
import json
import re
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from .ingest import Parsed
from .model import Claim, Locator

METRICS = {"precision": "precision", "recall": "recall", "f1": "f1", "f1-score": "f1", "accuracy": "accuracy",
           "acc": "accuracy", "micro f1": "f1", "macro f1": "macro_f1"}
NUM = r"[0-9]+(?:\.[0-9]+)?%?"


def parse_number(text: str) -> tuple[Decimal, int] | None:
    """'67.07%' -> (0.6707, 4); '0.81' -> (0.81, 2). Places are counted on the 0..1 scale."""
    t = text.strip().replace(",", "")
    pct = t.endswith("%")
    t = t.rstrip("%").strip()
    try:
        d = Decimal(t)
    except InvalidOperation:
        return None
    places = max(0, -d.as_tuple().exponent)
    if pct:
        return d / 100, places + 2
    return d, places


def _fraction(text: str) -> float | None:
    m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*%\s*", text)
    return float(m[1]) / 100 if m else None


def _column_role(header: str) -> str | None:
    h = re.sub(r"\s+", " ", header.strip().lower())
    if h in METRICS:
        return f"metric:{METRICS[h]}"
    if "最佳" in h and ("轮" in h or "epoch" in h) or h in ("best epoch", "selected epoch"):
        return "best_epoch"
    if h in ("轮次", "epoch", "轮"):
        return "epoch"
    if "比例" in h or h in ("fraction", "data fraction", "train fraction"):
        return "fraction"
    if re.fullmatch(r"tp ?/ ?fp ?/ ?fn", h):
        return "tp_fp_fn"
    if "训练篇数" in h or h in ("train docs", "training documents"):
        return "training_documents"
    if "json" in h and ("失败" in h or "invalid" in h):
        return "invalid_json_documents"
    return None


def claim_key(c: Claim) -> str:
    """Content-derived key: same file, same statement, same kind/metric/context -> same key, wherever it moves."""
    basis = json.dumps([c.kind, c.locator.path, re.sub(r"\s+", " ", c.text), c.metric,
                        sorted((k, str(v)) for k, v in c.context.items())], ensure_ascii=False)
    return "c-" + hashlib.sha1(basis.encode()).hexdigest()[:10]


class Extractor:
    def __init__(self) -> None:
        self.claims: list[Claim] = []
        self.unextracted: list[Locator] = []

    def add(self, kind: str, text: str, loc: Locator, **kw: Any) -> None:
        c = Claim(id=f"C{len(self.claims) + 1:03d}", kind=kind, text=text.strip(), locator=loc, **kw)
        c.key = claim_key(c)
        self.claims.append(c)


    # ------------------------------------------------------------- tables
    def tables(self, path: str, lines: list[str]) -> set[int]:
        used: set[int] = set()
        i = 0
        while i < len(lines) - 1:
            if lines[i].lstrip().startswith("|") and re.match(r"^\s*\|?\s*:?-{3,}", lines[i + 1]):
                headers = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                roles = [_column_role(h) for h in headers]
                j = i + 2
                used.update({i, i + 1})
                while j < len(lines) and lines[j].lstrip().startswith("|"):
                    cells = [c.strip() for c in lines[j].strip().strip("|").split("|")]
                    self._row(path, j + 1, lines[j], dict(zip(roles, cells)), headers, cells)
                    used.add(j)
                    j += 1
                i = j
            else:
                i += 1
        return used

    def _row(self, path: str, lineno: int, raw: str, row: dict, headers: list[str], cells: list[str]) -> None:
        loc = Locator(path, line=lineno, text=raw.strip())
        ctx: dict[str, Any] = {}
        if row.get("fraction") and _fraction(row["fraction"]) is not None:
            ctx["fraction"] = _fraction(row["fraction"])
        if row.get("epoch", "").isdigit():
            ctx["epoch"] = int(row["epoch"])
        if row.get("best_epoch", "").isdigit():
            ctx["epoch"] = int(row["best_epoch"])
            ctx["selected"] = True
            self.add("best_epoch", raw, loc, context=dict(ctx), value=Decimal(ctx["epoch"]), places=0)
        if "fraction" not in ctx or "epoch" not in ctx:
            self.unextracted.append(loc)  # a metric row we cannot attach to a run
            return
        for role, cell in row.items():
            if role and role.startswith("metric:"):
                num = parse_number(cell)
                if num:
                    self.add("metric", raw, loc, context=dict(ctx), metric=role[7:], value=num[0], places=num[1],
                             display=cell)
        if row.get("tp_fp_fn"):
            parts = [p.strip() for p in row["tp_fp_fn"].split("/")]
            if len(parts) == 3 and all(p.isdigit() for p in parts):
                for name, p in zip(("tp", "fp", "fn"), parts):
                    self.add("count", raw, loc, context=dict(ctx), metric=name, value=Decimal(p), places=0)
        for name in ("training_documents", "invalid_json_documents"):
            if row.get(name, "").isdigit():
                self.add("count", raw, loc, context=dict(ctx), metric=name, value=Decimal(row[name]), places=0)

    # ---------------------------------------------------------- sentences
    SENTENCE_RULES: list[tuple[str, re.Pattern]] = [
        ("best_bullet", re.compile(r"(\d+(?:\.\d+)?)%\s*[：:]\s*第\s*(\d+)\s*轮[，,]\s*F1\s*=\s*(" + NUM + ")")),
        ("verification_count", re.compile(r"(\d+)\s*次完整验证均通过")),
        ("test_not_evaluated", re.compile(r"尚未评估(?:最终)?\s*test|test\s*未评估|不评估\s*test|test (?:set )?(?:was )?not evaluated", re.I)),
        ("seed", re.compile(r"seed\s*=\s*(\d+)", re.I)),
        ("dev_size", re.compile(r"(\d+)\s*篇（\s*(\d+)\s*个[^）]*提及\s*）")),
        ("excluded", re.compile(r"取消[^。]*?(\d+)%[^。]*?不纳入比较")),
        ("selection_rule", re.compile(r"最高[^。；]*?F1[^。；]*?同分取较早|maximum[^.;]*F1[^.;]*earliest", re.I)),
    ]
    # "- 每轮权重及优化器：train_XXX/checkpoints/checkpoint-*/。" -> these items live under this path pattern.
    LOCATED = re.compile(r"^\s*[-*]\s*([^：:]{2,30})[：:]\s*([\w.*\-]+(?:/[\w.*\-]*)+/?)")
    RETAINED = {"原始预测": "predictions", "逐篇预测": "predictions", "错误明细": "error_details",
                "模型检查点": "checkpoints", "检查点": "checkpoints", "权重": "weights", "优化器": "optimizer",
                "代码": "code", "评分核对": "verification", "错误": "error_details", "日志": "logs"}

    def sentences(self, path: str, lines: list[str], skip: set[int]) -> None:
        for i, line in enumerate(lines):
            if i in skip or not line.strip() or line.lstrip().startswith("#"):
                continue
            loc = Locator(path, line=i + 1, text=line.strip())
            hit = False
            for name, rx in self.SENTENCE_RULES:
                for m in rx.finditer(line):
                    hit = True
                    if name == "best_bullet":
                        frac, ep = float(m[1]) / 100, int(m[2])
                        f1 = parse_number(m[3])
                        self.add("best_epoch", line, loc, context={"fraction": frac, "epoch": ep, "selected": True},
                                 value=Decimal(ep), places=0)
                        if f1:
                            self.add("metric", line, loc, context={"fraction": frac, "epoch": ep, "selected": True},
                                     metric="f1", value=f1[0], places=f1[1], display=m[3])
                        if "五轮已完成" in line or "selection complete" in line.lower():
                            self.add("selection_complete", line, loc, context={"fraction": frac})
                    elif name == "verification_count":
                        self.add("verification_count", line, loc, value=Decimal(m[1]), places=0)
                    elif name == "test_not_evaluated":
                        self.add("test_not_evaluated", line, loc)
                    elif name == "seed":
                        self.add("seed", line, loc, value=Decimal(m[1]), places=0)
                    elif name == "dev_size":
                        self.add("dev_size", line, loc, context={"gold_mentions": int(m[2])}, value=Decimal(m[1]), places=0)
                    elif name == "excluded":
                        self.add("excluded", line, loc, context={"fraction": float(m[1]) / 100})
                    elif name == "selection_rule":
                        self.add("selection_rule", line, loc)
            located = self.LOCATED.match(line)
            if located:
                items = sorted({v for k, v in self.RETAINED.items() if k in located[1]})
                if items:
                    hit = True
                    self.add("located", line, loc, context={"items": items, "path": located[2].rstrip("/")})
            # Only explicit retention statements: an artifact list ("预测、错误明细和代码均保留") or 均/都保留.
            # "保留证据" describes what a program does on failure, not which files were kept.
            if "保留" in line and "保留证据" not in line and not located:
                items = sorted({v for k, v in self.RETAINED.items() if k in line})
                if len(items) >= 2 or (items and re.search(r"[均都]保留", line)):
                    hit = True
                    self.add("retained", line, loc, context={"items": items})
            if not hit and re.search(r"\d+(?:\.\d+)?\s*%|\bF1\b|precision|recall", line, re.I):
                self.unextracted.append(loc)


def extract(files: dict[str, Parsed], reports: list[str], user_claims: Path | None = None) -> tuple[list[Claim], list[Locator]]:
    ex = Extractor()
    for rel in reports:
        p = files.get(rel)
        if p is None or p.artifact.kind != "markdown":
            continue
        used = ex.tables(rel, p.lines)
        ex.sentences(rel, p.lines, used)
    if user_claims and user_claims.exists():
        for i, c in enumerate(json.loads(user_claims.read_text()), 1):
            num = parse_number(str(c["value"])) if c.get("value") is not None else None
            ex.add(c["kind"], c.get("text", ""), Locator(str(user_claims.name), line=i, text=c.get("text")),
                   context=c.get("context", {}), metric=c.get("metric"),
                   value=num[0] if num else None, places=num[1] if num else None, source="user")
    return ex.claims, ex.unextracted
