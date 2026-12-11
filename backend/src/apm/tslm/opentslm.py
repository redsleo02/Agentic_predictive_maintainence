"""Prepared for OpenTSLM: turn a window into a training sample, and read a model's answer.

PREPARED, NOT ACTIVE: there is no trained model, and neither torch nor opentslm is installed.
``load_model`` is the one place to plug a model in (docs/timenet.md).

A sample is the dict OpenTSLM trains on (its ``PromptWithAnswer.to_dict()``): a text before the
signals, one text plus one normalised series per signal, a text after them, and the answer.
Training and live use share ``build_prompt``, so the model always sees the same format.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

import numpy as np

from apm.seed.reference import FAILURE_MODES
from apm.tslm.windows import NO_FAULT, SPLIT_SHARES, WINDOW_DAYS

if TYPE_CHECKING:
    from timenet.dataset import TimeFDataset

ANSWERS = {m["code"]: m["name"] for m in FAILURE_MODES} | {NO_FAULT: "No fault"}

PRE_PROMPT = (
    f"You are given the hourly sensor readings of an industrial air compressor over "
    f"{WINDOW_DAYS} days. Decide which faults, if any, are developing at the end of the period. "
    "Load, room temperature and the time since the last service also move the readings."
)
POST_PROMPT = (
    "Possible answers: " + "; ".join(ANSWERS.values()) + ". Name every fault that applies. "
    'You must end your response with "Answer: " and the answer.'
)


@dataclass(frozen=True)
class Reading:
    name: str
    unit: str
    values: np.ndarray  # hourly; NaN while the machine stands still or a sensor drops out


def fill_gaps(values: np.ndarray) -> np.ndarray | None:
    """OpenTSLM cannot read gaps: repeat the last reading. None if there are no readings."""
    values = np.asarray(values, dtype=float)
    known = np.flatnonzero(~np.isnan(values))
    if not len(known):
        return None
    last = np.maximum(np.searchsorted(known, np.arange(len(values)), side="right") - 1, 0)
    return values[known[last]]


def build_prompt(readings: Iterable[Reading], context: Mapping[str, object]) -> dict:
    """The model's input (everything except the answer)."""
    texts, series = [], []
    for r in readings:
        filled = fill_gaps(r.values)
        if filled is None:
            continue
        mean, std = float(filled.mean()), float(filled.std())
        texts.append(f"{r.name} in {r.unit}, it has mean {mean:.4g} and std {std:.4g}:")
        series.append(np.round((filled - mean) / max(std, 1e-6), 3).tolist())
    facts = "; ".join(f"{k}: {v}" for k, v in context.items())
    return {
        "pre_prompt": f"{PRE_PROMPT} Machine: {facts}." if facts else PRE_PROMPT,
        "time_series_text": texts,
        "time_series": series,
        "post_prompt": POST_PROMPT,
    }


def format_answer(labels: Iterable[str]) -> str:
    return "Answer: " + "; ".join(ANSWERS[code] for code in labels)


def parse_answer(text: str) -> tuple[str, ...] | None:
    """Failure mode codes in a model's reply, or None if it gave no usable answer."""
    _, found, tail = text.rpartition("Answer:")
    if not found:
        return None
    by_name = {name.lower(): code for code, name in ANSWERS.items()}
    names = [p.strip(" .\n").lower() for p in tail.split("<")[0].split(";")]
    codes = [by_name.get(n) for n in names]
    # "No fault" together with a fault contradicts itself.
    if None in codes or (NO_FAULT in codes and len(set(codes)) > 1):
        return None
    return tuple(sorted(set(codes)))


def samples(dataset: TimeFDataset, split: str) -> Iterable[dict]:
    """OpenTSLM samples from the classification tasks of one split of the TimeNet dataset."""
    from timenet.types import ClassificationTask, read_value

    for task in dataset.iter_tasks(split=split):
        if not isinstance(task, ClassificationTask):
            continue
        record = task.inputs[0]
        readings = [
            Reading(
                s.name,
                s.metadata["unit"],
                s.to_arrow().to_numpy(zero_copy_only=False).astype(float),
            )
            for s in record.signals
        ]
        context = {
            a.key: f"{read_value(a.value)} {a.unit or ''}".strip() for a in task.input_annotations
        }
        labels = [read_value(x) for x in task.targets]
        yield {
            "id": f"m{record.metadata['machine_id']}-{record.metadata['window_end'][:10]}",
            "machine_id": record.metadata["machine_id"],
            **build_prompt(readings, context),
            "answer": format_answer(labels),
            "label": labels,
        }


@dataclass
class SplitStats:
    windows: int = 0
    machines: set[int] = field(default_factory=set)
    labels: Counter[str] = field(default_factory=Counter)


def write_samples(dataset: TimeFDataset, out_dir: Path) -> dict[str, SplitStats]:
    """Write train/validation/test.jsonl."""
    out_dir.mkdir(parents=True, exist_ok=True)
    stats = {}
    for split in SPLIT_SHARES:
        s = stats[split] = SplitStats()
        with (out_dir / f"{split}.jsonl").open("w", encoding="utf-8") as f:
            for sample in samples(dataset, split):
                f.write(json.dumps(sample, ensure_ascii=False) + "\n")
                s.windows += 1
                s.machines.add(sample["machine_id"])
                s.labels.update(sample["label"])
    return stats


# --------------------------------------------------------------------------- the model (later)


class SignalModel(Protocol):
    """What the rest of the product will need from a trained model."""

    def generate(self, prompt: dict) -> str:
        """Reply to a ``build_prompt`` result; read it with ``parse_answer``."""
        ...


def load_model(checkpoint: str) -> SignalModel:
    """Not implemented yet: needs a checkpoint fine-tuned on our samples (docs/timenet.md)."""
    raise NotImplementedError(
        "OpenTSLM is prepared but not connected: no model has been trained on our data yet. "
        "See docs/timenet.md for the next steps."
    )
