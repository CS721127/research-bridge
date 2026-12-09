"""Find reported numbers in structured result files, and infer which result key a report column maps to.

Value-only matches are weak (a 2-decimal number appears by chance in large projects), so a candidate must
also match the claim's row label. A report column is mapped to a result key only when several rows agree,
and each cell is then checked against that key: equal is verified, different is a real conflict.
"""

from __future__ import annotations

import functools
import math
import re
import statistics
from collections import Counter
from dataclasses import dataclass, field
from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import PurePosixPath
from typing import Any, Iterator

from .ingest import Parsed

HEX_NAME = re.compile(r"^[0-9a-f]{12,}$")  # per-sample records named by hash, not aggregate results
MAX_INDEX_BYTES = 5 * 1024 * 1024
MAX_LABEL_CHARS = 32  # a short string beside a number names the record; a long one is a free-text note
MAX_TEXT_LINE = 600  # longer lines are dumps, not statements of a result
# "ensemble@hierarchy:32 [(47, 1, 10), ...": the number is part of the name of what the line reports.
NAME_NUMBER = re.compile(r"^\s*[\w@.+\-]*[:=]\d+(?=\s+[\[({])")
NUMBER = re.compile(r"(?<![\w.\-/])[-−]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?(?![\w/]|\.\d)")
KEY_VALUE = re.compile(r"([A-Za-z_][\w.\-]*)\s*[:=]\s*$")
ALIGNED_COLUMN = re.compile(r"[A-Za-z_%][\w%./\-]*")
ALIGNED_HEADING = re.compile(r'^\s*([A-Za-z_][\w ]*):\s*"?([\w.\-]+)"?\s*$')
ALIGNED_MISSING = {"none", "nan", "null", "-", "--", "n/a"}
DOCUMENT_SUFFIXES = {".pdf", ".txt"}
BUILD_DIRS = {"output", "build", "_build", "dist", "target"}
MEAN_HEADER = re.compile(r"mean|average|avg|平均|均值", re.I)
STATS = {"mean", "value", "median", "estimate", "point", "avg", "average"}
CONTAINERS = {"backbones", "backbone", "methods", "method", "results", "result", "metrics", "summary", "main",
              "data", "values", "stats", "by", "per", "all", "table", "rows", "items", "runs"}
LABEL_KEYS = {"method", "name", "model", "backbone", "id", "label", "variant", "config", "signal", "group", "mode"}
BUCKET = 10_000


# Model names that reports and code commonly shorten: the short form stands for the words of the long one, so
# "Random Forest" and "RF", "XGBoost" and "XGB" name the same row. Small on purpose: only names that mean one thing
# in a results table ("lr" is a learning rate as often as a logistic regression, so it is not here).
ABBREVIATIONS = {"xgb": ("xgboost",), "lgbm": ("lightgbm",), "lgb": ("lightgbm",), "rf": ("random", "forest"),
                 "logreg": ("logistic", "regression")}


def tokens(text: str) -> list[str]:
    # No camelCase splitting: names like StyTr2 and AdaIN must stay one word to match "stytr2" and "adain".
    out = []
    for t in re.split(r"[^0-9a-zA-Z一-鿿]+", str(text).lower()):
        if t:
            out.extend(ABBREVIATIONS.get(t, (t,)))
    return out


@dataclass
class Entry:
    path: str
    pointer: str
    value: float
    leaf: str
    labels: frozenset[str]  # tokens naming the row: non-leaf path segments and label fields, minus containers
    keys: tuple[str, ...] = ()  # JSON path segments; empty for CSV cells
    parent: dict | None = None  # the record holding this value; its other fields can name a condition
    text: str = ""  # for text sources: "kv" (key=value) or "nth" (position in the line)
    page: int | None = None
    line: int | None = None
    cell: int | None = None
    words: frozenset[str] = frozenset()  # text sources: the line's own words, without the file name
    seq: int = 0  # text sources: line number within the page, cell or file


@dataclass
class Index:
    buckets: dict[int, list[Entry]] = field(default_factory=dict)
    by_leaf: dict[tuple[str, str], list[Entry]] = field(default_factory=dict)
    by_path: dict[str, list[Entry]] = field(default_factory=dict)
    located: dict[tuple[str, str, frozenset[str]], list[Entry]] = field(default_factory=dict)  # entries_for cache
    voted: dict[tuple, frozenset] = field(default_factory=dict)  # _cell_votes cache; cleared when a value changes
    by_label: dict[str, list[Entry]] = field(default_factory=dict)
    by_segment: dict[str, set[str]] = field(default_factory=dict)  # JSON key -> files using it; see infer_pivots
    rivals: dict[frozenset[str], set[str]] = field(default_factory=dict)  # see _note_rivals
    files: int = 0
    entries: int = 0

    def add(self, e: Entry) -> None:
        self.buckets.setdefault(int(round(e.value * BUCKET)), []).append(e)
        self.by_leaf.setdefault((e.path, e.leaf), []).append(e)
        self.by_path.setdefault(e.path, []).append(e)
        for t in e.labels:
            self.by_label.setdefault(t, []).append(e)
        for k in e.keys:
            if not k.isdigit():
                self.by_segment.setdefault(k.lower(), set()).add(e.path)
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
    """Would a report print this value as target? Formatters differ on ties, so half-up, half-even and the
    binary-exact result of printf all count. A small integer cell must match exactly: 3.37 is not "3" in a rating.
    From 100 up a whole number carries enough digits to be a rounded measurement: an effective rank of 165.46 is
    printed as 165, and a count is stored exactly anyway."""
    if places <= 0 and (abs(target) < 100 or places < 0):
        return Decimal(repr(value)) == target
    try:
        q = Decimal(1).scaleb(-places)
        t = target.quantize(q)
        d = Decimal(repr(value))
        return d.quantize(q, rounding=ROUND_HALF_UP) == t or d.quantize(q, rounding=ROUND_HALF_EVEN) == t \
            or Decimal(f"{value:.{places}f}") == t
    except InvalidOperation:
        return False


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
        extra = [v for k, v in x.items() if isinstance(v, str) and not _is_numeric_text(v) and (str(k).lower() in LABEL_KEYS or len(v) <= MAX_LABEL_CHARS)]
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


def _path_labels(rel: str) -> list[str]:
    """A file or folder name can name the row: logs/alpha.log, raw/beta/metrics.json."""
    p = PurePosixPath(rel)
    return [p.stem] + ([p.parent.name] if p.parent.name else [])


