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
        self._table_no = getattr(self, "_table_no", 0)
        used: set[int] = set()
        i = 0
        while i < len(lines) - 1:
            if lines[i].lstrip().startswith("|") and re.match(r"^\s*\|?\s*:?-{3,}", lines[i + 1]):
                headers = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                roles = [_column_role(h) for h in headers]
                self._table_no += 1
                table = self._table = f"{path}#t{self._table_no}"
                self._groups = [""] * len(headers)
                self._section = ""
                sections = 0
                j = i + 2
                used.update({i, i + 1})
                while j < len(lines) and lines[j].lstrip().startswith("|"):
                    cells = [c.strip() for c in lines[j].strip().strip("|").split("|")]
                    used.add(j)
                    if _is_section(cells):
                        # | **Gender** | **AUROC** |: the rows below belong to this dataset and metric, each section its own table.
                        sections += 1
                        self._table = f"{table}/s{sections}"
                        self._section = _strip_markup(cells[0])
                        self._groups = [""] + [_strip_markup(c) for c in cells[1:]] + [""] * (len(headers) - len(cells))
                    else:
                        self._row(path, j + 1, lines[j], dict(zip(roles, cells)), headers, cells)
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
            # Not a fraction/epoch table: fall back to generic "row label x column header" value claims.
            if not self.generic_row(loc, headers, cells):
                self.unextracted.append(loc)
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

    # ------------------------------------------------------ generic tables
    def generic_row(self, loc: Locator, headers: list[str], cells: list[str]) -> bool:
        """Each number in a cell becomes a claim keyed by the row's leading text cells and its column header.

        A cell holding several numbers (97/3/2, 18（11）) gives one claim per number, so that each can be checked;
        the column it belongs to is `cell`, and `col` keeps a separate slot per position for column inference."""
        labels = []
        # A leading row number is part of the row's name when text follows it, or when the column says it is an id.
        if len(cells) > 1 and re.fullmatch(r"\d+", _strip_markup(cells[0])) and (
                not _is_numeric_cell(cells[1]) or (headers and ID_HEADER.search(headers[0]))):
            labels.append(_strip_markup(cells[0]))
        for k, cell in enumerate(cells[len(labels):]):
            # The first cell names the row unless it is plainly a number: "256 scenarios x 6" is a name, not a value.
            if _first_number(cell) is not None or (k + len(labels) > 0 and _is_numeric_cell(cell)):
                break
            labels.append(_strip_markup(cell))
        row = " ".join(l for l in labels if l).strip()
        start = len(labels)
        if not row:
            if not cells or _first_number(cells[0]) is None:
                return False
            if "±" in _strip_markup(cells[0]):
                # A measurement cannot name a row: | 0.643 ± 0.004 | 0.646 ± 0.003 | has no row name to check against.
                for i, cell in enumerate(cells):
                    if CELL_NUMBER.search(_strip_markup(cell)):
                        head = headers[i] if i < len(headers) else ""
                        self.unextracted.append(Locator(loc.path, line=loc.line, pointer=f"第{i + 1}列 {head}".strip(), text=_strip_markup(cell)))
                return True
            # Every cell is a number, so the first one is the row's key: | 20 | 0.826 | 76.69% |
            row, start = _strip_markup(cells[0]), 1
        scope = " ".join(s for s in (_row_scope(headers[0]) if headers else "", getattr(self, "_section", "")) if s)
        # | SST-2 | causal JEPA | ...: the first of several name cells is the row's block. A column can mean a
        # different field in each block (accuracy for SST-2, Spearman for STS-B).
        block = labels[0] if len(labels) >= 2 and labels[0] and not labels[0].isdigit() else ""
        added = False
        for i, cell in enumerate(cells[start:], start=start):
            if i < start or i >= len(headers):
                continue
            with_units = _with_units(cell)
            if with_units:
                self._compound_cell(loc, headers[i], self._groups[i] if i < len(self._groups) else "", row, i, cell,
                                    [(v, p, False) for v, p, _ in with_units], scope, block, [u for _, _, u in with_units])
                added = True
                continue
            parts = _compound(cell)
            if parts:
                self._compound_cell(loc, headers[i], self._groups[i] if i < len(self._groups) else "", row, i, cell, parts, scope,
                                    block)
                added = True
                continue
            num = _first_number(cell)
            if num is None:
                continue
            header = headers[i]
            group = self._groups[i] if i < len(self._groups) else ""
            value, places = num
            shown = _strip_markup(cell)
            scale = _header_scale(header)
            if scale == "1" and "%" in shown:
                scale = "pct"
            context = {"table": self._table, "column": header, "group": group, "row": row, "col": i, "scale": scale}
            if scope:
                context["scope"] = scope
            if block:
                context["block"] = block
            if getattr(self, "_section", ""):
                context["section"] = self._section
            std = re.search(r"±\s*(\d+(?:\.\d+)?)", shown)
            if std:
                context["std"] = std[1]
            self.add("table_value", loc.text or "", loc, context=context,
                     metric=f"{group} {header}".strip(), value=value, places=places, display=shown.split("[")[0].strip())
            added = True
        # A cell with a number that became no claim must say so: nobody would otherwise know it was never checked.
        for i, cell in enumerate(cells):
            if i == 0 or (start <= i < len(headers) and (_first_number(cell) is not None or _compound(cell) or _with_units(cell))):
                continue
            if CELL_NUMBER.search(_strip_markup(cell)):
                head = headers[i] if i < len(headers) else ""
                self.unextracted.append(Locator(loc.path, line=loc.line, pointer=f"第{i + 1}列 {head}".strip(), text=_strip_markup(cell)))
        return added

    def _compound_cell(self, loc: Locator, header: str, group: str, row: str, col: int, cell: str,
                       parts: list[tuple[Decimal, int, bool]], scope: str, block: str = "",
                       units: list[str] | None = None) -> None:
        names = [h.strip() for h in header.split("/")]
        names = names if len(names) == len(parts) else [header] * len(parts)
        # | Batch 1 median / p95 | 28.0 ms / 41.0 ms |: the row names each part when the header does not.
        row_parts = _row_parts(row, len(parts)) if len(parts) > 1 and len(set(names)) == 1 else None
        shown = _strip_markup(cell)
        for k, (value, places, pct) in enumerate(parts):
            unit = units[k] if units else ""
            scale = "pct" if pct else (unit_scale(unit) if unit else _header_scale(header))
            # Position within the cell is its own column for inference: 97/3/2 is three different fields.
            context = {"table": self._table, "column": header, "group": group, "row": row, "col": col + k / 10 if k else col,
                       "scale": scale}
            if len(parts) > 1:
                context.update({"cell": col, "part": k, "part_name": names[k]})
            if unit:
                context["unit"] = unit
            if row_parts:
                context["part_row"] = row_parts[k]
            if scope:
                context["scope"] = scope
            if block:
                context["block"] = block
            if getattr(self, "_section", ""):
                context["section"] = self._section
            metric = f"{group} {header}[{k + 1}]".strip() if len(parts) > 1 else f"{group} {header}".strip()
            self.add("table_value", loc.text or "", loc, context=context, metric=metric,
                     value=value, places=places, display=shown)

    def latex_tables(self, path: str, lines: list[str]) -> None:
        """tabular environments: \\multicolumn group headers, the header row before \\midrule, then data rows."""
        text = "\n".join(lines)
        # The body starts right after the column spec: the header may share a line with \\begin{tabular}.
        begin = r"\\begin\{tabular[x*]?\}(?:\[[^\]]*\])?(?:\{(?:[^{}]|\{[^{}]*\})*\})+"
        for m in re.finditer(begin + r"(.*?)\\end\{tabular[x*]?\}", text, re.S):
            start_line = text[:m.start(1)].count("\n") + 1
            body = m.group(1)
            rows, line_no = [], start_line
            rules = r"\\(toprule|midrule|bottomrule|hline|cmidrule\{[^}]*\})"
            for chunk in re.split(r"\\\\", body):
                bare = re.sub(rules, "", chunk)
                clean = bare.strip()
                lead = bare[:len(bare) - len(bare.lstrip())].count("\n")  # lines before the row, including rule lines
                if clean:
                    rows.append((line_no + lead, clean, "\\midrule" in chunk))
                line_no += chunk.count("\n")
            header_idx = next((i for i, (_, r, _) in enumerate(rows)
                               if i + 1 < len(rows) and rows[i + 1][2]), None)
            if header_idx is None:
                continue
            self._table_no = getattr(self, "_table_no", 0) + 1
            self._table = f"{path}#t{self._table_no}"
            headers = [_tex_clean(c) for c in _tex_cells(rows[header_idx][1])]
            groups = [""] * len(headers)
            for _, r, _ in rows[:header_idx]:
                col = 0
                for cell in r.split("&"):
                    mc = re.search(r"\\multicolumn\{(\d+)\}\{[^}]*\}\{(.*)\}", cell.strip())
                    span, label = (int(mc[1]), _tex_clean(mc[2])) if mc else (1, _tex_clean(cell))
                    for k in range(col, min(col + span, len(groups))):
                        groups[k] = label
                    col += span
            self._groups = groups
            for lineno, r, _ in rows[header_idx + 1:]:
                cells = [_tex_clean(c) for c in _tex_cells(r)]
                loc = Locator(path, line=lineno, text=re.sub(r"\s+", " ", r).strip()[:200])
                self.generic_row(loc, headers, cells)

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


