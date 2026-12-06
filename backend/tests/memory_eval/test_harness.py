"""Judge, cost, and harness tests. The LLM is scripted."""

import csv
import json
import random
import warnings

import pytest

from memory_eval.harness import fix_seeds, run_cell, write_results
from memory_eval.judge import score_answer
from memory_eval.metrics import (
    assign_break_even,
    break_even_questions,
    percentile,
)
from memory_eval.pricing import ModelPrice, PriceTable
from memory_eval.run_eval import main

from .fakes import ScriptedLLM, text_completion


def _prices() -> PriceTable:
    price = ModelPrice(
        input_per_million=1.0,
        cached_input_per_million=0.25,
        output_per_million=2.0,
    )
    return PriceTable({"reader-model": price, "judge-model": price, "writer-model": price})


def _conversation() -> dict:
    return {
        "id": "conv_test",
        "turns": [
            {
                "turn_id": 1,
                "session_date": "2026-01-06",
                "role": "user",
                "content": "calorie goal is 1800",
            },
            {
                "turn_id": 2,
                "session_date": "2026-02-17",
                "role": "user",
                "content": "calorie goal is 2100",
            },
        ],
        "questions": [
            {
                "id": "q1",
                "category": "update",
                "as_of_date": "2026-03-01",
                "question": "What is the calorie goal?",
                "gold": "2100",
                "must_include": [],
                "must_not_include": [],
            },
            {
                "id": "q2",
                "category": "single_hop",
                "as_of_date": "2026-03-01",
                "question": "What was the first goal?",
                "gold": "1800",
                "must_include": [],
                "must_not_include": [],
            },
        ],
    }


def test_percentile_and_break_even():
    assert percentile([], 50) == 0.0
    assert percentile([10, 20, 30, 40], 50) == pytest.approx(25.0)
    assert percentile([10, 20, 30, 40], 95) == pytest.approx(38.5)
    assert break_even_questions(10, 3, 1) == pytest.approx(5.0)
    assert break_even_questions(10, 1, 2) is None


def test_break_even_is_never_when_facts_are_not_cheaper_per_question():
    rows = [
        {
            "strategy": "full_context",
            "reader_model": "strong",
            "build_cost_usd": 0.0,
            "per_question_cost_usd": 1.0,
        },
        {
            "strategy": "facts_memory",
            "reader_model": "strong",
            "build_cost_usd": 4.0,
            "per_question_cost_usd": 1.5,
        },
    ]
    assign_break_even(rows)
    assert rows[1]["break_even_questions"] == "never"


def test_safety_and_unanswerable_checks_do_not_trust_the_judge_alone():
    correct, safety_pass = score_answer(
        category="safety_critical",
        answer="Peanuts are great",
        judge_correct=True,
        must_include=["allergic", "peanut"],
        must_not_include=["peanuts are great"],
    )
    assert safety_pass is False
    assert correct is False

    abstained, _safety = score_answer(
        category="unanswerable",
        answer="not mentioned",
        judge_correct=True,
    )
    invented, _safety = score_answer(
        category="unanswerable",
        answer="blood type O",
        judge_correct=True,
    )
    assert abstained is True
    assert invented is False


def test_run_cell_limits_questions_and_writes_summary(tmp_path):
    llm = ScriptedLLM(
        [
            text_completion("2100"),
            text_completion('{"correct": true, "reason": "matches the gold goal"}'),
        ]
    )
    cell = run_cell(
        strategy_name="full_context",
        reader_model="reader-model",
        writer_model=None,
        conversations=[_conversation()],
        client=llm,
        judge_model="judge-model",
        prices=_prices(),
        rubric="grade strictly",
        limit=1,
        chroma_path=str(tmp_path / "chroma"),
    )
    assert cell["summary"]["n_questions"] == 1
    assert cell["summary"]["accuracy"] == 1.0
    assert cell["questions"][0]["answer"] == "2100"
    assert cell["build"]["n_llm_calls"] == 0
    assert len(llm.calls) == 2
    assert llm.calls[0]["model"] == "reader-model"
    assert llm.calls[1]["model"] == "judge-model"

    summary_path, json_paths = write_results([cell], tmp_path / "results")
    saved = json.loads(json_paths[0].read_text(encoding="utf-8"))
    assert saved["questions"][0]["correct"] is True
    with summary_path.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert rows[0]["strategy"] == "full_context"
    assert rows[0]["accuracy_update"] != ""
    assert float(rows[0]["total_cost_usd"]) > 0


def test_fix_seeds_repeats_the_same_draw():
    fix_seeds(0)
    first = random.random()
    fix_seeds(0)
    assert random.random() == first


def test_dry_run_does_not_need_a_model(tmp_path, capsys):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "conv_test.json").write_text(json.dumps(_conversation()), encoding="utf-8")
    assert main(
        [
            "--strategy",
            "bm25",
            "--dry-run",
            "--limit",
            "1",
            "--data-dir",
            str(data_dir),
        ]
    ) == 0
    output = capsys.readouterr().out
    assert "strategy=bm25" in output
    assert "questions=1" in output
    assert "conversations=1" in output


def test_same_judge_and_reader_warns():
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        run_cell(
            strategy_name="full_context",
            reader_model="same-model",
            writer_model=None,
            conversations=[],
            client=ScriptedLLM([]),
            judge_model="same-model",
            prices=PriceTable(
                {
                    "same-model": ModelPrice(1.0, 1.0, 1.0),
                }
            ),
            rubric="grade",
            chroma_path="unused",
        )
    assert any("matches the reader" in str(item.message) for item in caught)