def _aligned_row(line: str, columns: list[str], indexed: bool) -> tuple[list[str], dict[str, float]] | None:
    """(row name words, values by column), or None when the line does not fit under these columns.

    With index names on their own line, pandas may leave trailing columns out of a row. Without them, the row must fill
    the columns, whose first may be the row's name: model acc f1 / alpha 0.9 0.8."""
    words = re.findall(r"\[[^\]]*\]|\S+", line)
    # pandas' default index: "0  cicids2017  LGBM  0.1972  0.0715" under "dataset model mean std". The first word is
    # the row's position, not its name, and the line has one word more than there are columns.
    if not indexed and len(words) == len(columns) + 1 and words[0].isdigit() and line[:1].isdigit() \
            and not NUMBER.fullmatch(words[1]):
        words = words[1:]
    start = next((k for k, w in enumerate(words) if NUMBER.fullmatch(w)), 0)
    if not start:
        return None
    lead, tail = words[:start], words[start:]
    if indexed and len(tail) <= len(columns):
        names = columns[:len(tail)]
    elif not indexed and len(tail) == len(columns):
        names = columns
    elif not indexed and len(tail) == len(columns) - len(lead):
        names = columns[len(lead):]
    else:
        return None
    values: dict[str, float] = {}
    for name, word in zip(names, tail):
        if NUMBER.fullmatch(word):
            values[name] = float(word.replace("−", "-"))
        elif not word.startswith("[") and word.lower() not in ALIGNED_MISSING:
            return None
    return (lead, values) if len(values) >= 2 else None


def _aligned_tables(lines: list[str]) -> dict[int, tuple[tuple[str, ...], list[str], dict[str, float]]]:
    """Printed tables: a line of column names, rows below it, and headings above that say what they measure.

        Metric: "auroc"
        split_name  scores_test
                    mean   t_pm    std
        lgbm  base  0.877  0.005  0.004

    Returns line index -> (heading path, row name words, values by column). Position in a line cannot tell which
    split or metric a number is; these names can, so such a row is read as a record rather than as free text."""
    out: dict[int, tuple[tuple[str, ...], list[str], dict[str, float]]] = {}
    section, i = "", 0
    while i < len(lines):
        heading = ALIGNED_HEADING.match(lines[i])
        if heading:
            section = heading[2]
        columns = lines[i].split()
        if len(columns) < 2 or not all(ALIGNED_COLUMN.fullmatch(w) for w in columns):
            i += 1
            continue
        j = i + 1
        # pandas prints the index names on a line of their own between the columns and the rows.
        indexed = j < len(lines) and bool(lines[j].split()) and all(ALIGNED_COLUMN.fullmatch(w) for w in lines[j].split())
        if indexed:
            j += 1
        rows, level = [], ""
        while j < len(lines):
            parsed = _aligned_row(lines[j], columns, indexed)
            if parsed is None:
                break
            lead, values = parsed
            if not lines[j][:1].isspace() and len(lead) >= 2:  # pandas prints a repeated outer index only once
                level, lead = lead[0], lead[1:]
            rows.append((j, (level, lead, values)))
            j += 1
        if len(rows) < 2:
            i += 1
            continue
        above = lines[i - 1].split() if i else []
        sub = above[-1] if 1 <= len(above) <= 2 and ALIGNED_COLUMN.fullmatch(above[-1]) else ""
        for n, (lvl, lead, values) in rows:
            out[n] = (tuple(x for x in (section, sub, lvl) if x), lead, values)
        i = j
    return out


def _index_text(idx: Index, rel: str, text: str, **where: Any) -> None:
    """Numbers in free text: key=value lines by key, anything else by its position in the line."""
    scope = f"p{where['page']}" if where.get("page") else f"c{where['cell']}" if where.get("cell") is not None else ""
    lines = text.splitlines()
    # A paper's table has no such layout worth trusting: PDF text is a document, not a saved record.
    aligned = _aligned_tables(lines) if not where.get("page") else {}
    for i, line in enumerate(lines, 1):
        if i - 1 in aligned:
            path, lead, values = aligned[i - 1]
            labels = _label_tokens(lead + list(path) + _path_labels(rel))
            for column, value in values.items():
                at = dict(where)
                if "cell" in where:
                    pointer = f"cell {where['cell']} 输出第{i}行/{column}"
                else:
                    pointer = f"line {i}/{column}"
                    at["line"] = i
                idx.add(Entry(rel, pointer, value, column, labels, path + (str(i), column), values, seq=i, **at))
            continue
        if len(line) > MAX_TEXT_LINE or not any(ch.isdigit() for ch in line):
            continue
        named = NAME_NUMBER.match(line)
        name_end = named.end() if named else 0
        found = [m for m in NUMBER.finditer(line) if m.start() >= name_end]
        if not found:
            continue
        file_names = _path_labels(rel)
        body = line[name_end:]
        name = line[:name_end]
        whole = _label_tokens([name, NUMBER.sub(" ", body)] + file_names)
        own = _label_tokens([name, NUMBER.sub(" ", body)])
        # In a table row the name comes first. Words after a number describe something else.
        lead = _label_tokens([line[:found[0].start()]] + file_names)
        for k, m in enumerate(found, 1):
            value = float(m[0].replace("−", "-"))
            if not math.isfinite(value):
                continue
            key = KEY_VALUE.search(line[:m.start()])
            # The count of numbers is part of the position: a line of another shape is another kind of record.
            leaf, kind = (key[1], "kv") if key else (f"{scope}#{k}/{len(found)}", "nth")
            labels = whole if key else lead
            at = dict(where)
            if "page" in where:
                pointer = f"p.{where['page']} 第{i}行"
            elif "cell" in where:
                pointer = f"cell {where['cell']} 输出第{i}行"
            else:
                pointer = f"line {i}"
                at["line"] = i
            idx.add(Entry(rel, pointer, value, leaf, labels, (), None, kind, words=own, seq=i, **at))


def build_index(files: dict[str, Parsed]) -> Index:
    idx = Index()
    for rel, p in sorted(files.items()):
        a = p.artifact
        # A PDF's size is mostly figures; its text is small and already extracted.
        if (a.size > MAX_INDEX_BYTES and a.kind != "pdf") or HEX_NAME.match(PurePosixPath(rel).stem) or a.parse_status != "parsed":
            continue
        if a.kind == "text":
            idx.files += 1
            _index_text(idx, rel, "\n".join(p.lines))
            continue
        if a.kind == "notebook":
            idx.files += 1
            for c in p.data or []:
                _index_text(idx, rel, c.get("outputs") or "", cell=c["index"])
            continue
        if a.kind == "pdf":
            idx.files += 1
            for n, page in enumerate(p.data or [], 1):
                _index_text(idx, rel, page, page=n)
            continue
        if a.kind not in ("json", "csv"):
            continue
        idx.files += 1
        if a.kind == "json":
            for keys, labels, value, parent in _walk(p.data, [], []):
                leaf = _leaf(keys)
                lab = _label_tokens([k for k in keys if k not in leaf.split("/")] + labels + _path_labels(rel))
                idx.add(Entry(rel, "/" + "/".join(keys), value, leaf, lab, tuple(keys), parent))
        elif isinstance(p.data, list):
            for i, row in enumerate(p.data, start=2):  # line 1 is the header
                if not isinstance(row, dict):
                    continue
                labels = [v for v in row.values() if isinstance(v, str) and not _is_numeric_text(v) and len(v) <= MAX_LABEL_CHARS] + _path_labels(rel)
                for col, v in row.items():
                    if isinstance(v, str) and _is_number(v):
                        idx.add(Entry(rel, f"line {i}/{col}", float(v), str(col), _label_tokens(labels), (), row))
    return idx