ID_HEADER = re.compile(r"^(#|id|no\.?|num|index|case|编号|序号|案例)$", re.I)


def _strip_markup(cell: str) -> str:
    """Emphasis around a value: **0.91**, __0.91__, `0.91`, $0.91$. Spread signs become ±: $\\pm$, \\pm, +/-, +-."""
    text = re.sub(r"\*\*|__|`|\$", "", cell)
    return re.sub(r"\\pm(?![A-Za-z])|&plusmn;|\+/-|\+-", "±", text).strip()


def _is_section(cells: list[str]) -> bool:
    """A row that only names what follows: a bold first cell and no numbers anywhere."""
    first = cells[0].strip() if cells else ""
    return bool(re.fullmatch(r"(\*\*|__).+\1", first)) and not any(CELL_NUMBER.search(_strip_markup(c)) for c in cells)


CELL_NUMBER = re.compile(r"(?<![A-Za-z0-9_.])(?:\d+(?:\.\d+)?|\.\d+)%?(?![A-Za-z0-9_])")
# Where a second number can follow the first: 97/3/2, 18（11）, 42/42 = 100%, .7696，错3, 17对 / 0错. Anything else after a
# number (16GB, 230 L1, 2026-11-01, 256情境) is a name or a date, not a list of values.
COMPOUND_START = re.compile(r"^[-−+]?(?:\d+(?:\.\d+)?|\.\d+)%?\s*(?:/|（|\(|，|,|=|；|;|对|错|拒)")
# Seeds 0,1,2 or layers 512,256,64: a setting written as a list, not measurements. It is listed as not checked.
INTEGER_LIST = re.compile(r"\d+(?:,\d+)+")
# 10,717 is one number, alone or beside others (10,717 / 1,531). Groups of exactly three after one to three digits, and no list
# of any other shape around them: 97,3,2 and 0,843 and 512,256,64 stay as they are.
THOUSANDS = re.compile(r"(?<![A-Za-z0-9_.,])[1-9]\d{0,2}(?:,\d{3})+(?!\d|,\d)")
MAX_CELL_NUMBERS = 9  # beyond this the cell is prose


