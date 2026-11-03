"""Synthetic research projects for tests. All numbers are made up and say nothing about real experiments."""

from __future__ import annotations

import json
from pathlib import Path

CONFIG = {"model": "demo/model-1b", "revision": "abc123", "script_sha256": "s" * 64, "protocol": "exact-v1",
          "seed": 7, "inference_precision": "bf16", "data_sha256": {"train": "t" * 64, "dev": "d" * 64},
          "test_accessed": False, "generation_settings": {"do_sample": False}}


def _w(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data if isinstance(data, str) else json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def metrics(tp: int, fp: int, fn: int) -> dict:
    p, r = tp / (tp + fp), tp / (tp + fn)
    return {"tp": tp, "fp": fp, "fn": fn, "precision": p, "recall": r, "f1": 2 * p * r / (p + r), "documents": 4}


def add_eval(root: Path, frac: int, epoch: int, counts: tuple[int, int, int], *, partial: bool = False,
             name: str | None = None) -> Path:
    d = root / (name or f"eval_{frac:03d}_epoch_{epoch}")
    tp, fp, fn = counts
    # four documents whose per-document counts sum to the totals
    per = [(tp // 4 + (1 if i < tp % 4 else 0), fp // 4 + (1 if i < fp % 4 else 0), fn // 4 + (1 if i < fn % 4 else 0))
           for i in range(4)]
    _w(d / "predictions.jsonl", "\n".join(json.dumps({"id": i, "tp": a, "fp": b, "fn": c}) for i, (a, b, c) in enumerate(per)) + "\n")
    _w(d / "config.json", {**CONFIG, "action": "evaluate", "training_fraction": frac / 100, "stop_epoch": epoch,
                           "training_documents": frac * 2})
    _w(d / ("metrics.partial.json" if partial else "metrics.json"), metrics(*counts))
    _w(d / "verification.json", {"verified": True, "documents": 4, "gold_mentions": tp + fn, "f1": metrics(*counts)["f1"]})
    return d


def add_train(root: Path, frac: int, epochs: int, steps_per_epoch: int = 5) -> Path:
    d = root / f"train_{frac:03d}"
    _w(d / "config.json", {**CONFIG, "action": "train", "fraction": frac / 100, "epochs": epochs,
                           "pmids": [str(i) for i in range(frac * 2)]})
    _w(d / "training_arguments.json", {"num_train_epochs": epochs, "seed": 7})
    _w(d / "progress.jsonl", json.dumps({"step": 1, "loss": 1.0}) + "\n")
    for e in range(1, epochs + 1):
        _w(d / "checkpoints" / f"checkpoint-{e * steps_per_epoch}" / "trainer_state.json", {"epoch": e})
    return d


def table(rows: list[tuple[int, int, str, str, str]]) -> str:
    """rows: (fraction %, epoch, P, R, F1) as display strings."""
    head = "| 训练比例 | 轮次 | Precision | Recall | F1 |\n|---|---:|---:|---:|---:|\n"
    return head + "\n".join(f"| {f}% | {e} | {p} | {r} | {f1} |" for f, e, p, r, f1 in rows) + "\n"


def pct(x: float) -> str:
    return f"{x * 100:.2f}%"


def base_project(root: Path) -> Path:
    """Two fractions x two epochs, all consistent; the report is written by each test."""
    _w(root / "plan.json", {"candidate_epochs": [1, 2], "epochs": 2, "seed": 7, "test_evaluated": False,
                            "selection": "maximum dev F1; earliest epoch on ties"})
    for frac, runs in ((10, [(30, 20, 25), (40, 15, 15)]), (50, [(50, 10, 10), (48, 12, 12)])):
        add_train(root, frac, 2)
        for epoch, counts in enumerate(runs, 1):
            add_eval(root, frac, epoch, counts)
    return root


def write_report(root: Path, body: str, name: str = "report.md") -> None:
    _w(root / name, body)