def _is_number(s: str) -> bool:
    try:
        return math.isfinite(float(s))
    except (TypeError, ValueError):
        return False


def _is_numeric_text(s: str) -> bool:
    """"13.30%" beside a name is a value, not part of the name: its digits must not decide which record a row means."""
    return _is_number(s.strip().rstrip("%").replace(",", ""))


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
            if (_abbreviates(t, u)) or (len(t) >= 5 and len(u) >= 5 and _common_prefix(t, u) >= 5):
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


def _abbreviates(t: str, u: str) -> bool:
    """"E" can stand for "endpoint". "2" cannot stand for "25": a digit is a value, not the start of a word."""
    return len(t) == 1 and not t.isdigit() and u.startswith(t)


def _token_matches(t: str, u: str) -> bool:
    return t == u or _abbreviates(t, u) or (len(t) >= 5 and len(u) >= 5 and _common_prefix(t, u) >= 5)


def _about_row(name: str, ctoks: set[str]) -> bool:
    """Does this key or file name name the row? Every word must: vgg_delta_uniform is not the Uniform row."""
    words = [u for u in tokens(name) if not u.isdigit()]
    return bool(words) and all(any(_token_matches(t, u) for t in ctoks) for u in words)


def template(entry: Entry, claim_tokens: set[str]) -> str:
    """The entry's location with row-specific parts wildcarded: /backbones/*/methods/*/coverage.

    Rows of one report column should share a template; validation and test MAE do not."""
    if entry.text == "kv":
        named = any(t == u for t in claim_tokens for u in tokens(entry.leaf))
        return "text:*" if named else f"text:{entry.leaf}"
    if entry.text:
        return f"text:{entry.leaf}"
    if not entry.keys:
        return f"column:{entry.leaf}"
    n_leaf = len(entry.leaf.split("/"))
    parts = []
    for i, k in enumerate(entry.keys):
        is_row = i < len(entry.keys) - n_leaf and (
            k.isdigit() or _about_row(k, claim_tokens))
        parts.append("*" if is_row else k)
    return "/" + "/".join(parts)


def scale_options(scale: str) -> list[str]:
    """A "%" or "ms" header does not say how the file stores the number; multi-row agreement decides."""
    return {"pct": ["pct", "1"], "ms": ["1", "e-3"], "us": ["1", "e-6"]}.get(scale, [scale])


def scaled_target(value: Decimal, places: int, scale: str) -> tuple[Decimal, int]:
    if scale == "pct":
        return value / 100, places + 2
    if scale.startswith("e-"):
        k = int(scale[2:])
        return value.scaleb(-k), places + k
    return value, places


_SHAPES: dict[frozenset[str], tuple[frozenset[str], frozenset[str]]] = {}


def _shape(labels: frozenset[str]) -> tuple[frozenset[str], frozenset[str]]:
    """A label set's first letters and five-letter prefixes, computed once per distinct set."""
    shape = _SHAPES.get(labels)
    if shape is None:
        shape = _SHAPES[labels] = (frozenset(u[0] for u in labels if u), frozenset(u[:5] for u in labels if len(u) >= 5))
    return shape


def names_word(t: str, labels: frozenset[str]) -> bool:
    """any(_token_matches(t, u) for u in labels), without comparing t with every label: equal, an initial standing
    for the word, or the same first five letters."""
    if t in labels:
        return True
    if len(t) == 1:
        return not t.isdigit() and t in _shape(labels)[0]
    return len(t) >= 5 and t[:5] in _shape(labels)[1]


def _matched(claim_tokens: set[str], e: Entry) -> int:
    labels = e.labels
    return sum(1 for t in claim_tokens if names_word(t, labels))


def label_hits(claim_tokens: set[str], entries: list[Entry]) -> list[Entry]:
    """Entries that name this row as fully as any entry here does. Counting matched row words, not a score: words
    shared by every row ("p1v1") cannot select a row, and descriptive path words must not rule one out."""
    counted = [(_matched(claim_tokens, e), e) for e in entries]
    top = max((n for n, _ in counted), default=0)
    return [e for n, e in counted if n == top] if top else []


def best_by_label(claim_tokens: set[str], entries: list[Entry]) -> tuple[float, list[Entry]]:
    scored = [(label_score(claim_tokens, e), e) for e in label_hits(claim_tokens, entries)]
    if not scored:
        return 0.0, []
    top = max(s for s, _ in scored)
    return top, [e for s, e in scored if s == top]


def family(path: str, ctoks: set[str]) -> str:
    """The file path with row names wildcarded: logs/alpha.log -> logs/*.log for row "alpha"."""
    parts = path.split("/")
    for i in range(max(0, len(parts) - 2), len(parts)):
        if not _about_row(PurePosixPath(parts[i]).stem, ctoks):
            continue
        for t in ctoks:
            if not t.isdigit():
                parts[i] = re.sub(rf"(?i)(?<![0-9a-z]){re.escape(t)}(?![0-9a-z])", "*", parts[i])
    return "/".join(parts)


@functools.lru_cache(maxsize=None)
def is_document(path: str) -> bool:
    return PurePosixPath(path).suffix.lower() in DOCUMENT_SUFFIXES


def _usable_for(e: Entry, report: str) -> bool:
    """Can this entry be evidence for this report? A document built from the report would only repeat it: a wrong
    number in a .tex compiles into the PDF and then "verifies". LaTeX is what produces PDFs, so a LaTeX report takes
    no documents at all. Another report may cite a document (an audit of a paper), but not its own output."""
    return not is_document(e.path) or _document_usable_for(e.path, report)


@functools.lru_cache(maxsize=None)
def _document_usable_for(path: str, report: str) -> bool:
    doc, source = PurePosixPath(path), PurePosixPath(report)
    if source.suffix.lower() == ".tex":
        return False
    return doc.stem != source.stem and not BUILD_DIRS & {part.lower() for part in doc.parent.parts}


def claim_tokens(c: Any) -> set[str]:
    # Parentheticals in a column group ("StyTr2 (primary)") describe the role, not the row.
    group = re.sub(r"\(.*?\)", " ", c.context.get("group", ""))
    return set(tokens(c.context["row"])) | set(tokens(group)) | set(tokens(c.context.get("scope", ""))) \
        | hyphen_joined(c.context["row"])


def hyphen_joined(text: str) -> set[str]:
    """SST-2, VGG-16, STS-B: a hyphenated name is often one key in the records (sst2, vgg16, stsb)."""
    return {"".join(m.split("-")).lower() for m in re.findall(r"(?<![0-9A-Za-z.])[0-9A-Za-z]+(?:-[0-9A-Za-z]+)+(?![0-9A-Za-z.])", text)}


