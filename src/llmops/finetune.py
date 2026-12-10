"""Training data for a LoRA fine-tune, built from a reviewed facts file."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import yaml


class DatasetError(ValueError):
    """The facts file cannot produce a training set."""


@dataclass(frozen=True)
class Dataset:
    train: int
    valid: int


def _example(system: str, question: str, answer: str) -> str:
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": question},
        {"role": "assistant", "content": answer},
    ]
    return json.dumps({"messages": messages}, ensure_ascii=False)


def build(facts: Path, output: Path) -> Dataset:
    """Write ``train.jsonl`` and ``valid.jsonl``; the last wording of each fact validates."""
    try:
        raw = yaml.safe_load(facts.read_text(encoding="utf-8"))
        system = str(raw["system"])
        train: list[str] = []
        valid: list[str] = []
        for fact in raw["facts"]:
            *seen, held_out = fact["questions"]
            if not seen:
                raise DatasetError(f"{fact['answer']!r} needs at least two questions")
            train += [_example(system, q, fact["answer"]) for q in seen]
            valid.append(_example(system, held_out, fact["answer"]))
    except (OSError, yaml.YAMLError, KeyError, TypeError, ValueError) as exc:
        raise DatasetError(f"invalid facts file {facts}: {exc}") from exc
    output.mkdir(parents=True, exist_ok=True)
    (output / "train.jsonl").write_text("\n".join(train) + "\n", encoding="utf-8")
    (output / "valid.jsonl").write_text("\n".join(valid) + "\n", encoding="utf-8")
    return Dataset(len(train), len(valid))
