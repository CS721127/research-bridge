"""Keyword retrieval over a project's files. Every hit points back to a file and a position.

JSON and CSV contribute their names (keys, column headers, labels), not their numbers: a search should lead to where a
record is, and matching on values would turn retrieval into a way of fishing for a number.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from typing import Any, Iterator

from .ingest import Parsed
from .locate import tokens

MAX_KEYS = 400
SNIPPET = 220
SECRET_NAME = re.compile(r"(^|/)\.env|secret|credential|password|passwd|api[_-]?key|\.pem$|id_rsa|\.netrc$", re.I)
READABLE_KINDS = {"json", "jsonl", "csv", "text", "markdown", "python", "notebook", "latex"}


def readable(path: str, parsed: Parsed | None) -> bool:
    """What an investigation may read. Credentials are never content, whatever they are called inside the project."""
    return parsed is not None and parsed.artifact.parse_status == "parsed" and parsed.artifact.kind in READABLE_KINDS and not SECRET_NAME.search(path)


@dataclass
class Chunk:
    path: str
    where: str
    text: str
    terms: Counter


def _json_names(x: Any, seen: set[str]) -> None:
    if len(seen) >= MAX_KEYS:
        return
    if isinstance(x, dict):
        for k, v in x.items():
            if not str(k).isdigit():
                seen.add(str(k))
            _json_names(v, seen)
    elif isinstance(x, list):
        for v in x[:50]:
            _json_names(v, seen)
    elif isinstance(x, str) and len(x) <= 40:
        seen.add(x)


def _chunks(path: str, p: Parsed) -> Iterator[tuple[str, str]]:
    kind = p.artifact.kind
    if kind == "json":
        names: set[str] = set()
        _json_names(p.data, names)
        yield "键名", " ".join(sorted(names))
    elif kind == "csv" and isinstance(p.data, list) and p.data and isinstance(p.data[0], dict):
        labels = {str(v) for row in p.data[:200] for v in row.values() if isinstance(v, str) and len(v) <= 40 and not re.search(r"^[-\d.,%]*$", v)}
        yield "列名和标签", " ".join(list(p.data[0]) + sorted(labels))
    elif kind in ("markdown", "text", "latex", "python") and p.lines:
        start, block = 1, []
        for i, line in enumerate(p.lines, 1):
            if line.strip():
                block.append(line)
            if (not line.strip() or len(block) >= 20) and block:
                yield f"第{start}行", "\n".join(block)
                block = []
            if not block:
                start = i + 1
        if block:
            yield f"第{start}行", "\n".join(block)


class Retriever:
    def __init__(self, files: dict[str, Parsed]):
        self.chunks: list[Chunk] = []
        for path, p in sorted(files.items()):
            if readable(path, p):
                for where, text in _chunks(path, p):
                    self.chunks.append(Chunk(path, where, text, Counter(tokens(path) + tokens(text))))
        self.df: Counter = Counter(t for c in self.chunks for t in c.terms)

    def search(self, query: str, k: int = 8) -> list[dict[str, str]]:
        total = max(len(self.chunks), 1)
        words = set(tokens(query))
        scored = []
        for c in self.chunks:
            score = sum((1 + math.log(c.terms[w])) * math.log(1 + total / self.df[w]) for w in words if w in c.terms)
            if score:
                scored.append((-score, c.path, c.where, c))
        scored.sort(key=lambda s: s[:3])
        return [{"path": c.path, "where": c.where, "text": c.text[:SNIPPET]} for *_, c in scored[:k]]