def infer_column_maps(claims: list[Any], idx: Index) -> dict[tuple[str, int], dict[str, Any]]:
    """For each report column, the (file, path template) that label-matched value hits agree on across rows.

    A mapping needs at least half of the column's rows. Two files tied on support corroborate each other; two
    templates tied inside one file are ambiguous. Locations that agree on all rows but one are kept as alternates:
    if results are stored twice and the copies differ, that is a conflict, not a reason to pick the matching one."""
    by_col: dict[tuple[str, int], list[Any]] = {}
    for c in claims:
        by_col.setdefault((c.context["table"], c.context["col"]), []).append(c)
    _note_rivals(claims, idx)
    maps = {}
    for col_key, cs in by_col.items():
        votes: Counter = Counter()
        for c in cs:
            votes.update(_cell_votes(c, idx))
        # Free text only answers when no structured result does: position in a line is weak evidence.
        structured = Counter({k: v for k, v in votes.items() if not _is_text(k)})
        # A report inside a folder belongs to what is in that folder: a run's report is checked against that run,
        # and another run differing from it is not a contradiction. At the project root this says nothing.
        folder = str(PurePosixPath(cs[0].locator.path).parent)
        own = Counter({k: v for k, v in structured.items() if folder != "." and k[0].startswith(folder + "/")})
        m = _choose_location(own, cs, idx)
        if m:
            m["own_folder"] = True
        m = m or _choose_location(structured, cs, idx) or _choose_location(votes, cs, idx)
        if m:
            maps[col_key] = m
        else:
            maps.update(_block_maps(col_key, cs, idx))
    return maps


def _block_maps(col_key: tuple[str, int], cs: list[Any], idx: Index) -> dict[tuple, dict[str, Any]]:
    """A column of | task | representation | that holds accuracy for SST-2 rows and Spearman for STS-B rows has no
    one field. Each block is then inferred on its own, as if it were its own table, but only when at least two
    blocks map: one block mapping alone does not show that the column changes meaning between blocks."""
    blocks: dict[str, list[Any]] = {}
    for c in cs:
        blocks.setdefault(c.context.get("block", ""), []).append(c)
    if "" in blocks or len(blocks) < 2:
        return {}
    out = {}
    for b, sub in blocks.items():
        votes: Counter = Counter()
        for c in sub:
            votes.update(_cell_votes(c, idx))
        structured = Counter({k: v for k, v in votes.items() if not _is_text(k)})
        m = _choose_location(structured, sub, idx)
        if m:
            m["block"] = b
            out[col_key + (b,)] = m
    return out if len(out) >= 2 else {}


def better_named_elsewhere(idx: Index, m: dict[str, Any], c: Any, best: list[Entry]) -> tuple[str, list[Entry], int, int, bool] | None:
    """The same field in another file whose records name this row more fully than the mapped file's best record.

    | SST-2 | bidirectional JEPA | maps with its column to jepa_probe_results.json, whose jepa record does not say
    "bidirectional"; jepa_probe_bidir_results.json holds the same field under a name that does. Only a strictly
    better name counts, and only one file may have it: copies named as well as the mapped record change nothing.
    Lookups inside each file still use every word of the row, as everywhere else.

    Only a file beside the mapped one: a run in another folder that shares a word with the row is another run
    (qwen3_8b ablation vs qwen36_27b comparison). The last element says whether its record agrees with the report.
    The file is chosen from one row's name, not from many rows, so it can confirm a number but not contradict it; and
    when it disagrees, the mapped file's record is still not this row's (it names the row less fully), so neither
    decides."""
    tpl = m["template"]
    if not tpl.startswith("/") or "*" in m["path"]:
        return None
    # Whole words only: the "b" of STS-B is not an initial for "bidir".
    ctoks = {t for t in claim_tokens(c) if len(t) > 1}
    here = max((_matched(ctoks, e) for e in best), default=0)
    if here >= len(ctoks):
        return None
    fixed = [k.lower() for k in tpl.strip("/").split("/") if k != "*"]
    paths = set.intersection(*(idx.by_segment.get(k, set()) for k in fixed)) if fixed else set()
    mapped = PurePosixPath(m["path"])
    target, places = scaled_target(c.value, c.places, m["scale"])
    found: dict[str, tuple[int, list[Entry]]] = {}
    for p in sorted(paths):
        here_path = PurePosixPath(p)
        if p == m["path"] or here_path.parent != mapped.parent or here_path.suffix != mapped.suffix or is_document(p):
            continue
        hits = label_hits(ctoks, names_row(c, entries_for(idx, p, tpl, claim_tokens(c))))
        hits = apply_condition(hits, m.get("condition") or {})
        if hits and _matched(ctoks, hits[0]) > here:
            found[p] = (_matched(ctoks, hits[0]), hits)
    if not found:
        return None
    top = max(k for k, _ in found.values())
    winners = [p for p, (k, _) in found.items() if k == top]
    if len(winners) != 1:
        return None
    _, es = best_by_label(claim_tokens(c), found[winners[0]][1])
    agrees = len({e.value for e in es}) == 1 and _rounds_to(es[0].value, target, places)
    return winners[0], es, top, here, agrees


def row_entries(idx: Index, m: dict[str, Any], c: Any) -> tuple[list[Entry], tuple[str, int, int, bool, list[Entry]] | None]:
    """The records a mapped column checks this row against, and (file, words, words, agrees, its records) when a
    sibling file names the row better. When that file disagrees there are no records to check against."""
    ctoks = claim_tokens(c)
    _, best = best_by_label(ctoks, names_row(c, entries_for(idx, m["path"], m["template"], ctoks)))
    best = apply_condition(best, m.get("condition") or {})
    elsewhere = better_named_elsewhere(idx, m, c, best)
    if elsewhere:
        path, es, k, here, agrees = elsewhere
        return (es if agrees else []), (path, k, here, agrees, es)
    return best, None


# Units, as a cell writes them and as a key ends: model_load_s, peak_vram_mb, throughput_qps.
TIME_UNITS = {"s": 1, "sec": 1, "secs": 1, "seconds": 1, "ms": 1e-3, "us": 1e-6, "µs": 1e-6,
              "min": 60, "mins": 60, "minutes": 60, "h": 3600, "hr": 3600, "hours": 3600}
MEMORY_UNITS = {"kb": "k", "kib": "k", "mb": "m", "mib": "m", "gb": "g", "gib": "g", "tb": "t"}
RATE_UNITS = {"qps", "q/s", "questions/s", "it/s", "samples/s", "tokens/s", "tok/s", "req/s", "img/s", "images/s", "per_s"}


def _unit_kind(u: str) -> str:
    return "time" if u in TIME_UNITS else "memory" if u in MEMORY_UNITS else "rate" if u in RATE_UNITS else ""


def key_unit(e: Entry) -> str:
    """The unit a record's key ends with: model_load_s -> s, peak_vram_mb -> mb. Empty when it names none."""
    named = [k for k in e.keys if not k.isdigit()]
    words = tokens(named[-1]) if named else []
    if len(words) >= 2 and words[-2] == "per" and words[-1] in TIME_UNITS:  # throughput_questions_per_s is a rate
        return "per_s"
    return words[-1] if words and _unit_kind(words[-1]) else ""


