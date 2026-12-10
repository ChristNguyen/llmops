"""GPU pre-sizing: calibration against published throughput, and N+1 placement."""

from __future__ import annotations

import math
from pathlib import Path

import pytest

from llmops.capacity import CapacityError, Slo, Task, load_tasks
from llmops.gpu_inputs import (
    Case,
    FailureDomain,
    Precision,
    load_gpu_plan,
    load_gpus,
    load_models,
)
from llmops.gpu_sizing import Setup, estimate_cluster, estimate_replica, place

CAPACITY = Path(__file__).resolve().parents[2] / "capacity"
GPUS = load_gpus(CAPACITY / "gpus.yaml")
MODELS = load_models(CAPACITY / "models.yaml")
PLAN = load_gpu_plan(CAPACITY / "gpu-plan.yaml")
TASKS = load_tasks(CAPACITY / "tasks.yaml")


# TensorRT-LLM "Total Output Throughput", FP8, H100 SXM, offline at maximum load:
# https://nvidia.github.io/TensorRT-LLM/performance/perf-overview.html
@pytest.mark.parametrize(
    ("model", "gpus", "prompt", "output", "published"),
    [
        ("llama-3.1-8b", 1, 128, 128, 26_401),
        ("llama-3.1-8b", 1, 1000, 1000, 14_992),
        ("llama-3.1-8b", 1, 20_000, 2000, 1341),
        ("llama-3.3-70b", 2, 128, 128, 6092),
        ("llama-3.3-70b", 2, 1000, 1000, 4181),
        ("llama-3.3-70b", 2, 5000, 500, 866),
    ],
)
def test_the_typical_estimate_stays_below_published_maximum_throughput(
    model: str, gpus: int, prompt: int, output: int, published: int
) -> None:
    setup = Setup(GPUS["h100-sxm"], gpus, Precision.FP8, 2, PLAN.efficiency[Case.TYPICAL])

    estimate = estimate_replica(MODELS[model], setup, Task("t", prompt, output, {}), Slo())

    assert 0.4 * published <= estimate.requests_per_s * output <= published


def test_a_tighter_latency_target_means_a_smaller_batch() -> None:
    setup = Setup(GPUS["h200-sxm"], 1, Precision.BF16, 2, PLAN.efficiency[Case.TYPICAL])
    card, task = MODELS["qwen3.5-27b"], TASKS["chat"]

    loose = estimate_replica(card, setup, task, Slo(itl_s=0.1))
    tight = estimate_replica(card, setup, task, Slo(itl_s=0.02))

    assert 0 < tight.batch < loose.batch
    assert tight.itl_s <= 0.02 and not tight.breaches
    assert estimate_replica(card, setup, task, Slo(itl_s=0.001)).breaches


def test_a_model_that_does_not_fit_says_so() -> None:
    setup = Setup(GPUS["l40s"], 1, Precision.BF16, 2, PLAN.efficiency[Case.TYPICAL])

    estimate = estimate_replica(MODELS["qwen3.5-397b-a17b"], setup, TASKS["chat"], Slo())

    assert estimate.breaches == ("does not fit in GPU memory",)


def test_a_mixture_of_experts_reads_more_weights_at_larger_batches() -> None:
    card = MODELS["qwen3.5-35b-a3b"]

    assert card.read_share(1) == pytest.approx(3 / 35)
    assert card.read_share(1) < card.read_share(16) < card.read_share(256) <= 1
    assert MODELS["qwen3.5-9b"].read_share(64) == 1


@pytest.mark.parametrize("demands", [[(1, 1)], [(5, 2), (3, 1)], [(3, 8)], [(7, 4), (2, 2)]])
def test_losing_any_node_leaves_enough_replicas(demands: list[tuple[int, int]]) -> None:
    placement = place(demands, gpus_per_node=8, domain=FailureDomain.NODE)

    for (needed, size), count in zip(demands, placement.replicas, strict=True):
        assert count >= 2
        assert count - math.ceil(count / placement.nodes) >= needed
        assert math.ceil(count / placement.nodes) * size <= 8
    assert placement.gpus_used <= placement.nodes * 8


def test_replica_redundancy_adds_one_replica() -> None:
    assert place([(3, 2)], 8, FailureDomain.REPLICA).replicas == (4,)


def test_the_example_plan_is_feasible_on_its_gpu() -> None:
    result = estimate_cluster(PLAN, GPUS[PLAN.gpu], MODELS, TASKS, Case.TYPICAL)

    assert result.placement is not None
    assert result.gpus_bought >= result.placement.gpus_used


def test_fp8_falls_back_to_bf16_on_a_gpu_without_it() -> None:
    assert not GPUS["a100-80g-sxm"].supports(Precision.FP8)
    with pytest.raises(CapacityError):
        GPUS["a100-80g-sxm"].tflops(Precision.FP8)
