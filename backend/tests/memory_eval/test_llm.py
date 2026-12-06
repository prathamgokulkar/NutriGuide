"""Cache, budget, and price-table tests. No network calls."""

from pathlib import Path

import pytest

from memory_eval.llm import Budget, BudgetExceeded, Completion, EvalClient, cache_key
from memory_eval.pricing import ModelPrice, PriceTable, PricingError, load_prices


def _price_table() -> PriceTable:
    return PriceTable(
        {
            "m": ModelPrice(
                input_per_million=1.0,
                cached_input_per_million=0.1,
                output_per_million=2.0,
            )
        }
    )


def test_cost_splits_cached_input_from_uncached_input():
    cost = _price_table().cost("m", input_tokens=1000, output_tokens=500, cached_tokens=400)
    assert cost == pytest.approx((600 * 1.0 + 400 * 0.1 + 500 * 2.0) / 1_000_000)


def test_missing_model_price_fails_closed():
    with pytest.raises(PricingError):
        _price_table().assert_priced("missing-model")


def test_load_prices_reads_yaml(tmp_path: Path):
    path = tmp_path / "pricing.yaml"
    path.write_text(
        """
models:
  demo:
    input_per_million: 3
    cached_input_per_million: 1
    output_per_million: 4
""".strip(),
        encoding="utf-8",
    )
    table = load_prices(path)
    assert table.cost("demo", 1_000_000, 0, 0) == pytest.approx(3.0)


def test_cache_key_changes_when_tools_change():
    messages = [{"role": "user", "content": "hello"}]
    plain = cache_key("m", messages, None)
    with_tools = cache_key("m", messages, [{"type": "function"}])
    assert plain != with_tools
    assert plain == cache_key("m", messages, None)


def test_disk_cache_replays_tokens_without_charging(tmp_path: Path):
    calls = []

    def transport(*, model, messages, tools, temperature, seed):
        calls.append(messages[-1]["content"])
        return Completion(
            text="1800",
            input_tokens=1000,
            output_tokens=500,
            cached_tokens=400,
            latency_ms=1.0,
        )

    budget = Budget(max_usd=1.0)
    client = EvalClient(
        transport=transport,
        pricer=_price_table(),
        cache_dir=tmp_path,
        budget=budget,
    )
    messages = [{"role": "user", "content": "goal?"}]
    first = client.complete(model="m", messages=messages)
    spent_after_first = budget.spent
    second = client.complete(model="m", messages=messages)

    assert calls == ["goal?"]
    assert first.cache_hit is False
    assert second.cache_hit is True
    assert second.input_tokens == 1000
    assert second.cached_tokens == 400
    assert second.output_tokens == 500
    assert budget.spent == spent_after_first
    assert spent_after_first > 0


def test_budget_blocks_a_new_prompt_after_the_cap(tmp_path: Path):
    calls = []

    def transport(*, model, messages, tools, temperature, seed):
        calls.append(messages[-1]["content"])
        return Completion(text="x", input_tokens=1_000_000, output_tokens=1, cached_tokens=0)

    client = EvalClient(
        transport=transport,
        pricer=_price_table(),
        cache_dir=tmp_path,
        budget=Budget(max_usd=0.5),
    )
    with pytest.raises(BudgetExceeded):
        client.complete(model="m", messages=[{"role": "user", "content": "one"}])
    with pytest.raises(BudgetExceeded):
        client.complete(model="m", messages=[{"role": "user", "content": "two"}])
    assert calls == ["one"]