def unit_scales(c: Any, e: Entry) -> list[str]:
    """Scales under which this cell can be compared with this record, given both units. Empty when they cannot be:
    a time is not a size, and "12.98 s" is not a field stored in milliseconds (that would need rounding to tens)."""
    unit, stored = c.context.get("unit", ""), key_unit(e)
    if not unit:
        return [] if stored else scale_options(c.context.get("scale", "1"))
    kind = _unit_kind(unit)
    if not stored:
        return scale_options(c.context.get("scale", "1"))
    if kind != _unit_kind(stored):
        return []
    if kind == "time":
        ratio = TIME_UNITS[unit] / TIME_UNITS[stored]
        return {1: ["1"], 1e-3: ["e-3"], 1e-6: ["e-6"]}.get(ratio, [])
    if kind == "memory":
        return ["1"] if MEMORY_UNITS[unit] == MEMORY_UNITS[stored] else []
    return ["1"]


def _row_words(c: Any) -> set[str]:
    name = c.context.get("part_row") or c.context["row"]
    return set(tokens(name)) | hyphen_joined(name)


GENERIC_HEADERS = {"value", "values", "result", "results", "number", "metric", "measurement", "值", "数值", "结果"}


def _column_words(c: Any) -> set[str]:
    """What the column header says the number is, unless it only says "Value"."""
    words = set(tokens(c.context.get("part_name") or c.context["column"]))
    return set() if words <= GENERIC_HEADERS else words


def _key_fit(words: set[str], e: Entry) -> tuple[int, int]:
    """(row words the record's keys name, key words the row does not name), units and positions aside."""
    keys = [t for k in e.keys for t in tokens(k)]
    if key_unit(e) == "per_s":
        keys = keys[:-2]
    matched = sum(1 for t in words if any(_token_matches(t, u) for u in keys))
    extra = sum(1 for u in set(keys) if not u.isdigit() and not _unit_kind(u)
                and not any(_token_matches(t, u) for t in words))
    return matched, extra


def _names_record(words: set[str], fit: tuple[int, int]) -> bool:
    """All of the row's words, or all but one when at least two match: "Peak inference VRAM" is peak_vram_mb."""
    return bool(words) and (fit[0] == len(words) or (fit[0] >= 2 and fit[0] >= len(words) - 1))