def _join_thousands(text: str) -> str:
    return THOUSANDS.sub(lambda m: m[0].replace(",", ""), text)


def _compound(cell: str) -> list[tuple[Decimal, int, bool]] | None:
    """The numbers of a cell that holds several, or a number with a note. None for anything else."""
    text = _join_thousands(_strip_markup(cell))
    if _first_number(cell) is not None or not COMPOUND_START.match(text) or INTEGER_LIST.fullmatch(text) \
            or re.fullmatch(r"\d{1,2}/\d{1,2}/\d{4}|\d{4}/\d{1,2}/\d{1,2}", text):
        return None
    out = []
    for m in CELL_NUMBER.finditer(text.replace("−", "")):
        num = parse_number(m[0])
        if num is None:
            return None
        pct = m[0].endswith("%")
        out.append((Decimal(m[0].rstrip("%")), num[1] - 2 if pct else num[1], pct))
    return out if 0 < len(out) <= MAX_CELL_NUMBERS else None


def _is_numeric_cell(cell: str) -> bool:
    # A list of integers is not checked, but it is not part of the row's name either.
    return _first_number(cell) is not None or _compound(cell) is not None or bool(INTEGER_LIST.fullmatch(_strip_markup(cell))) \
        or _unit_measurement(cell)


def _unit_measurement(cell: str) -> bool:
    """12.98 s, 1,348.9 MB, 28 ms / 41 ms are measurements. A whole number with a unit (16GB, 80 GB, 3 h) is as often a
    setting that names the row, so it stays part of the name, as before units were read."""
    parts = _with_units(cell)
    return bool(parts) and (len(parts) > 1 or any(p > 0 for _, p, _ in parts))


