"""Strategy by reader matrix, including the facts-memory ceiling cells.

A real run spends money. ``--dry-run`` only prints the cells. Accuracy and
cost in the README come from ``results/summary.csv`` after a run, never from
this module's defaults.
"""

import argparse
import os
from pathlib import Path

from .generate_dataset import DATA_DIR
from .harness import RESULTS_DIR, fix_seeds, load_conversations, run_cell, write_results
from .judge import load_rubric
from .pricing import load_prices

NON_FACT_STRATEGIES = ("full_context", "bm25", "vector", "agentic_search")


def matrix_cells(weak_model: str, strong_model: str) -> list[tuple[str, str | None, str]]:
    """Strategies crossed with readers, plus facts written by each model.

    Non-fact strategies do not call a writer. ``facts_memory`` is run for
    every writer/reader pair so a strong reader cannot be credited for facts
    a weak writer dropped.
    """
    cells: list[tuple[str, str | None, str]] = []
    for strategy in NON_FACT_STRATEGIES:
        for reader in (weak_model, strong_model):
            cells.append((strategy, None, reader))
    for writer in (weak_model, strong_model):
        for reader in (weak_model, strong_model):
            cells.append(("facts_memory", writer, reader))
    return cells


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the NutriGuide memory-benchmark matrix.")
    parser.add_argument("--dry-run", action="store_true", help="Print the matrix and do not call a model.")
    parser.add_argument("--limit", type=int, default=None, help="Score at most N questions in each cell.")
    parser.add_argument("--weak-model", default=None)
    parser.add_argument("--strong-model", default=None)
    parser.add_argument("--judge", default=None)
    parser.add_argument("--data-dir", type=Path, default=DATA_DIR)
    parser.add_argument("--results-dir", type=Path, default=RESULTS_DIR)
    parser.add_argument("--seed", type=int, default=0)
    return parser.parse_args(argv)


def _question_count(conversations: list[dict], limit: int | None) -> int:
    total = sum(len(conversation["questions"]) for conversation in conversations)
    if limit is None:
        return total
    return min(total, max(limit, 0))


def main(argv: list[str] | None = None) -> int:
    """Run every matrix cell, then write the summary and plots."""
    args = parse_args(argv)
    if args.limit is not None and args.limit < 1:
        raise SystemExit("--limit must be at least 1")
    weak = (args.weak_model or os.getenv("WEAK_MODEL", "")).strip()
    strong = (args.strong_model or os.getenv("STRONG_MODEL", "")).strip()
    judge = (args.judge or os.getenv("JUDGE_MODEL", "")).strip()
    if not weak or not strong:
        raise SystemExit("WEAK_MODEL and STRONG_MODEL are required")
    fix_seeds(args.seed)
    conversations = load_conversations(args.data_dir)
    cells = matrix_cells(weak, strong)
    planned = _question_count(conversations, args.limit)
    if args.dry_run:
        print(
            f"conversations={len(conversations)} questions_per_cell={planned} "
            f"cells={len(cells)} judge={judge or 'UNSET'}"
        )
        for strategy, writer, reader in cells:
            print(f"strategy={strategy} writer={writer or 'none'} reader={reader}")
        return 0
    if not conversations:
        raise SystemExit("No conversation JSON in the data directory. Generate and review it first.")
    if not judge:
        raise SystemExit("JUDGE_MODEL is required")
    from .llm import eval_client_from_env
    from .plot import plot_frontier, plot_heatmap
    from .strategies import default_chroma_path

    client = eval_client_from_env(cache_dir=Path(__file__).resolve().parent / ".cache")
    prices = load_prices()
    rubric = load_rubric()
    chroma_path = default_chroma_path()
    results: list[dict] = []
    for strategy, writer, reader in cells:
        results.append(
            run_cell(
                strategy_name=strategy,
                reader_model=reader,
                writer_model=writer,
                conversations=conversations,
                client=client,
                judge_model=judge,
                prices=prices,
                rubric=rubric,
                limit=args.limit,
                chroma_path=chroma_path,
            )
        )
    summary_path, _json_paths = write_results(results, args.results_dir)
    rows = [cell["summary"] for cell in results]
    plot_frontier(rows, args.results_dir / "frontier.png")
    plot_heatmap(rows, args.results_dir / "category_heatmap.png")
    print(f"wrote {summary_path}")
    print(f"wrote {args.results_dir / 'frontier.png'}")
    print(f"wrote {args.results_dir / 'category_heatmap.png'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