def infer_keyed_rows(claims: list[Any], idx: Index, maps: dict[tuple, dict[str, Any]],
                     pivots: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """| Metric | Value | tables: each row is its own field, named by the row (Model load -> model_load_s).

    No one field serves the column, so the column cannot be inferred. Instead the rows must agree on the file:
    at least three rows, and at least half, hold their number under a key that names them in the same file. Each
    row is then checked against the key there that names it best, with units reconciled (ms against a _s key)."""
    groups: dict[tuple[str, Any], list[Any]] = {}
    for c in claims:
        if c.id in pivots or column_map(maps, c.context) is not None:
            continue
        groups.setdefault((c.context["table"], c.context.get("cell", c.context["col"])), []).append(c)
    out: dict[str, dict[str, Any]] = {}
    for cs in groups.values():
        # A row called 42 is a numbered row (a seed), not the name of a field.
        cs = [c for c in cs if any(not t.isdigit() for t in _row_words(c))]
        rows = {c.context.get("part_row") or c.context["row"] for c in cs}
        if len(rows) < 3:
            continue
        votes: Counter = Counter()
        leaves: dict[str, set[str]] = {}
        for c in cs:
            # Zero and small counts are stored everywhere: they can be checked, but they cannot choose the file.
            if not c.value or (_low_information(c) and not c.context.get("unit")):
                continue
            hits = _keyed_hits(c, idx)
            votes.update({e.path for e in hits})
            for e in hits:
                leaves.setdefault(e.path, set()).add(e.leaf)
        top = votes.most_common(2)
        if not top or top[0][1] < 3 or top[0][1] * 2 < len(rows) or (len(top) == 2 and top[1][1] == top[0][1]):
            continue
        path, n = top[0]
        # Rows that all hold one field (/reports/*/wrong) are an ordinary column; that is column inference's to decide.
        if len(leaves[path]) < 3:
            continue
        for c in cs:
            words, header = _row_words(c), _column_words(c)
            fits = []
            for e in idx.by_path[path]:
                if not e.keys or e.text:
                    continue
                f = _key_fit(words, e)
                if _names_record(words, f):
                    # Most row words named, then most header words, then fewest other key words.
                    fits.append(((f[0], _key_fit(header, e)[0] if header else 0, -_key_fit(words | header, e)[1]), e))
            if not fits:
                out[c.id] = {"path": path, "support": n, "rows": len(rows), "entries": []}
                continue
            best = max(f for f, _ in fits)
            es = [e for f, e in fits if f == best]
            out[c.id] = {"path": path, "support": n, "rows": len(rows), "entries": es,
                         "full": best[0] == len(words) and best[1] == len(header)}
    return out


def _keyed_hits(c: Any, idx: Index) -> list[Entry]:
    """Records holding this cell's number under a key that names its row, with compatible units."""
    words = _row_words(c)
    seen, out = set(), []
    for sc in ("1", "pct", "e-3", "e-6"):
        target, places = scaled_target(c.value, c.places, sc)
        for e in idx.matching(target, places):
            if id(e) in seen or not e.keys or e.text or sc not in unit_scales(c, e) or not _usable_for(e, c.locator.path):
                continue
            if _names_record(words, _key_fit(words, e)):
                seen.add(id(e))
                out.append(e)
    return out


def column_map(maps: dict[tuple, dict[str, Any]], ctx: dict[str, Any]) -> dict[str, Any] | None:
    """The column's mapping, or its block's when the column means a different field in each block."""
    m = maps.get((ctx["table"], ctx["col"]))
    if m is None and ctx.get("block"):
        m = maps.get((ctx["table"], ctx["col"], ctx["block"]))
    return m


def _is_text(vote: tuple[str, str, str]) -> bool:
    return vote[1].startswith("text:")


def _choose_location(votes: Counter, cs: list[Any], idx: Index) -> dict[str, Any] | None:
    if not votes:
        return None
    n = max(votes.values())
    if n < 2 or n * 2 < len(cs):  # a row agreeing with itself, or a minority, says nothing about the column
        return None
    tied: dict[str, list[tuple[str, str]]] = {}
    for (path, tpl, sc), v in votes.items():
        if v == n:
            tied.setdefault(path, []).append((tpl, sc))
    tied = {p: _prefer_single_valued(ts, p, cs, idx) for p, ts in tied.items()}
    usable = sorted((p for p, ts in tied.items() if len(ts) == 1 and _independent(p, *ts[0], cs, idx)), key=_source_rank)
    if not usable:
        return None
    tpl, sc = tied[usable[0]][0]
    informative = any(not _low_information(c) and (usable[0], tpl, sc) in _cell_votes(c, idx) for c in cs)
    # Small counts agree with something somewhere: without a real number among them, a bare majority proves nothing.
    if not informative and n < len(cs) - 1 and n * 3 < len(cs) * 2:
        return None
    if tpl.startswith("text:") and not _reads_like_a_table(usable[0], tpl, sc, n, cs, idx):
        return None
    m = {"path": usable[0], "template": tpl, "scale": sc, "support": n, "rows": len(cs), "also": usable[1:]}
    # Agreement on a couple of small counts cannot tell a wrong cell from a wrong column.
    m["can_contradict"] = n >= 3 or informative
    m["condition"] = _infer_condition(cs, idx, m)
    precise: Counter = Counter()  # small integers coincide everywhere, so they cannot show a second record; 1314 can
    for c in cs:
        if c.places > 0 or abs(c.value) >= 100:
            precise.update(_cell_votes(c, idx))
    m["alternates"] = _alternates(votes, precise, m, n)
    return m


def _independent(path: str, tpl: str, sc: str, cs: list[Any], idx: Index) -> bool:
    """Agreement across rows must come from different records. Two rows holding the same number that both match one
    record (shared word "ensemble", value 7) are one coincidence, not two votes for what the column means."""
    records = set()
    for c in cs:
        if not c.value:
            continue
        target, places = scaled_target(c.value, c.places, sc)
        records |= {(e.path, e.pointer) for e in entries_for(idx, path, tpl, claim_tokens(c)) if _rounds_to(e.value, target, places)}
    return len(records) >= 2


def _note_rivals(claims: list[Any], idx: Index) -> None:
    """For each row, the words that name only some other row of its table. A line of free text holding one of them
    is about that other row (or a paragraph about many), not a record of this one."""
    by_table: dict[str, dict[str, set[str]]] = {}
    for c in claims:
        by_table.setdefault(c.context["table"], {})[c.context["row"]] = claim_tokens(c)
    rivals: dict[frozenset[str], set[str]] = {}
    for rows in by_table.values():
        count = Counter(t for toks in rows.values() for t in toks)
        for row, toks in rows.items():
            others = {t for r, ts in rows.items() if r != row for t in ts if count[t] == 1 and len(t) > 1 and not t.isdigit()}
            rivals.setdefault(frozenset(toks), set()).update(others)
    if rivals != idx.rivals:
        idx.rivals = rivals
        idx.voted.clear()
        idx.located.clear()


def _names_this_row(e: Entry, ctoks: set[str], idx: Index) -> bool:
    return not e.text or not (e.words & idx.rivals.get(frozenset(ctoks), set()))


def _reads_like_a_table(path: str, tpl: str, sc: str, n: int, cs: list[Any], idx: Index) -> bool:
    """Free text has to agree more strongly than a stored result: every row, or a clear majority on adjacent lines.
    A real table's rows sit next to each other; numbers scattered through a paper do not."""
    if n == len(cs):
        return True
    if n * 2 <= len(cs):
        return False
    lines = []
    for c in cs:
        target, places = scaled_target(c.value, c.places, sc)
        ctoks = claim_tokens(c)
        _, best = best_by_label(ctoks, entries_for(idx, path, tpl, ctoks))
        lines += [e.seq for e in best if _rounds_to(e.value, target, places)]
    return bool(lines) and max(lines) - min(lines) <= 2 * len(cs)


def _source_rank(path: str) -> tuple[int, str]:
    """Which of several agreeing sources to cite first: structured results, then tables, then free text."""
    suffix = PurePosixPath(path).suffix.lower()
    return ({".json": 0, ".csv": 1, ".tsv": 1}.get(suffix, 2), path)


def _alternates(votes: Counter, precise: Counter, m: dict[str, Any], n: int) -> list[dict[str, Any]]:
    """Other records of the same column. The same template in another file is a copy, and so is a per-row file
    (raw/*/metrics.json). Any other field must agree on at least three informative rows, so that merely similar
    columns (conditional vs unconditional gain) and chance matches on small integers stay out."""
    out = []
    for (path, tpl, sc), v in votes.items():
        # Free text never counts as a second record: its position in a sentence cannot contradict a stored result.
        if (path, tpl) == (m["path"], m["template"]) or tpl.startswith("text:"):
            continue
        if tpl == m["template"]:
            ok = v >= max(1, n - 1)
        elif "*" in path:
            ok = precise[(path, tpl, sc)] >= max(2, n - 1)
        else:
            ok = precise[(path, tpl, sc)] >= max(3, n - 1)
        if ok:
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
    report = c.locator.path
    key = (c.value, c.places, scale, frozenset(ctoks), report)
    if key not in idx.voted:
        seen = set()
        for sc in scale_options(scale):
            target, places = scaled_target(c.value, c.places, sc)
            hits = [e for e in idx.matching(target, places)
                    if _names_this_row(e, ctoks, idx) and _usable_for(e, report) and not _describes_another(c, e)]
            if _low_information(c):  # a small count matches almost anything, so an abbreviation cannot name its row
                hits = [e for e in hits if ctoks & e.labels]
            hits = names_row(c, hits)
            seen |= {(family(e.path, ctoks), template(e, ctoks), sc) for e in label_hits(ctoks, hits)}
        idx.voted[key] = frozenset(seen)
    return idx.voted[key]


def names_row(c: Any, entries: list[Entry]) -> list[Entry]:
    """A word from the first column's header applies to every row, so it can only choose among records that name this one.

    A row told apart by a number is that number: "temperature 0.2" is not a record of 0.25, whatever else they share."""
    own = set(tokens(c.context["row"]))
    # A leading integer before words is a row number, "1 animal", not part of what the row measures.
    numbers = {t for t in tokens(re.sub(r"^\d+\s+(?=\D)", "", c.context["row"])) if t.isdigit()}
    if numbers:
        # A number hyphenated onto a word is part of a name: SST-2 is the record key sst2.
        joined: dict[str, set[str]] = {}
        for word, n in re.findall(r"(?<![0-9A-Za-z])([A-Za-z]+)-(\d+)(?![0-9A-Za-z.])", c.context["row"]):
            joined.setdefault(n, set()).add((word + n).lower())
        entries = [e for e in entries if all(n in e.labels or joined.get(n, set()) & e.labels for n in numbers)]
    if not c.context.get("scope"):
        return entries
    return [e for e in entries if _matched(own, e)]


def _describes_another(c: Any, e: Entry) -> bool:
    """In a record with a mean, t_int_l and std describe that mean. They answer only a column that asks for them by name."""
    if not e.keys or e.keys[-1].lower() in STATS or not any(str(k).lower() in STATS for k in (e.parent or {})):
        return False
    return e.keys[-1].lower() not in tokens(c.context["column"])


def _low_information(c: Any) -> bool:
    return c.places <= 0 and abs(c.value) < 100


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
        paths = [p for p in idx.by_path if family(p, ctoks) == path] if "*" in path else [path]
        pool = [e for p in paths for e in (idx.by_path.get(p, []) if leaf is None else idx.by_leaf.get((p, leaf), []))]
        idx.located[key] = [e for e in pool if template(e, ctoks) == tpl and _names_this_row(e, ctoks, idx)]
    return idx.located[key]


def _aggregate_groups(idx: Index, c: Any, seen: dict | None = None) -> dict[tuple[str, str], list[Entry]]:
    """This row's records grouped by location with numbers wildcarded: seed_1.json and seed_2.json are one group.
    They depend only on the row's words and the report, so `seen` keeps them for the row's other cells."""
    ctoks = claim_tokens(c)
    if seen is not None:
        key = (frozenset(ctoks), c.locator.path)
        if key not in seen:
            seen[key] = _aggregate_groups(idx, c)
        return seen[key]
    pool = {id(e): e for t in ctoks for e in idx.by_label.get(t, [])}
    groups: dict[tuple[str, str], list[Entry]] = {}
    for e in label_hits(ctoks, [e for e in pool.values() if _usable_for(e, c.locator.path)]):
        groups.setdefault((re.sub(r"\d+", "#", e.path), template(e, ctoks)), []).append(e)
    groups = {k: _one_row_name(v, ctoks) for k, v in groups.items()}
    return {k: v for k, v in groups.items() if len(v) >= 2}


def _one_row_name(es: list[Entry], ctoks: set[str]) -> list[Entry]:
    """A group must hold one row's records. "Plain MLP" names MLP, MLP-TwoStage and MVT-MLP equally (one word each),
    and one log prints all three in every seed's block: averaging them mixes three rows. When one file holds records
    under different names, keep the name that adds no word the row lacks; with none, or several, there is no group.
    Digits are wildcarded as in the group key, so seed42 and seed123 are one name."""
    def norm(u: str) -> str:
        return re.sub(r"\d+", "#", u)

    common = set.intersection(*({norm(u) for u in e.labels} for e in es)) if es else set()
    own = {id(e): frozenset(u for u in e.labels if norm(u) not in common) for e in es}
    name = {id(e): frozenset(norm(u) for u in own[id(e)]) for e in es}
    by_file: dict[str, set[frozenset[str]]] = {}
    for e in es:
        by_file.setdefault(e.path, set()).add(name[id(e)])
    if all(len(names) == 1 for names in by_file.values()):
        return es
    kept = [e for e in es if all(any(_token_matches(t, u) for t in ctoks) for u in own[id(e)])]
    return kept if len({name[id(e)] for e in kept}) == 1 else []


def infer_aggregate_columns(claims: list[Any], idx: Index, maps: dict[tuple[str, int], dict[str, Any]]) -> dict[tuple[str, int], dict[str, Any]]:
    """Columns that report a mean nothing stores: only where the report says so (± or "mean" in the header), and
    only when at least half of the rows agree on the same group of records."""
    by_col: dict[tuple[str, int], list[Any]] = {}
    for c in claims:
        by_col.setdefault((c.context["table"], c.context["col"]), []).append(c)
    out = {}
    seen: dict[tuple[frozenset[str], str], dict[tuple[str, str], list[Entry]]] = {}  # cells of one row share their groups
    for key, cs in by_col.items():
        if not any(c.context.get("std") or MEAN_HEADER.search(c.context["column"]) for c in cs):
            continue
        # A location that stores the mean answers this directly. Any other match is one run that happens to equal it.
        if key in maps and MEAN_HEADER.search(maps[key]["template"]):
            continue
        votes: Counter = Counter()
        for c in cs:
            groups = _aggregate_groups(idx, c, seen)
            for sc in scale_options(c.context.get("scale", "1")):
                target, places = scaled_target(c.value, c.places, sc)
                votes.update((g, sc) for g, es in groups.items() if _rounds_to(statistics.fmean(e.value for e in es), target, places))
        top = votes.most_common(2)
        if top and top[0][1] >= 2 and top[0][1] * 2 >= len(cs) and (len(top) == 1 or top[1][1] < top[0][1]):
            (group, sc), n = top[0]
            out[key] = {"group": group, "scale": sc, "support": n, "rows": len(cs)}
    return out


def _column_name(header: str) -> str:
    return re.sub(r"[（(].*?[）)]", "", re.sub(r"[*`]", "", header)).strip().lower()


def infer_pivots(claims: list[Any], idx: Index) -> dict[str, dict[str, Any]]:
    """Transposed tables: | | v1 | v2 | with one metric per row, stored as /v1/net, /v2/net.

    The column headers must be keys of one result file, and every number in a row must match one field across all
    columns. Most fields also have to differ between columns somewhere, or the row says nothing. A number that does
    not fit gives no mapping at all, never a conflict: one bad fit cannot tell a wrong report from a wrong field."""
    by_table: dict[str, list[Any]] = {}
    for c in claims:
        by_table.setdefault(c.context["table"], []).append(c)
    out: dict[str, dict[str, Any]] = {}
    for table_claims in by_table.values():
        names = {_column_name(c.context["column"]) for c in table_claims}
        if len(names) < 2 or len(names) > 8 or not all(n in idx.by_segment for n in names):
            continue
        files = set.intersection(*(idx.by_segment[n] for n in names))
        ranked = []
        for path in sorted(p for p in files if _usable_for_pivot(p, table_claims[0].locator.path)):
            mapping = _pivot_file(path, names, table_claims, idx)
            if mapping:
                ranked.append((mapping["varied"], len(mapping["cells"]), path, mapping))
        ranked.sort(key=lambda r: (-r[0], -r[1], r[2]))
        if ranked and (len(ranked) == 1 or ranked[0][:2] != ranked[1][:2]):
            out.update(ranked[0][3]["cells"])
    return out


def _usable_for_pivot(path: str, report: str) -> bool:
    return PurePosixPath(path).stem != PurePosixPath(report).stem


def _pivot_file(path: str, names: set[str], cs: list[Any], idx: Index) -> dict[str, Any] | None:
    fields: dict[tuple[str, ...], dict[str, Entry]] = {}
    for e in idx.by_path[path]:
        for i, k in enumerate(e.keys):
            if k.lower() in names:
                fields.setdefault(e.keys[:i] + ("*",) + e.keys[i + 1:], {})[k.lower()] = e
                break
    slots: dict[tuple[str, int], list[Any]] = {}
    for c in cs:
        slots.setdefault((c.context["row"], c.context.get("part", 0)), []).append(c)
    shallowest: dict[str, int] = {}
    for f in fields:
        shallowest[f[-1]] = min(len(f), shallowest.get(f[-1], len(f)))
    chosen: dict[tuple[str, int], tuple[str, ...]] = {}
    for slot, cells in slots.items():
        if len(cells) < 2:
            continue
        fits = [f for f, by_col in fields.items() if all(_pivot_fits(c, by_col.get(_column_name(c.context["column"]))) for c in cells)]
        # A deeper field of the same name is another subset (/v1/subset/net), not a copy of /v1/net.
        fits = [f for f in fits if not meaning_mismatch(slot[0], f[-1]) and len(f) == shallowest[f[-1]]]
        if not fits:
            continue
        depth = min(len(f) for f in fits)
        fits = [f for f in fits if len(f) == depth]
        if len(fits) == 1:
            chosen[slot] = fits[0]
    uses = Counter(chosen.values())
    chosen = {slot: f for slot, f in chosen.items() if uses[f] == 1}
    # One table reports one kind of record: a row that only fits under another parent fits by coincidence.
    parents = Counter(f[:-1] for f in chosen.values()).most_common(2)
    if not parents or (len(parents) == 2 and parents[0][1] == parents[1][1]):
        return None
    chosen = {slot: f for slot, f in chosen.items() if f[:-1] == parents[0][0]}
    varied = sum(1 for slot in chosen if len({c.value for c in slots[slot]}) > 1)
    if varied < 2 or len(chosen) * 2 < len(slots):
        return None
    cells = {}
    for slot, f in chosen.items():
        for c in slots[slot]:
            cells[c.id] = {"entry": fields[f][_column_name(c.context["column"])], "path": path, "template": "/" + "/".join(f), "rows": len(chosen)}
    return {"varied": varied, "cells": cells}


def _pivot_fits(c: Any, e: Entry | None) -> bool:
    if e is None:
        return False
    return any(_rounds_to(e.value, *scaled_target(c.value, c.places, sc)) for sc in scale_options(c.context.get("scale", "1")))


SPREAD_FIELDS = ("std", "stdev", "sd", "stderr", "sample_sd", "sample_std")


def equally_named_holder(c: Any, entries: list[Entry], chosen: Entry, target: Decimal, places: int) -> Entry | None:
    """A sibling that names this row just as fully and holds the reported number: each record has a qualifier the other
    lacks ("Semantics preserved = Yes" and "= No"), so the report may simply mean that one. A record that only adds words
    to the chosen one ("uniform" and "uniform_delta") is something else: copying its number is still an error."""
    ctoks = claim_tokens(c)

    def qualifiers(e: Entry) -> set[str]:
        return {u for u in e.labels if not any(_token_matches(t, u) for t in ctoks)}

    named, own = _matched(ctoks, chosen), qualifiers(chosen)
    return next((e for e in entries if e is not chosen and _matched(ctoks, e) == named and not own <= qualifiers(e)
                 and _rounds_to(e.value, target, places)), None)


def has_stored_spread(e: Entry) -> bool:
    return any(str(k).lower() in SPREAD_FIELDS and isinstance(v, (int, float)) for k, v in (e.parent or {}).items())


def stored_spread_disagrees(e: Entry, shown: str, scale: str) -> tuple[str, float] | None:
    """The report writes "0.72 ± 0.09" and the record stores its own spread next to the mean."""
    for k, v in (e.parent or {}).items():
        if str(k).lower() in SPREAD_FIELDS and isinstance(v, (int, float)):
            parsed = Decimal(shown)
            target, places = scaled_target(parsed, max(0, -parsed.as_tuple().exponent), scale)
            return None if _rounds_to(float(v), target, places) else (str(k), float(v))
    return None


def aggregate_entries(idx: Index, a: dict[str, Any], c: Any) -> list[Entry]:
    return _aggregate_groups(idx, c).get(tuple(a["group"]), [])


# What a column claims to be, against where its numbers were found. Vocabulary is small on purpose: it only speaks
# when both sides name something it knows and they differ, so an unknown word can never cause a finding.
SPLITS = {"test": ("test", "测试"), "validation": ("val", "valid", "validation", "dev", "验证"), "train": ("train", "training", "训练")}
METRICS = {"precision": ("precision", "精确率", "查准率"), "recall": ("recall", "召回", "查全率"), "f1": ("f1", "f1_score"),
           "accuracy": ("accuracy", "acc", "top1", "准确率"), "auroc": ("auroc", "auc", "roc"), "mae": ("mae",), "rmse": ("rmse",),
           "mse": ("mse",), "loss": ("loss", "损失"), "spearman": ("spearman",), "pearson": ("pearson",), "lpips": ("lpips",),
           "ssim": ("ssim",), "psnr": ("psnr",)}
OUTCOMES = {"correct": ("correct", "正确"), "wrong": ("wrong", "错"), "abstained": ("abstain", "abstained", "abstention", "reject", "rejected", "拒")}
HYPERPARAMETERS = {"momentum", "dropout", "lr", "decay", "seed", "temperature", "epochs", "warmup", "beta1", "beta2"}


def _named(text: str, vocabulary: dict[str, tuple[str, ...]]) -> set[str]:
    words = set(tokens(text))
    return {name for name, aliases in vocabulary.items()
            for a in aliases if a in words or (not a.isascii() and a in text)}


def meaning_mismatch(header: str, location: str) -> tuple[str, str] | None:
    """(kind, explanation) when the column header and the mapped location name different things."""
    for label, vocabulary in (("划分", SPLITS), ("指标", METRICS)):
        said, found = _named(header, vocabulary), _named(location, vocabulary)
        if said and found and not said & found:
            return label, f"列标题指{'、'.join(sorted(said))}，映射到的位置是{'、'.join(sorted(found))}"
    said, found = _named(header, OUTCOMES), _named(location, OUTCOMES)
    if said and found and not said & found:
        return "计数", f"列标题指{'、'.join(sorted(said))}，映射到的字段是{'、'.join(sorted(found))}"
    said = _named(header, METRICS)
    found = HYPERPARAMETERS & set(tokens(location))
    if said and found and not _named(location, METRICS):
        return "超参数", f"列标题指{'、'.join(sorted(said))}，映射到的字段是超参数 {'、'.join(sorted(found))}"
    return None


FAILED_STATUS = {"failed", "failure", "error", "errored", "aborted", "crashed", "killed", "cancelled", "canceled", "timeout", "incomplete", "partial"}
DONE_FLAGS = {"completed", "complete", "finished", "success", "succeeded", "ok"}


def record_problem(e: Entry) -> str | None:
    """The record itself says the run did not finish."""
    for k, v in (e.parent or {}).items():
        key = str(k).lower()
        if key in ("status", "state", "outcome", "result") and isinstance(v, str) and v.strip().lower() in FAILED_STATUS:
            return f"{k} = {v}"
        if key in DONE_FLAGS and v is False:
            return f"{k} = false"
    return None


def counts_disagree(e: Entry) -> tuple[str, float] | None:
    """A stored precision, recall or F1 that does not follow from the tp/fp/fn in the same record."""
    p = {str(k).lower(): v for k, v in (e.parent or {}).items()}
    name = str(e.keys[-1]).lower() if e.keys else ""
    if name not in ("precision", "recall", "f1") or not all(isinstance(p.get(k), (int, float)) for k in ("tp", "fp", "fn")):
        return None
    tp, fp, fn = p["tp"], p["fp"], p["fn"]
    denominator = {"precision": tp + fp, "recall": tp + fn, "f1": 2 * tp + fp + fn}[name]
    if denominator <= 0:
        return None
    expected = (2 * tp if name == "f1" else tp) / denominator
    return None if min(abs(e.value - expected), abs(e.value - expected * 100)) <= 5e-4 else (name, expected)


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
            if (table, col) in maps and not maps[(table, col)]["template"].startswith("text:"):
                continue
            cells = [c for c in cs if c.context["col"] == col]
            header = cells[0].context["column"].lower()
            found = None
            for base, base_claim in rows.items():
                if len(base) < 3 or base.lower() not in header:
                    continue
                for key, m in maps.items():
                    if len(key) != 2 or key[0] != table or key[1] == col:  # a block's mapping is not the whole column's
                        continue
                    t, src = key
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
