"""Accuracy, latency, and break-even math for one strategy cell."""

from .pricing import PriceTable
from .scaffolds import CATEGORIES


def percentile(values: list[float], percent: float) -> float:
    """Linear percentile. An empty list is 0."""
    if not values:
        return 0.0
    ordered = sorted(float(value) for value in values)
    if len(ordered) == 1:
        return ordered[0]
    rank = (len(ordered) - 1) * (percent / 100.0)
    low = int(rank)
    high = min(low + 1, len(ordered) - 1)
    weight = rank - low
    return ordered[low] * (1.0 - weight) + ordered[high] * weight


def break_even_questions(
    facts_build_cost: float,
    full_context_per_question: float,
    facts_per_question: float,
) -> float | None:
    """Questions until extracted facts cost less than sending the full transcript.

    Returns None when facts are not cheaper per question. The build cost is
    paid once. Per-question costs exclude that build and exclude the judge.
    """
    gap = full_context_per_question - facts_per_question
    if gap <= 0:
        return None
    return facts_build_cost / gap


def category_accuracy(questions: list[dict]) -> dict[str, float | None]:
    """Accuracy by category. A category with no questions is None."""
    totals = {category: [0, 0] for category in CATEGORIES}
    for question in questions:
        category = question["category"]
        if category not in totals:
            continue
        totals[category][1] += 1
        if question["correct"]:
            totals[category][0] += 1
    accuracies: dict[str, float | None] = {}
    for category, (correct, count) in totals.items():
        accuracies[category] = (correct / count) if count else None
    return accuracies


def overall_accuracy(questions: list[dict]) -> float:
    if not questions:
        return 0.0
    correct = sum(1 for question in questions if question["correct"])
    return correct / len(questions)


def token_cost(prices: PriceTable, model: str, record: dict) -> float:
    """Logical USD for one usage record. Zero tokens cost nothing."""
    input_tokens = int(record.get("input_tokens") or 0)
    output_tokens = int(record.get("output_tokens") or 0)
    cached_tokens = int(record.get("cached_tokens") or 0)
    if input_tokens == 0 and output_tokens == 0:
        return 0.0
    return prices.cost(model, input_tokens, output_tokens, cached_tokens)


def summarize_cell(
    *,
    strategy: str,
    writer_model: str | None,
    reader_model: str,
    build: dict,
    questions: list[dict],
    prices: PriceTable,
    judge_model: str,
) -> dict:
    """Aggregate one (strategy, writer, reader) cell across conversations."""
    build_cost = token_cost(prices, writer_model or reader_model, build)
    answer_costs = [token_cost(prices, reader_model, question) for question in questions]
    judge_cost = sum(token_cost(prices, judge_model, question.get("judge") or {}) for question in questions)
    per_question = sum(answer_costs) / len(answer_costs) if answer_costs else 0.0
    accuracies = category_accuracy(questions)
    latencies = [float(question["latency_ms"]) for question in questions]
    row = {
        "strategy": strategy,
        "writer_model": writer_model or "",
        "reader_model": reader_model,
        "n_questions": len(questions),
        "accuracy": overall_accuracy(questions),
        "build_cost_usd": build_cost,
        "per_question_cost_usd": per_question,
        "total_cost_usd": build_cost + sum(answer_costs),
        "judge_cost_usd": judge_cost,
        "latency_p50_ms": percentile(latencies, 50),
        "latency_p95_ms": percentile(latencies, 95),
        "break_even_questions": "",
    }
    for category in CATEGORIES:
        value = accuracies[category]
        row[f"accuracy_{category}"] = "" if value is None else value
    return row


def assign_break_even(rows: list[dict]) -> None:
    """Fill break-even for facts_memory against full_context with the same reader."""
    full_by_reader = {
        row["reader_model"]: row for row in rows if row["strategy"] == "full_context"
    }
    for row in rows:
        if row["strategy"] != "facts_memory":
            row["break_even_questions"] = ""
            continue
        baseline = full_by_reader.get(row["reader_model"])
        if baseline is None:
            row["break_even_questions"] = ""
            continue
        value = break_even_questions(
            float(row["build_cost_usd"]),
            float(baseline["per_question_cost_usd"]),
            float(row["per_question_cost_usd"]),
        )
        row["break_even_questions"] = "never" if value is None else value
