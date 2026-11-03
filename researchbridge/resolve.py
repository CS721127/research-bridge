"""Discover actual runs on disk and resolve their identity (fraction, epoch, seed, model, ...).

Identity comes from two places: the folder name and the run's own config. When they disagree, or a config
holds two fields that could both mean "the fraction", the disagreement is recorded on the run; it is never
silently resolved by picking whichever value looks right.
"""

from __future__ import annotations

import re
from pathlib import PurePosixPath
from typing import Any

from .ingest import Parsed
from .model import Run

MARKERS = {"config.json", "metrics.json", "metrics.partial.json", "training_arguments.json", "progress.jsonl",
           "predictions.jsonl", "verification.json"}
NAME_RE = re.compile(r"^(?P<kind>train|eval|evaluate|run)[_-](?P<num>\d+)(?:[_-]epoch[_-]?(?P<epoch>\d+))?$", re.I)
CKPT_RE = re.compile(r"^checkpoint-(\d+)$")
CONFIG_KEYS = ("model", "revision", "seed", "lr", "epochs", "action", "status", "requested_epoch", "completed_epoch",
               "stop_epoch", "script_sha256", "protocol", "test_accessed", "training_documents", "inference_precision")


def basename(path: str) -> str:
    """Last component of a POSIX or Windows path (run folders are referenced from other machines)."""
    return re.split(r"[\\/]", path.rstrip("\\/"))[-1] if path else ""


def _fraction_from_name(num: str) -> float | None:
    # "010" / "025" / "050" / "100" are percentages; plain numbers without a leading zero are left alone.
    if len(num) == 3:
        return int(num) / 100
    return None


def discover_runs(files: dict[str, Parsed]) -> dict[str, Run]:
    dirs: dict[str, set[str]] = {}
    for rel in files:
        p = PurePosixPath(rel)
        if p.name in MARKERS and not any(CKPT_RE.match(part) for part in p.parts[:-1]):
            dirs.setdefault(str(p.parent), set()).add(p.name)
    runs: dict[str, Run] = {}
    for d, markers in sorted(dirs.items()):
        cfg = files.get(f"{d}/config.json")
        config = cfg.data if cfg is not None and isinstance(cfg.data, dict) else {}
        action = str(config.get("action", "")).lower()
        if {"metrics.json", "metrics.partial.json", "predictions.jsonl"} & markers or action.startswith("eval"):
            kind = "eval"
        elif {"training_arguments.json", "progress.jsonl"} & markers or action == "train":
            kind = "train"
        else:
            kind = "unknown"
        run = Run(id=d, kind=kind, path=d)
        name = PurePosixPath(d).name
        m = NAME_RE.match(name)
        if m:
            frac = _fraction_from_name(m["num"])
            if frac is not None:
                run.attrs["fraction"] = frac
                run.attr_sources["fraction"] = f"目录名 {name}"
            if m["epoch"]:
                run.attrs["epoch"] = int(m["epoch"])
                run.attr_sources["epoch"] = f"目录名 {name}"
        for k in CONFIG_KEYS:
            if k in config and k not in run.attrs:
                run.attrs[k] = config[k]
                run.attr_sources[k] = f"{d}/config.json#/{k}"
        if isinstance(config.get("data_sha256"), dict):
            run.attrs["data_sha256"] = config["data_sha256"]
            run.attr_sources["data_sha256"] = f"{d}/config.json#/data_sha256"
        if isinstance(config.get("generation_settings"), dict):
            run.attrs["generation_settings"] = config["generation_settings"]
        if config.get("adapter"):
            run.attrs["adapter"] = basename(str(config["adapter"]))
        if kind == "train" and isinstance(config.get("pmids"), list):
            run.attrs["training_documents"] = len(config["pmids"])
            run.attr_sources["training_documents"] = f"{d}/config.json#/pmids（计数）"
        _resolve_fraction(run, config, d)
        if kind == "eval":
            _attach_metrics(run, files, d)
        if kind == "train":
            run.attrs["checkpoints"], run.attrs["checkpoints_with_weights"] = _checkpoints(files, d)
        runs[d] = run
    return runs


WEIGHT_FILES = ("adapter_model.safetensors", "model.safetensors", "pytorch_model.bin", "adapter_model.bin")


def _checkpoints(files: dict[str, Parsed], d: str) -> tuple[list[int], list[int]]:
    """Checkpoint steps under <run>/checkpoints/, and which of them actually contain weight files."""
    prefix = f"{d}/checkpoints/"
    steps, with_weights = set(), set()
    for rel in files:
        if not rel.startswith(prefix):
            continue
        name, _, rest = rel[len(prefix):].partition("/")
        m = CKPT_RE.match(name)
        if m:
            steps.add(int(m[1]))
            if rest in WEIGHT_FILES:
                with_weights.add(int(m[1]))
    return sorted(steps), sorted(with_weights)


def _resolve_fraction(run: Run, config: dict[str, Any], d: str) -> None:
    tf, f = config.get("training_fraction"), config.get("fraction")
    cfg_value, cfg_key = (tf, "training_fraction") if tf is not None else (f, "fraction") if f is not None else (None, None)
    if run.kind == "eval" and tf is not None and f is not None and tf != f:
        run.notes.append(f"config.json 中 fraction={f} 与 training_fraction={tf} 不同；评估运行按 training_fraction 理解训练比例")
    if cfg_value is None:
        return
    if "fraction" in run.attrs and abs(float(run.attrs["fraction"]) - float(cfg_value)) > 1e-9:
        run.notes.append(f"目录名给出的训练比例 {run.attrs['fraction']} 与 config.json#/{cfg_key}={cfg_value} 不一致")
        run.attrs["fraction_conflict"] = True
    elif "fraction" not in run.attrs:
        run.attrs["fraction"] = float(cfg_value)
        run.attr_sources["fraction"] = f"{d}/config.json#/{cfg_key}"


def _attach_metrics(run: Run, files: dict[str, Parsed], d: str) -> None:
    final, partial = files.get(f"{d}/metrics.json"), files.get(f"{d}/metrics.partial.json")
    for p, complete in ((final, True), (partial, False)):
        if p is None:
            continue
        if p.artifact.parse_status == "failed":
            run.notes.append(f"{p.artifact.path} 无法解析：{p.artifact.error}")
            continue
        if isinstance(p.data, dict):
            run.metrics, run.metrics_source, run.complete = p.data, p.artifact.path, complete
            break
    if run.metrics is not None and not run.complete:
        run.notes.append("只有 metrics.partial.json，没有最终 metrics.json：评估可能未完成")
    ver = files.get(f"{d}/verification.json")
    if ver is not None and isinstance(ver.data, dict):
        run.attrs["verification"] = ver.data
