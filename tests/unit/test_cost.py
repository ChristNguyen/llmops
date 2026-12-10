import json

import pytest

from llmops.cost import CostError, costs


def _results(tmp_path, rows):
    path = tmp_path / "results.json"
    path.write_text(json.dumps({"rows": rows}), encoding="utf-8")
    return path


def _row(rate, errors=0, concurrency=1):
    return {"target": "gpu", "scenario": "chat", "concurrency": concurrency,
            "errors": errors, "output_tokens_per_s": rate}  # fmt: skip


def test_cost_uses_the_best_error_free_rate(tmp_path):
    path = _results(tmp_path, [_row(100), _row(250, concurrency=4), _row(900, errors=1)])
    (cost,) = costs(path, hourly_price=0.9)
    assert cost.throughput.concurrency == 4
    assert cost.per_million_output_tokens == pytest.approx(1.0)


def test_idle_time_raises_the_cost(tmp_path):
    (cost,) = costs(_results(tmp_path, [_row(250)]), hourly_price=0.9, busy_share=0.5)
    assert cost.per_million_output_tokens == pytest.approx(2.0)


@pytest.mark.parametrize(("price", "share"), [(0, 1), (1, 0), (1, 1.5)])
def test_impossible_pricing_is_rejected(tmp_path, price, share):
    with pytest.raises(CostError):
        costs(_results(tmp_path, [_row(1)]), price, share)


def test_missing_rows_are_rejected(tmp_path):
    path = tmp_path / "x.json"
    path.write_text("{}", encoding="utf-8")
    with pytest.raises(CostError):
        costs(path, 1)
