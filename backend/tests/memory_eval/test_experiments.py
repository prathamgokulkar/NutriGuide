"""Matrix shape and plot files. Fixture points are not benchmark results."""

from memory_eval.experiments import main, matrix_cells
from memory_eval.plot import pareto_indexes, plot_frontier, plot_heatmap
from memory_eval.scaffolds import CATEGORIES


def test_matrix_crosses_readers_and_fact_writers():
    cells = matrix_cells("weak-model", "strong-model")
    assert len(cells) == 12
    facts = [cell for cell in cells if cell[0] == "facts_memory"]
    assert len(facts) == 4
    assert {cell[1] for cell in facts} == {"weak-model", "strong-model"}
    assert {cell[2] for cell in facts} == {"weak-model", "strong-model"}
    assert all(cell[1] is None for cell in cells if cell[0] != "facts_memory")


def test_pareto_drops_a_dominated_point():
    rows = [
        {"total_cost_usd": 1, "accuracy": 0.5},
        {"total_cost_usd": 2, "accuracy": 0.9},
        {"total_cost_usd": 3, "accuracy": 0.8},
    ]
    assert pareto_indexes(rows) == [0, 1]


def _fixture_rows() -> list[dict]:
    """Plot inputs for the file writer. These numbers are not an evaluation."""
    rows = []
    samples = [
        ("full_context", "", "weak-model", 1.0, 0.4),
        ("bm25", "", "strong-model", 0.4, 0.7),
        ("facts_memory", "weak-model", "strong-model", 0.8, 0.6),
    ]
    for strategy, writer, reader, cost, accuracy in samples:
        row = {
            "strategy": strategy,
            "writer_model": writer,
            "reader_model": reader,
            "total_cost_usd": cost,
            "accuracy": accuracy,
        }
        for category in CATEGORIES:
            row[f"accuracy_{category}"] = accuracy
        rows.append(row)
    return rows


def test_plot_functions_write_pngs(tmp_path):
    rows = _fixture_rows()
    frontier = tmp_path / "frontier.png"
    heatmap = tmp_path / "category_heatmap.png"
    plot_frontier(rows, frontier)
    plot_heatmap(rows, heatmap)
    assert frontier.stat().st_size > 1000
    assert heatmap.stat().st_size > 1000


def test_experiment_dry_run_prints_twelve_cells_without_a_model(capsys):
    assert main(["--dry-run", "--weak-model", "weak-model", "--strong-model", "strong-model"]) == 0
    output = capsys.readouterr().out
    assert "cells=12" in output
    assert output.count("strategy=facts_memory") == 4
    assert "strategy=full_context" in output
    assert "strategy=agentic_search" in output
    assert "questions_per_cell=0" in output
