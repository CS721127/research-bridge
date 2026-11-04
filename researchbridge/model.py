"""Core records. Facts, inferences and suggested actions are kept in separate fields on purpose."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from decimal import Decimal
from typing import Any

# Finding statuses (transition doc §3). REPRODUCED is reserved for a real re-execution (Phase 3).
VERIFIED = "verified"
CONFLICTING = "conflicting"
INSUFFICIENT = "insufficient_evidence"
NOT_CHECKED = "not_checked"
STATUS_ZH = {VERIFIED: "已验证", CONFLICTING: "存在冲突", INSUFFICIENT: "证据不足", NOT_CHECKED: "尚未检查"}


@dataclass
class Locator:
    """Where a piece of evidence sits: a line, a JSON pointer, a notebook cell, or a PDF page."""

    path: str  # relative to the project root
    line: int | None = None
    pointer: str | None = None
    cell: int | None = None
    page: int | None = None
    text: str | None = None

    def short(self) -> str:
        where = (f":{self.line}" if self.line is not None else f"#{self.pointer}" if self.pointer is not None
                 else f" cell {self.cell}" if self.cell is not None else f" p.{self.page}" if self.page is not None else "")
        return f"{self.path}{where}"


@dataclass
class Artifact:
    path: str
    kind: str  # markdown | json | jsonl | csv | notebook | text | python | pdf | binary | other
    size: int
    mtime: str
    sha256: str | None  # None for large binaries that were only listed
    parse_status: str  # parsed | listed | failed | skipped
    error: str | None = None


@dataclass
class Run:
    """An actual training or evaluation run found on disk (as opposed to a planned experiment)."""

    id: str
    kind: str  # train | eval | unknown
    path: str
    attrs: dict[str, Any] = field(default_factory=dict)  # resolved identity: fraction, epoch, seed, model ...
    attr_sources: dict[str, str] = field(default_factory=dict)  # attr -> locator text
    metrics: dict[str, Any] | None = None  # from the final metrics file
    metrics_source: str | None = None
    complete: bool = False  # final metrics present (not only a partial file)
    notes: list[str] = field(default_factory=list)


@dataclass
class Claim:
    id: str
    kind: str  # metric | best_epoch | count | test_not_evaluated | retained | excluded | counts
    text: str
    locator: Locator
    context: dict[str, Any] = field(default_factory=dict)  # e.g. fraction, epoch, split
    metric: str | None = None
    value: Decimal | None = None
    places: int | None = None  # decimal places of the claimed value (as a fraction 0..1)
    display: str | None = None  # the value exactly as written in the report, e.g. "67.07%"
    source: str = "extracted"  # extracted | user
    key: str = ""  # stable across runs (content-derived); decisions refer to this, never to the positional id


@dataclass
class Evidence:
    locator: Locator
    value: Any = None
    sha256: str | None = None
    role: str = "primary"  # primary (raw run output) | secondary (summary written later) | recomputed


@dataclass
class ToolExecution:
    tool: str
    args: dict[str, Any]
    result: Any
    ok: bool = True
    error: str | None = None


@dataclass
class Finding:
    id: str
    claim_id: str | None
    check: str
    status: str
    facts: list[str] = field(default_factory=list)  # what the files say
    inference: str = ""  # what we conclude from the facts, and its limits
    action: str = ""  # suggested next step for the researcher
    evidence: list[Evidence] = field(default_factory=list)
    severity: str = "info"  # info | warning | error
    needs_review: bool = False
    key: str = ""  # stable across runs: check + claim key, or check + subject for project-level checks
    decided: dict[str, Any] | None = None  # a human decision applied to this finding


def to_jsonable(obj: Any) -> Any:
    if hasattr(obj, "__dataclass_fields__"):
        return to_jsonable(asdict(obj))
    if isinstance(obj, dict):
        return {k: to_jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [to_jsonable(v) for v in obj]
    if isinstance(obj, (set, frozenset)):
        return sorted(to_jsonable(v) for v in obj)
    if isinstance(obj, Decimal):
        return str(obj)
    return obj
