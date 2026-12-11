"""Capacity planning: memory shapes, goodput, replica counts and input files."""

from __future__ import annotations

import json
import struct
from pathlib import Path

import pytest

from llmops.capacity import (
    CapacityError,
    Measurement,
    Slo,
    SloTier,
    Task,
    Workload,
    goodput,
    load_tasks,
    load_usage,
    plan,
    replicas,
    shape_from_gguf,
    shape_from_hf_config,
)
from llmops.catalog import load_catalog

ROOT = Path(__file__).resolve().parents[2]


def _gguf(path: Path, metadata: dict[str, object]) -> Path:
    """A GGUF header with string, uint32 and string-array values, and no tensors."""

    def text(value: str) -> bytes:
        raw = value.encode()
        return struct.pack("<Q", len(raw)) + raw

    body = b"GGUF" + struct.pack("<IQQ", 3, 0, len(metadata))
    for key, value in metadata.items():
        body += text(key)
        if isinstance(value, str):
            body += struct.pack("<I", 8) + text(value)
        elif isinstance(value, int):
            body += struct.pack("<II", 4, value)
        else:
            assert isinstance(value, list)
            body += struct.pack("<IIQ", 9, 8, len(value)) + b"".join(map(text, value))
    path.write_bytes(body)
    return path


def test_gguf_shape_matches_what_llama_cpp_reports_for_the_2b_model(tmp_path: Path) -> None:
    # llama.cpp prints 384 MiB for 32768 cells in 6 layers and 77.06 MiB for 4 states
    keys = {
        "block_count": 24, "full_attention_interval": 4, "attention.head_count_kv": 2,
        "attention.key_length": 256, "attention.value_length": 256, "ssm.group_count": 16,
        "ssm.time_step_rank": 16, "ssm.state_size": 128, "ssm.inner_size": 2048,
        "ssm.conv_kernel": 4,
    }  # fmt: skip
    metadata: dict[str, object] = {"general.architecture": "m", "general.tags": ["a", "b"]}
    metadata.update({f"m.{k}": v for k, v in keys.items()})
    shape = shape_from_gguf(_gguf(tmp_path / "m.gguf", metadata))

    assert shape.kv_bytes_per_token == 12 * 1024
    assert shape.state_bytes_per_sequence == 20_201_472
    assert shape.kv_bytes_per_token * 32768 == 384 * 2**20


def test_a_file_that_is_not_gguf_is_rejected(tmp_path: Path) -> None:
    (tmp_path / "x.gguf").write_bytes(b"nope")
    with pytest.raises(CapacityError, match="not a GGUF"):
        shape_from_gguf(tmp_path / "x.gguf")


def test_hf_shape_of_a_dense_model_has_a_cache_in_every_layer(tmp_path: Path) -> None:
    config = {
        "num_hidden_layers": 80, "num_key_value_heads": 8, "num_attention_heads": 64,
        "hidden_size": 8192,
    }  # fmt: skip
    (tmp_path / "config.json").write_text(json.dumps(config))
    (tmp_path / "model.safetensors").write_bytes(b"\0" * 100)

    shape = shape_from_hf_config(tmp_path)

    assert shape.kv_bytes_per_token == 327_680
    assert shape.state_bytes_per_sequence == 0
    assert shape.weights_bytes == 100
    assert shape.memory_bytes(sequences=2, context=10) == 100 + 2 * 10 * 327_680
    assert shape.max_sequences(memory_bytes=10 * 327_680 * 3 + 200, context=10, overhead=0) == 3


def _level(concurrency: int, rate: float, ttft: float, errors: float = 0.0) -> Measurement:
    return Measurement("m", "chat", concurrency, rate, ttft, 0.01, 1.0, errors)


def test_goodput_is_the_fastest_level_that_meets_every_target() -> None:
    levels = [_level(1, 1.0, 0.1), _level(2, 1.8, 0.4), _level(4, 2.5, 0.9), _level(8, 3, 0.2, 0.1)]

    best = goodput(levels, Slo(ttft_s=0.5))

    assert best is not None and best.concurrency == 2
    assert goodput(levels, Slo(ttft_s=0.05)) is None


@pytest.mark.parametrize(("load", "expected"), [(0.0, 2), (1.0, 2), (1.2, 3), (4.8, 6)])
def test_replicas_round_up_and_add_a_spare(load: float, expected: int) -> None:
    assert replicas(load, spare=1) == expected


def test_workloads_of_one_model_share_its_replicas_and_spare() -> None:
    slos = {SloTier.DEMO: Slo(ttft_s=0.5)}
    tasks = {name: Task(name, 512, 256, slos) for name in ("chat", "agent")}
    users = [Workload(name, "m", 3600, 1) for name in ("chat", "agent")]
    levels = [Measurement("m", name, 1, 1.0, 0.1, 0.01, 1.0, 0.0) for name in ("chat", "agent")]

    (model,) = plan(users, tasks, levels, SloTier.DEMO, burst=1.1, headroom=1.2, spare=1)

    assert [round(line.load, 2) for line in model.lines] == [1.32, 1.32]
    assert model.replicas == 4  # 2.64 rounds to 3, plus one spare, not 3 + 3


def test_plan_explains_every_workload_it_cannot_size() -> None:
    tasks = {"chat": Task("chat", 512, 256, {SloTier.DEMO: Slo(ttft_s=0.5)})}
    users = [Workload("chat", name, 3600, 1) for name in ("m", "slow", "unmeasured")]
    levels = [_level(1, 1.0, 0.1), Measurement("slow", "chat", 1, 0.1, 9.0, 0.01, 10.0, 0.0)]

    sized, slow, unmeasured = plan(users, tasks, levels, SloTier.DEMO, burst=2, spare=0)

    assert (sized.lines[0].peak_rate, sized.replicas) == (2.0, 3)
    assert slow.replicas is None and "TTFT" in slow.lines[0].reason
    assert unmeasured.lines[0].reason == "not measured"
    with pytest.raises(CapacityError, match="production"):
        plan(users, tasks, levels, SloTier.PRODUCTION)


@pytest.mark.parametrize(
    "task",
    [
        "{name: a, promptTokens: 1, outputTokens: 1}",
        "{name: a, promptTokens: 1, outputTokens: 1, slo: {demo: {tft: 1}}}",
        "{name: a, promptTokens: 1, outputTokens: 1, slo: {staging: {}}}",
    ],
)
def test_malformed_tasks_are_rejected(tmp_path: Path, task: str) -> None:
    (tmp_path / "tasks.yaml").write_text(f"tasks: [{task}]")
    with pytest.raises(CapacityError):
        load_tasks(tmp_path / "tasks.yaml")


def test_unknown_factors_are_rejected(tmp_path: Path) -> None:
    (tmp_path / "usage.yaml").write_text("workloads: []\nfactors: {margin: 2}")
    with pytest.raises(CapacityError, match="margin"):
        load_usage(tmp_path / "usage.yaml")


def test_the_example_files_agree_with_each_other_and_the_catalog() -> None:
    tasks = load_tasks(ROOT / "capacity" / "tasks.yaml")
    workloads, factors = load_usage(ROOT / "capacity" / "usage.yaml")
    aliases = load_catalog(ROOT / "models" / "catalog" / "catalog.yaml").aliases

    assert {w.task for w in workloads} <= set(tasks)
    assert {w.model for w in workloads} <= set(aliases)
    assert set(factors) == {"burst", "headroom", "spare"}
    for task in tasks.values():
        assert set(task.slos) == set(SloTier)
