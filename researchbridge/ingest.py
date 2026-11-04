"""Read-only ingestion of a research project directory.

Nothing here writes into the project. Large binaries (weights, archives) are listed with size and mtime
only; text-like files are hashed and parsed, and a parse failure is recorded instead of being skipped.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .model import Artifact

KINDS = {
    ".md": "markdown", ".markdown": "markdown", ".json": "json", ".jsonl": "jsonl", ".csv": "csv", ".tsv": "csv",
    ".ipynb": "notebook", ".log": "text", ".txt": "text", ".py": "python", ".pdf": "pdf",
    ".yaml": "text", ".yml": "text", ".toml": "text", ".cfg": "text", ".jinja": "text", ".tex": "latex",
}
BINARY = {".safetensors", ".bin", ".pt", ".pth", ".ckpt", ".zip", ".tar", ".gz", ".npy", ".npz", ".pkl", ".png",
          ".jpg", ".jpeg", ".gif", ".parquet", ".arrow", ".h5"}
MAX_PARSE_BYTES = 20 * 1024 * 1024
SKIP_DIRS = {".git", "__pycache__", ".ipynb_checkpoints", ".venv", "node_modules", ".researchbridge", ".fieldnotes"}
SKIP_FILES = {".DS_Store", "Thumbs.db", "desktop.ini"}  # OS metadata, never research evidence


@dataclass
class Parsed:
    """Parsed content of one artifact, with enough structure to point back into it."""

    artifact: Artifact
    lines: list[str] = field(default_factory=list)  # markdown / text / python / jsonl
    data: Any = None  # json value, list of jsonl records, csv rows, notebook cells, pdf pages
    jsonl_errors: list[int] = field(default_factory=list)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def _mtime(path: Path) -> str:
    return datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc).isoformat(timespec="seconds")


def _parse(path: Path, kind: str) -> tuple[list[str], Any, list[int]]:
    if kind == "pdf":
        from pypdf import PdfReader

        pages = [p.extract_text() or "" for p in PdfReader(str(path)).pages]
        return [], pages, []
    text = path.read_text(encoding="utf-8-sig")
    lines = text.splitlines()
    if kind == "json":
        return lines, json.loads(text), []
    if kind == "jsonl":
        records, bad = [], []
        for i, line in enumerate(lines, 1):
            if not line.strip():
                continue
            try:
                records.append((i, json.loads(line)))
            except json.JSONDecodeError:
                bad.append(i)
        return lines, records, bad
    if kind == "csv":
        dialect = "excel-tab" if path.suffix.lower() == ".tsv" else "excel"
        return lines, list(csv.DictReader(io.StringIO(text), dialect=dialect)), []
    if kind == "notebook":
        nb = json.loads(text)
        cells = []
        for i, c in enumerate(nb.get("cells", [])):
            src = "".join(c.get("source", []))
            outs = []
            for o in c.get("outputs", []) or []:
                if "text" in o:
                    outs.append("".join(o["text"]))
                elif "data" in o and "text/plain" in o["data"]:
                    outs.append("".join(o["data"]["text/plain"]))
            cells.append({"index": i, "type": c.get("cell_type"), "source": src, "outputs": "\n".join(outs),
                          "execution_count": c.get("execution_count")})
        return lines, cells, []
    return lines, None, []


def ingest(root: Path) -> dict[str, Parsed]:
    """Walk the project read-only. Returns relative path -> Parsed, in sorted (deterministic) order."""
    root = root.resolve()
    out: dict[str, Parsed] = {}
    for path in sorted(root.rglob("*")):
        rel_parts = path.relative_to(root).parts
        if any(p in SKIP_DIRS for p in rel_parts) or path.name in SKIP_FILES or not path.is_file():
            continue
        rel = path.relative_to(root).as_posix()
        suffix = path.suffix.lower()
        size = path.stat().st_size
        if suffix in BINARY or size > MAX_PARSE_BYTES:
            out[rel] = Parsed(Artifact(rel, "binary", size, _mtime(path), None, "listed"))
            continue
        kind = KINDS.get(suffix, "other")
        art = Artifact(rel, kind, size, _mtime(path), _sha256(path), "skipped" if kind == "other" else "parsed")
        parsed = Parsed(art)
        if kind != "other":
            try:
                parsed.lines, parsed.data, parsed.jsonl_errors = _parse(path, kind)
                if parsed.jsonl_errors:
                    art.error = f"{len(parsed.jsonl_errors)} 行不是合法 JSON（行 {parsed.jsonl_errors[:5]}）"
            except Exception as e:  # recorded, never silently dropped
                art.parse_status, art.error = "failed", f"{type(e).__name__}: {e}"[:300]
        out[rel] = parsed
    return out
