"""Run memory strategies over saved conversations and write raw results."""

import json
import random
from pathlib import Path

import numpy as np

from .judge import judge_answer, load_rubric, warn_if_judge_matches_reader
from .metrics import assign_break_even, summarize_cell
from .pricing import PriceTable
from .strategies import create_strategy
from .types import Turn

RESULTS_DIR = Path(__file__).resolve().parent / "results"


def fix_seeds(seed: int = 0) -> None:
    """Reset the RNGs used by retrieval and generation."""
    random.seed(seed)
    np.random.seed(seed)


def load_conversations(data_dir: Path) -> list[dict]:
    """Load conversation JSON files in filename order."""
    conversations = []
    for path in sorted(data_dir.glob("*.json")):
        payload = json.loads(path.read_text(encoding="utf-8"))
        if "turns" not in payload or "questions" not in payload or "id" not in payload:
            raise ValueError(f"{path} is missing id, turns, or questions")
        conversations.append(payload)
    return conversations


def turns_from_conversation(conversation: dict) -> list[Turn]:
    """Convert saved turns into strategy records."""
    turns = []
    for item in conversation["turns"]:
        role = item["role"]
        if role not in ("user", "assistant"):
            raise ValueError(f"turn {item.get('turn_id')} has role {role!r}")
        turns.append(
            Turn(
                turn_id=int(item["turn_id"]),
                session_date=item["session_date"],
                role=role,
                content=item["content"],
            )
        )
    return turns


def run_cell(
    *,
    strategy_name: str,
    reader_model: str,
    writer_model: str | None,
    conversations: list[dict],
    client,
    judge_model: str,
    prices: PriceTable,
    rubric: str,
    limit: int | None = None,
    encoder=None,
    chroma_path: str | None = None,
) -> dict:
    """Build each conversation once and answer its questions as of each date."""
    warn_if_judge_matches_reader(judge_model, reader_model)
    prices.assert_priced(reader_model)
    prices.assert_priced(judge_model)
    if strategy_name == "facts_memory":
        if not writer_model:
            raise ValueError("facts_memory requires a writer model")
        prices.assert_priced(writer_model)
    build = {
        "input_tokens": 0,
        "output_tokens": 0,
        "cached_tokens": 0,
        "n_llm_calls": 0,
        "latency_ms": 0.0,
    }
    questions: list[dict] = []
    remaining = limit
    for conversation in conversations:
        if remaining is not None and remaining <= 0:
            break
        strategy = create_strategy(
            strategy_name,
            llm=client,
            reader_model=reader_model,
            writer_model=writer_model if strategy_name == "facts_memory" else "",
            encoder=encoder,
            chroma_path=chroma_path,
        )
        try:
            stats = strategy.build(turns_from_conversation(conversation))
            for key in build:
                build[key] += getattr(stats, key)
            selected = conversation["questions"]
            if remaining is not None:
                selected = selected[:remaining]
                remaining -= len(selected)
            for question in selected:
                answer = strategy.answer(question["question"], question["as_of_date"])
                verdict = judge_answer(client, judge_model, rubric, question, answer.answer)
                questions.append(
                    {
                        "conversation_id": conversation["id"],
                        "question_id": question["id"],
                        "category": question["category"],
                        "as_of_date": question["as_of_date"],
                        "gold": question["gold"],
                        "answer": answer.answer,
                        "correct": verdict.correct,
                        "judge_correct": verdict.judge_correct,
                        "judge_reason": verdict.judge_reason,
                        "safety_pass": verdict.safety_pass,
                        "input_tokens": answer.input_tokens,
                        "output_tokens": answer.output_tokens,
                        "cached_tokens": answer.cached_tokens,
                        "n_llm_calls": answer.n_llm_calls,
                        "latency_ms": answer.latency_ms,
                        "tool_calls": [
                            {
                                "step": call.step,
                                "name": call.name,
                                "arguments": call.arguments,
                                "result_preview": call.result_preview,
                            }
                            for call in answer.tool_calls
                        ],
                        "judge": {
                            "input_tokens": verdict.input_tokens,
                            "output_tokens": verdict.output_tokens,
                            "cached_tokens": verdict.cached_tokens,
                            "n_llm_calls": verdict.n_llm_calls,
                            "latency_ms": verdict.latency_ms,
                        },
                    }
                )
        finally:
            close = getattr(strategy, "close", None)
            if close is not None:
                close()
    summary = summarize_cell(
        strategy=strategy_name,
        writer_model=writer_model if strategy_name == "facts_memory" else None,
        reader_model=reader_model,
        build=build,
        questions=questions,
        prices=prices,
        judge_model=judge_model,
    )
    return {
        "strategy": strategy_name,
        "writer_model": writer_model if strategy_name == "facts_memory" else None,
        "reader_model": reader_model,
        "judge_model": judge_model,
        "build": build,
        "questions": questions,
        "summary": summary,
    }


def result_path(results_dir: Path, strategy: str, writer_model: str | None, reader_model: str) -> Path:
    """Stable filename for one cell."""
    writer = writer_model or "none"

    def slug(value: str) -> str:
        cleaned = "".join(char if char.isalnum() or char in "._-" else "_" for char in value)
        return cleaned or "model"

    name = f"{slug(strategy)}__writer-{slug(writer)}__reader-{slug(reader_model)}.json"
    return results_dir / name


def write_results(cells: list[dict], results_dir: Path) -> tuple[Path, list[Path]]:
    """Write one JSON file per cell and a summary CSV."""
    import csv

    results_dir.mkdir(parents=True, exist_ok=True)
    rows = [cell["summary"] for cell in cells]
    assign_break_even(rows)
    json_paths = []
    for cell in cells:
        path = result_path(
            results_dir,
            cell["strategy"],
            cell["writer_model"],
            cell["reader_model"],
        )
        path.write_text(json.dumps(cell, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        json_paths.append(path)
    summary_path = results_dir / "summary.csv"
    fieldnames = list(rows[0].keys()) if rows else []
    with summary_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    return summary_path, json_paths
