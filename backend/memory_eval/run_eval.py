"""CLI for one memory-benchmark cell. The model matrix lives in the experiment runner."""

import argparse
import os
from pathlib import Path

from .generate_dataset import DATA_DIR
from .harness import RESULTS_DIR, fix_seeds, load_conversations, run_cell, write_results
from .judge import load_rubric
from .pricing import load_prices
from .strategies import STRATEGY_NAMES


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run one NutriGuide memory-benchmark cell.")
    parser.add_argument("--strategy", choices=STRATEGY_NAMES, required=True)
    parser.add_argument("--reader", default=None, help="Reader model. Defaults to READER_MODEL.")
    parser.add_argument("--writer", default=None, help="Writer model for facts_memory. Defaults to WRITER_MODEL.")
    parser.add_argument("--judge", default=None, help="Judge model. Defaults to JUDGE_MODEL.")
    parser.add_argument("--limit", type=int, default=None, help="Score at most N questions.")
    parser.add_argument("--dry-run", action="store_true", help="Print the plan and do not call a model.")
    parser.add_argument("--data-dir", type=Path, default=DATA_DIR)
    parser.add_argument("--results-dir", type=Path, default=RESULTS_DIR)
    parser.add_argument("--seed", type=int, default=0)
    return parser.parse_args(argv)


def _question_count(conversations: list[dict], limit: int | None) -> int:
    total = sum(len(conversation["questions"]) for conversation in conversations)
    if limit is None:
        return total
    return min(total, limit)


def main(argv: list[str] | None = None) -> int:
    """Run one cell, or print what it would score."""
    args = parse_args(argv)
    if args.limit is not None and args.limit < 1:
        raise SystemExit("--limit must be at least 1")
    fix_seeds(args.seed)
    conversations = load_conversations(args.data_dir)
    reader = (args.reader or os.getenv("READER_MODEL", "")).strip()
    writer = (args.writer or os.getenv("WRITER_MODEL", "")).strip()
    judge = (args.judge or os.getenv("JUDGE_MODEL", "")).strip()
    planned = _question_count(conversations, args.limit)
    if args.dry_run:
        print(
            f"strategy={args.strategy} reader={reader or 'UNSET'} "
            f"writer={writer or 'UNSET'} judge={judge or 'UNSET'} "
            f"conversations={len(conversations)} questions={planned}"
        )
        return 0
    if not reader or not judge:
        raise SystemExit("READER_MODEL and JUDGE_MODEL are required")
    if args.strategy == "facts_memory" and not writer:
        raise SystemExit("WRITER_MODEL is required for facts_memory")
    from .llm import eval_client_from_env

    client = eval_client_from_env(cache_dir=Path(__file__).resolve().parent / ".cache")
    cell = run_cell(
        strategy_name=args.strategy,
        reader_model=reader,
        writer_model=writer or None,
        conversations=conversations,
        client=client,
        judge_model=judge,
        prices=load_prices(),
        rubric=load_rubric(),
        limit=args.limit,
    )
    summary_path, json_paths = write_results([cell], args.results_dir)
    print(f"wrote {json_paths[0]}")
    print(f"wrote {summary_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