# A unit after a number says what the number measures: 12.98 s, 28.0 ms, 35.7 questions/s, 1,348.9 MB.
UNITS = ("questions/s", "samples/s", "tokens/s", "images/s", "req/s", "tok/s", "img/s", "it/s", "q/s", "qps",
         "seconds", "minutes", "hours", "secs", "sec", "min", "ms", "us", "µs", "μs", "s", "h",
         "kib", "mib", "gib", "kb", "mb", "gb", "tb")
_ONE_UNIT = r"([-−+]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][-+]?\d+)?)\s*(" + "|".join(re.escape(u) for u in UNITS) + r")(?![A-Za-z0-9_/])"
UNIT_CELL = re.compile(r"\s*" + _ONE_UNIT + r"(?:\s*/\s*" + _ONE_UNIT + r")*\s*", re.I)


def _with_units(cell: str) -> list[tuple[Decimal, int, str]] | None:
    """[(value, places, unit)] for a cell of numbers that each carry a unit: "28.0 ms / 41.0 ms". None otherwise."""
    text = _join_thousands(_strip_markup(cell)).replace("−", "-")
    if not UNIT_CELL.fullmatch(text):
        return None
    out = []
    for m in re.finditer(_ONE_UNIT, text, re.I):
        num = parse_number(m[1])
        if num is None:
            return None
        out.append((num[0], num[1], m[2].lower().replace("μ", "µ")))
    return out if 0 < len(out) <= MAX_CELL_NUMBERS else None


def unit_scale(unit: str) -> str:
    """The scale a unit cell is compared under first; scale_options adds the other plausible storage."""
    return {"ms": "ms", "us": "us", "µs": "us"}.get(unit, "1")


def _row_parts(row: str, n: int) -> list[str] | None:
    """"Batch 1 median / p95" with a two-number cell: the parts are "Batch 1 median" and "Batch 1 p95"."""
    segs = [x.strip() for x in row.split("/")]
    if len(segs) != n or not all(segs):
        return None
    prefix = segs[0].rsplit(" ", 1)[0] if " " in segs[0] else ""
    return [segs[0]] + [f"{prefix} {x}".strip() for x in segs[1:]]


def _row_scope(header: str) -> str:
    """"配置（ensemble）": what the first column's header says about every row."""
    m = re.search(r"[（(]([^）)]*)[）)]", header)
    return m[1].strip() if m else ""


def _first_number(cell: str) -> tuple[Decimal, int] | None:
    m = re.match(r"^\s*([-−+]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][-+]?\d+)?)\s*%?\s*(?:±\s*\d+(?:\.\d+)?(?:[eE][-+]?\d+)?\s*%?)?(?:\s*\[.*\])?\s*$",
                 _join_thousands(_strip_markup(cell)))
    if not m:
        return None
    return parse_number(m[1].replace("−", "-"))


def _header_scale(header: str) -> str:
    """How a reported number maps onto the stored value: percent, or 10^k-scaled columns like "10^3 R"."""
    k = re.search(r"10\^\{?(\d+)\}?", header)
    if k:
        return f"e-{k[1]}"
    if re.search(r"毫秒|(?<![a-zA-Z])ms(?![a-zA-Z])", header):
        return "ms"
    return "pct" if "%" in header else "1"


def _tex_cells(row: str) -> list[str]:
    return [c.strip() for c in row.split("&")]


def _tex_clean(cell: str) -> str:
    c = re.sub(r"\\(textbf|textit|emph|mathrm|text)\{([^}]*)\}", r"\2", cell)
    c = c.replace("\\pm", "±").replace("\\%", "%").replace("$", "").replace("\\", "")
    return re.sub(r"\s+", " ", c).strip()


def extract(files: dict[str, Parsed], reports: list[str], user_claims: Path | None = None) -> tuple[list[Claim], list[Locator]]:
    ex = Extractor()
    for rel in reports:
        p = files.get(rel)
        if p is not None and p.artifact.kind == "latex":
            ex.latex_tables(rel, p.lines)
            continue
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
