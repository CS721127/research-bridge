"""Find reported numbers in structured result files, and infer which result key a report column maps to.

Value-only matches are weak (a 2-decimal number appears by chance in large projects), so a candidate must
also match the claim's row label. A report column is mapped to a result key only when several rows agree,
and each cell is then checked against that key: equal is verified, different is a real conflict.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from pathlib import PurePosixPath
from typing import Any, Iterator

from .ingest import Parsed

HEX_NAME = re.compile(r"^[0-9a-f]{12,}$")  # per-sample records named by hash, not aggregate results
MAX_INDEX_BYTES = 5 * 1024 * 1024
STATS = {"mean", "value", "median", "estimate", "point", "avg", "average"}
CONTAINERS = {"backbones", "backbone", "methods", "method", "results", "result", "metrics", "summary", "main",
              "data", "values", "stats", "by", "per", "all", "table", "rows", "items", "runs"}
LABEL_KEYS = {"method", "name", "model", "backbone", "id", "label", "variant", "config", "signal", "group", "mode"}
BUCKET = 10_000


def tokens(text: str) -> list[str]:
    # No camelCase splitting: names like StyTr2 and AdaIN must stay one word to match "stytr2" and "adain".
    return [t for t in re.split(r"[^0-9a-zA-Z一-鿿]+", str(text).lower()) if t]


@dataclass
class Entry:
    path: str
    pointer: str
    value: float
    leaf: str
    labels: frozenset[str]  # tokens naming the row: non-leaf path segments and label fields, minus containers
    keys: tuple[str, ...] = ()  # JSON path segments; empty for CSV cells
    parent: dict | None = None  # the record holding this value; its other fields can name a condition


@dataclass
class Index:
    buckets: dict[int, list[Entry]] = field(default_factory=dict)
    by_leaf: dict[tuple[str, str], list[Entry]] = field(default_factory=dict)
    by_path: dict[str, list[Entry]] = field(default_factory=dict)
    located: dict[tuple[str, str, frozenset[str]], list[Entry]] = field(default_factory=dict)  # entries_for cache
    voted: dict[tuple, frozenset] = field(default_factory=dict)  # _cell_votes cache; cleared when a value changes
    files: int = 0
    entries: int = 0

    def add(self, e: Entry) -> None:
        self.buckets.setdefault(int(round(e.value * BUCKET)), []).append(e)
        self.by_leaf.setdefault((e.path, e.leaf), []).append(e)
        self.by_path.setdefault(e.path, []).append(e)
        self.entries += 1

    def matching(self, target: Decimal, places: int) -> list[Entry]:
        """Entries whose value rounds (half up) to target at the given decimal places."""
        half = Decimal(1).scaleb(-places) / 2
        lo, hi = float(target - half), float(target + half)
        out = []
        for b in range(int(math.floor(lo * BUCKET)) - 1, int(math.ceil(hi * BUCKET)) + 2):
            for e in self.buckets.get(b, []):
                if _rounds_to(e.value, target, places):
                    out.append(e)
        return out


def _rounds_to(value: float, target: Decimal, places: int) -> bool:
    q = Decimal(1).scaleb(-places)
    return Decimal(repr(value)).quantize(q, rounding=ROUND_HALF_UP) == target.quantize(q)


def _label_tokens(parts: list[str]) -> frozenset[str]:
    out = set()
    for p in parts:
        if p.isdigit():
            continue
        out.update(t for t in tokens(p) if t not in CONTAINERS and t not in STATS)
    return frozenset(out)


def _walk(x: Any, keys: list[str], labels: list[str],
          parent: dict | None = None) -> Iterator[tuple[list[str], list[str], float, dict | None]]:
    if isinstance(x, dict):
        extra = [str(v) for k, v in x.items() if str(k).lower() in LABEL_KEYS and isinstance(v, str)]
        for k, v in x.items():
            yield from _walk(v, keys + [str(k)], labels + extra, x)
    elif isinstance(x, list):
        for i, v in enumerate(x):
            yield from _walk(v, keys + [str(i)], labels, parent)
    elif isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x):
        yield keys, labels, float(x), parent


def _leaf(keys: list[str]) -> str:
    named = [k for k in keys if not k.isdigit()]
    if not named:
        return ""
    if named[-1].lower() in STATS and len(named) > 1:
        return f"{named[-2]}/{named[-1]}"
    return named[-1]


def build_index(files: dict[str, Parsed]) -> Index:
    idx = Index()
    for rel, p in sorted(files.items()):
        a = p.artifact
        if a.kind not in ("json", "csv") or a.size > MAX_INDEX_BYTES or HEX_NAME.match(PurePosixPath(rel).stem):
            continue
        idx.files += 1
        if a.kind == "json":
            for keys, labels, value, parent in _walk(p.data, [], []):
                leaf = _leaf(keys)
                lab = _label_tokens([k for k in keys if k not in leaf.split("/")] + labels)
                idx.add(Entry(rel, "/" + "/".join(keys), value, leaf, lab, tuple(keys), parent))
        elif isinstance(p.data, list):
            for i, row in enumerate(p.data, start=2):  # line 1 is the header
                if not isinstance(row, dict):
                    continue
                labels = [v for v in row.values() if isinstance(v, str) and not _is_number(v)]
                for col, v in row.items():
                    if isinstance(v, str) and _is_number(v):
                        idx.add(Entry(rel, f"line {i}/{col}", float(v), str(col), _label_tokens(labels), (), row))
    return idx


def _is_number(s: str) -> bool:
    try:
        return math.isfinite(float(s))
    except (TypeError, ValueError):
        return False


def label_score(claim_tokens: set[str], entry: Entry) -> float:
    """How well an entry's row labels match the claim's row label.

    exact token = 1; a one-letter abbreviation that starts a label word ("E" ~ "endpoint") = 0.5;
    a shared stem of 5+ letters ("projection" ~ "projected") = 0.5; unmatched entry label words cost 0.25."""
    score, used = 0.0, set()
    for t in claim_tokens:
        if t in entry.labels:
            score += 1
            used.add(t)
            continue
        for u in entry.labels:
            if u in used:
                continue
            if (len(t) == 1 and u.startswith(t)) or (len(t) >= 5 and len(u) >= 5 and _common_prefix(t, u) >= 5):
                score += 0.5
                used.add(u)
                break
    return score - 0.25 * len(entry.labels - used)


def _common_prefix(a: str, b: str) -> int:
    n = 0
    for x, y in zip(a, b):
        if x != y:
            break
        n += 1
    return n


def _token_matches(t: str, u: str) -> bool:
    return t == u or (len(t) == 1 and u.startswith(t)) or (len(t) >= 5 and len(u) >= 5 and _common_prefix(t, u) >= 5)


def template(entry: Entry, claim_tokens: set[str]) -> str:
    """The entry's location with row-specific parts wildcarded: /backbones/*/methods/*/coverage.

    Rows of one report column should share a template; validation and test MAE do not."""
    if not entry.keys:
        return f"column:{entry.leaf}"
    n_leaf = len(entry.leaf.split("/"))
    parts = []
    for i, k in enumerate(entry.keys):
        is_row = i < len(entry.keys) - n_leaf and (
            k.isdigit() or any(_token_matches(t, u) for t in claim_tokens for u in tokens(k)))
        parts.append("*" if is_row else k)
    return "/" + "/".join(parts)


def scale_options(scale: str) -> list[str]:
    """A "%" or "ms" header does not say how the file stores the number; multi-row agreement decides."""
    return {"pct": ["pct", "1"], "ms": ["1", "e-3"]}.get(scale, [scale])


def scaled_target(value: Decimal, places: int, scale: str) -> tuple[Decimal, int]:
    if scale == "pct":
        return value / 100, places + 2
    if scale.startswith("e-"):
        k = int(scale[2:])
        return value.scaleb(-k), places + k
    return value, places


def label_hits(claim_tokens: set[str], entries: list[Entry]) -> list[Entry]:
    """Entries naming this row at all. The gate is yes/no: path words like raw/test/correlation describe the
    column, so they may lower a score (to rank similar rows) but must not rule a row out."""
    return [e for e in entries if any(_token_matches(t, u) for t in claim_tokens for u in e.labels)]


def best_by_label(claim_tokens: set[str], entries: list[Entry]) -> tuple[float, list[Entry]]:
    scored = [(label_score(claim_tokens, e), e) for e in label_hits(claim_tokens, entries)]
    if not scored:
        return 0.0, []
    top = max(s for s, _ in scored)
    return top, [e for s, e in scored if s == top]


def claim_tokens(c: Any) -> set[str]:
    # Parentheticals in a column group ("StyTr2 (primary)") describe the role, not the row.
    group = re.sub(r"\(.*?\)", " ", c.context.get("group", ""))
    return set(tokens(c.context["row"])) | set(tokens(group))


def infer_column_maps(claims: list[Any], idx: Index) -> dict[tuple[str, int], dict[str, Any]]:
    """For each report column, the (file, path template) that label-matched value hits agree on across rows.

    A mapping needs a majority of the column's rows. Two files tied on support corroborate each other; two
    templates tied inside one file are ambiguous. Locations that agree on all rows but one are kept as alternates:
    if results are stored twice and the copies differ, that is a conflict, not a reason to pick the matching one."""
    by_col: dict[tuple[str, int], list[Any]] = {}
    for c in claims:
        by_col.setdefault((c.context["table"], c.context["col"]), []).append(c)
    maps = {}
    for col_key, cs in by_col.items():
        votes: Counter = Counter()
        for c in cs:
            votes.update(_cell_votes(c, idx))
        if not votes:
            continue
        n = max(votes.values())
        if n < 2 or n * 2 <= len(cs):  # a row agreeing with itself, or a minority, says nothing about the column
            continue
        tied: dict[str, list[tuple[str, str]]] = {}
        for (path, tpl, sc), v in votes.items():
            if v == n:
                tied.setdefault(path, []).append((tpl, sc))
        tied = {p: _prefer_single_valued(ts, p, cs, idx) for p, ts in tied.items()}
        usable = sorted((p for p, ts in tied.items() if len(ts) == 1), key=lambda p: (not p.endswith(".json"), p))
        if usable:
            tpl, sc = tied[usable[0]][0]
            m = {"path": usable[0], "template": tpl, "scale": sc, "support": n, "rows": len(cs), "also": usable[1:]}
            m["condition"] = _infer_condition(cs, idx, m)
            m["alternates"] = _alternates(votes, m, n)
            maps[col_key] = m
    return maps


def _alternates(votes: Counter, m: dict[str, Any], n: int) -> list[dict[str, Any]]:
    """Other records of the same column. The same template in another file is a copy; a differently named field must
    agree on at least three rows, so that merely similar columns (conditional vs unconditional gain) stay out."""
    out = []
    for (path, tpl, sc), v in votes.items():
        if (path, tpl) == (m["path"], m["template"]):
            continue
        need = max(1, n - 1) if tpl == m["template"] else max(3, n - 1)
        if v >= need:
            out.append({"path": path, "template": tpl, "scale": sc, "support": v})
    return sorted(out, key=lambda a: (a["path"], a["template"]))


def _cell_votes(c: Any, idx: Index) -> frozenset:
    """Every label-matching location votes. Voting only for the top label score would let per-seed records that
    round the same way outvote the aggregate the column actually reports. Zero votes for nothing: it is the most
    common number in any result file, so two zeros would look like an agreeing column."""
    if not c.value:
        return frozenset()
    ctoks = claim_tokens(c)
    scale = c.context.get("scale", "1")
    key = (c.value, c.places, scale, frozenset(ctoks))
    if key not in idx.voted:
        seen = set()
        for sc in scale_options(scale):
            target, places = scaled_target(c.value, c.places, sc)
            seen |= {(e.path, template(e, ctoks), sc) for e in label_hits(ctoks, idx.matching(target, places))}
        idx.voted[key] = frozenset(seen)
    return idx.voted[key]


def _prefer_single_valued(tied: list[tuple[str, str]], path: str, cs: list[Any], idx: Index) -> list[tuple[str, str]]:
    """Among tied locations keep those with one value per row: /history/*/epoch holds every epoch, so it matches
    any epoch number by construction, while /selected_epoch agreeing across rows actually says something."""
    if len(tied) < 2:
        return tied
    def single(tpl: str) -> int:
        return sum(1 for c in cs if len(entries_for(idx, path, tpl, claim_tokens(c))) == 1)
    top = max(single(tpl) for tpl, _ in tied)
    return [(tpl, sc) for tpl, sc in tied if single(tpl) == top]


def _scalar_fields(e: Entry) -> dict[str, str]:
    return {str(k): repr(v) for k, v in (e.parent or {}).items()
            if k != e.leaf and isinstance(v, (str, int, float, bool)) and v is not None}


def _infer_condition(cs: list[Any], idx: Index, m: dict[str, Any]) -> dict[str, str]:
    """When a row has several records (e.g. one per budget), a field value held by the matching record of most such
    rows names the column's condition (budget=0.5). Only fields that actually vary count. A majority, not every
    row: one wrong cell must show up as a conflict under the condition, not erase the condition."""
    seen: Counter = Counter()
    rows = 0
    for c in cs:
        target, places = scaled_target(c.value, c.places, m["scale"])
        ctoks = claim_tokens(c)
        _, best = best_by_label(ctoks, entries_for(idx, m["path"], m["template"], ctoks))
        if len({e.value for e in best}) < 2:
            continue
        hits = [e for e in best if _rounds_to(e.value, target, places)]
        if not hits:
            continue
        rows += 1
        fields = _scalar_fields(hits[0])
        varying = {k for k in fields if len({_scalar_fields(e).get(k) for e in best}) > 1}
        seen.update((k, fields[k]) for k in varying)
    return {k: v for (k, v), n in seen.items() if n >= 2 and n * 2 > rows}


def apply_condition(entries: list[Entry], condition: dict[str, str]) -> list[Entry]:
    if not condition:
        return entries
    return [e for e in entries if all(_scalar_fields(e).get(k) == v for k, v in condition.items())]


def entries_for(idx: Index, path: str, tpl: str, ctoks: set[str]) -> list[Entry]:
    """Entries in a file that sit at this path template for this row."""
    key = (path, tpl, frozenset(ctoks))
    if key not in idx.located:
        leaf = tpl.split(":", 1)[1] if tpl.startswith("column:") else None
        pool = idx.by_path.get(path, []) if leaf is None else idx.by_leaf.get((path, leaf), [])
        idx.located[key] = [e for e in pool if template(e, ctoks) == tpl]
    return idx.located[key]


def mapped_entry(idx: Index, m: dict[str, Any], ctoks: set[str]) -> Entry | None:
    """The single record a mapped column has for this row, or None when absent or not unique."""
    _, best = best_by_label(ctoks, entries_for(idx, m["path"], m["template"], ctoks))
    best = apply_condition(best, m.get("condition") or {})
    return best[0] if best and len({e.value for e in best}) == 1 else None


def infer_derived_columns(claims: list[Any], idx: Index, maps: dict[tuple[str, int], dict[str, Any]],
                          min_rows: int = 3) -> dict[tuple[str, int], dict[str, Any]]:
    """Columns like "relative to uniform": header names a row of the same table, and the cells equal
    k * (source column - that row) computed from the stored values. Requires a majority of at least min_rows."""
    by_table: dict[str, list[Any]] = {}
    for c in claims:
        by_table.setdefault(c.context["table"], []).append(c)
    out = {}
    for table, cs in by_table.items():
        rows = {c.context["row"]: c for c in cs}
        for col in sorted({c.context["col"] for c in cs}):
            if (table, col) in maps:
                continue
            cells = [c for c in cs if c.context["col"] == col]
            header = cells[0].context["column"].lower()
            found = None
            for base, base_claim in rows.items():
                if len(base) < 3 or base.lower() not in header:
                    continue
                for (t, src), m in maps.items():
                    if t != table or src == col:
                        continue
                    b = mapped_entry(idx, m, claim_tokens(base_claim))
                    if b is None:
                        continue
                    for k in (100, 1):
                        hit = sum(1 for c in cells if (e := mapped_entry(idx, m, claim_tokens(c))) is not None
                                  and _rounds_to(k * (e.value - b.value), c.value, c.places))
                        if hit >= min_rows and hit * 2 > len(cells) and (found is None or hit > found["support"]):
                            found = {"base": base, "source_col": src, "source": m,
                                     "source_header": next(x.context["column"] for x in cs if x.context["col"] == src),
                                     "k": k, "support": hit, "rows": len(cells), "base_tokens": claim_tokens(base_claim)}
            if found:
                out[(table, col)] = found
    return out
