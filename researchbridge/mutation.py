"""Mutation test for table verification: inject known errors and count how many are still called verified.

  python -m researchbridge.mutation PROJECT [--json OUT]

Everything happens in memory on parsed data, so the project directory stays untouched. An "escape" is an injected
error that the checker still reports as verified. Whole-column swaps are reported separately: they are a documented
limit, because column mappings are inferred from values and follow a swap.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
from collections import Counter
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable

from . import cli, locate
from .claims import extract
from .ingest import ingest
from .model import CONFLICTING, VERIFIED, Claim
from .resolve import discover_runs
from .verify import Checker


def _unit(c: Claim) -> Decimal:
    return Decimal(1).scaleb(-c.places)


def _moved(c: Claim, value: Decimal) -> Claim:
    return dataclasses.replace(c, value=value, display=str(value))


class Harness:
    def __init__(self, project: Path):
        self.files = ingest(project)
        runs = discover_runs(self.files)
        claims, _ = extract(self.files, cli.default_reports(self.files, runs), None)
        self.claims = [c for c in claims if c.kind == "table_value"]
        self.index = locate.build_index(self.files)
        self.checker = Checker(self.files, runs, {}, project.resolve())
        self.checker.index = self.index

    def table(self, name: str) -> list[Claim]:
        return [c for c in self.claims if c.context["table"] == name]

    def _infer_rest(self, table_claims: list[Claim]) -> None:
        ch = self.checker
        ch.pivots = locate.infer_pivots(table_claims, self.index)
        ch.derived = locate.infer_derived_columns(table_claims, self.index, ch.col_maps)
        for key in ch.derived:
            ch.col_maps.pop(key, None)
        ch.aggregates = locate.infer_aggregate_columns(table_claims, self.index, ch.col_maps)
        ch.keyed = locate.infer_keyed_rows(table_claims, self.index, ch.col_maps, ch.pivots)

    def status(self, table_claims: list[Claim], target: Claim) -> str:
        """Run the real column inference and the real check on a (possibly mutated) table."""
        ch = self.checker
        ch.findings = []
        ch.col_maps = locate.infer_column_maps(table_claims, self.index)
        self._infer_rest(table_claims)
        ch.check_table_value(target)
        return ch.findings[-1].status

    def statuses(self, table_claims: list[Claim]) -> dict[str, str]:
        ch = self.checker
        ch.findings = []
        ch.col_maps = locate.infer_column_maps(table_claims, self.index)
        self._infer_rest(table_claims)
        out = {}
        for c in table_claims:
            ch.check_table_value(c)
            out[c.id] = ch.findings[-1].status
        return out

    def baseline(self) -> dict[str, str]:
        out: dict[str, str] = {}
        for name in sorted({c.context["table"] for c in self.claims}):
            out.update(self.statuses(self.table(name)))
        return out


def _alter_source(h: Harness, table: list[Claim], c: Claim) -> tuple[locate.Entry, float] | None:
    """Change the stored result behind this cell by 10%. Returns what to restore, or None if nothing maps to it."""
    key = (c.context["table"], c.context["col"])
    h.checker.col_maps = locate.infer_column_maps(table, h.index)
    h._infer_rest(table)
    derived = h.checker.derived.get(key)
    # Alter the value this cell is actually checked against, not a free-text copy that was set aside.
    mapped = locate.column_map(h.checker.col_maps, c.context)
    m = derived["source"] if derived else mapped
    if derived or not m:
        e = locate.mapped_entry(h.index, m, locate.claim_tokens(c)) if m else None
    else:  # the record the check reads, which may sit in a file that names the row better
        best = locate.row_entries(h.index, m, c)[0]
        e = best[0] if best and len({x.value for x in best}) == 1 else None
    if c.id in h.checker.pivots and mapped is None:
        e = h.checker.pivots[c.id]["entry"]
    keyed = h.checker.keyed.get(c.id)
    if e is None and not derived and mapped is None and keyed and len({x.value for x in keyed["entries"]}) == 1:
        e = keyed["entries"][0]
    if e is None or e.value == 0:
        return None
    old = e.value
    _reindex(h.index, e, old * 1.1)
    return e, old


def _reindex(idx: locate.Index, e: locate.Entry, value: float) -> None:
    idx.buckets[int(round(e.value * locate.BUCKET))].remove(e)
    e.value = value
    idx.voted.clear()
    idx.buckets.setdefault(int(round(value * locate.BUCKET)), []).append(e)


def run(project: Path) -> dict[str, Any]:
    h = Harness(project)
    base = h.baseline()
    verified = [c for c in h.claims if base[c.id] == VERIFIED]
    results: dict[str, Counter] = {}
    escapes: list[dict[str, Any]] = []

    def record(kind: str, c: Claim, status: str, note: str) -> None:
        results.setdefault(kind, Counter())[status] += 1
        if status == VERIFIED:
            escapes.append({"mutation": kind, "table": c.context["table"], "row": c.context["row"],
                            "column": c.metric, "reported": c.display, "note": note})

    def one_cell(kind: str, new_value: Callable[[Claim, list[Claim]], Decimal | None]) -> None:
        for c in verified:
            table = h.table(c.context["table"])
            v = new_value(c, table)
            if v is None or v == c.value:
                continue
            bad = _moved(c, v)
            mutated = [bad if x.id == c.id else x for x in table]
            record(kind, c, h.status(mutated, bad), str(v))

    one_cell("last_digit", lambda c, _: c.value + _unit(c))
    one_cell("plus_10_percent", lambda c, _: (c.value * Decimal("1.1")).quantize(_unit(c)) if c.value else c.value + 10 * _unit(c))

    def other_row(c: Claim, table: list[Claim]) -> Decimal | None:
        peers = [x.value for x in table if x.context["col"] == c.context["col"] and x.value != c.value]
        return peers[0] if peers else None

    one_cell("copied_from_other_row", other_row)

    def transposed(c: Claim, _: list[Claim]) -> Decimal | None:
        digits = str(abs(c.value))
        pos = [i for i, ch in enumerate(digits) if ch.isdigit()]
        for a, b in zip(pos[-2:], pos[-1:]):
            if digits[a] != digits[b]:
                s = list(digits)
                s[a], s[b] = s[b], s[a]
                return Decimal(("-" if c.value < 0 else "") + "".join(s))
        return None

    one_cell("transposed_digits", transposed)

    # A whole column made up: shift every cell. Nothing in it should come back verified.
    columns: dict[tuple[str, int], list[Claim]] = {}
    for c in verified:
        columns.setdefault((c.context["table"], c.context["col"]), []).append(c)
    for (name, col), cs in sorted(columns.items()):
        table = h.table(name)
        bad = {c.id: _moved(c, c.value + 7 * _unit(c)) for c in table if c.context["col"] == col}
        st = h.statuses([bad.get(x.id, x) for x in table])
        for cid, b in bad.items():
            record("fabricated_column", b, st[cid], "every cell shifted by 7 units")

    # The report stays, the stored result changes.
    for c in verified:
        table = h.table(c.context["table"])
        changed = _alter_source(h, table, c)
        if changed is None:
            continue
        record("result_file_altered", c, h.status(table, c), "stored value +10%")
        _reindex(h.index, changed[0], changed[1])

    # Documented limit: two whole columns swapped. Mapping follows the values, so these stay verified.
    swap = Counter()
    for name in sorted({c.context["table"] for c in verified}):
        table = h.table(name)
        cols = sorted({c.context["col"] for c in table if base[c.id] == VERIFIED})
        if len(cols) < 2:
            continue
        a, b = cols[:2]
        by_row = {(x.context["row"], x.context["col"]): x for x in table}
        moved = []
        for x in table:
            other = by_row.get((x.context["row"], b if x.context["col"] == a else a)) if x.context["col"] in (a, b) else None
            moved.append(dataclasses.replace(x, value=other.value, places=other.places, display=other.display) if other else x)
        st = h.statuses(moved)
        before = {x.id: x.value for x in table}
        changed_cells = [x for x in moved if x.value != before[x.id]]  # a cell with nothing to swap with is not a test
        swap.update(st[x.id] for x in changed_cells)

    injected = sum(sum(v.values()) for v in results.values())
    return {
        "project": project.name,
        "table_cells": len(h.claims),
        "verified_baseline": len(verified),
        "injected": injected,
        "by_mutation": {k: dict(v) for k, v in results.items()},
        "escapes": len(escapes),
        "escape_details": escapes,
        "caught_as_conflict": sum(v[CONFLICTING] for v in results.values()),
        "known_limit_whole_column_swap": dict(swap),
    }


def main() -> int:
    ap = argparse.ArgumentParser(prog="researchbridge.mutation")
    ap.add_argument("project", type=Path)
    ap.add_argument("--json", type=Path, help="写入完整结果（含每个逃逸样本）")
    args = ap.parse_args()
    r = run(args.project)
    if args.json:
        args.json.write_text(json.dumps(r, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"表格单元格 {r['table_cells']}，基线已验证 {r['verified_baseline']}，注入错误 {r['injected']}")
    for k, v in r["by_mutation"].items():
        print(f"  {k}: " + "，".join(f"{s} {n}" for s, n in sorted(v.items())))
    print(f"逃逸（注入错误仍判已验证）{r['escapes']}；判为冲突 {r['caught_as_conflict']}")
    print(f"已知局限 整列互换：{r['known_limit_whole_column_swap']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
