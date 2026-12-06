"""Cost-versus-accuracy plots for the memory benchmark."""

from pathlib import Path

from .scaffolds import CATEGORIES


def pareto_indexes(rows: list[dict]) -> list[int]:
    """Indexes of points no other point weakly dominates on cost and accuracy.

    Lower cost and higher accuracy is better. A tie on both axes keeps the
    earlier row.
    """
    chosen: list[int] = []
    for index, row in enumerate(rows):
        cost = float(row["total_cost_usd"])
        accuracy = float(row["accuracy"])
        dominated = False
        for other_index, other in enumerate(rows):
            if other_index == index:
                continue
            other_cost = float(other["total_cost_usd"])
            other_accuracy = float(other["accuracy"])
            if other_cost <= cost and other_accuracy >= accuracy and (
                other_cost < cost or other_accuracy > accuracy
            ):
                dominated = True
                break
        if not dominated:
            chosen.append(index)
    return chosen


def _row_label(row: dict) -> str:
    writer = row.get("writer_model") or ""
    if row["strategy"] == "facts_memory" and writer:
        return f"facts_memory ({writer})"
    return str(row["strategy"])


def _numeric(value) -> float:
    if value is None or value == "":
        return float("nan")
    return float(value)


def plot_frontier(rows: list[dict], path: Path) -> None:
    """Scatter logical cost against accuracy and draw the Pareto frontier."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    if not rows:
        raise ValueError("frontier plot needs at least one result row")
    readers = list(dict.fromkeys(row["reader_model"] for row in rows))
    colors = plt.cm.tab10.colors
    figure, axis = plt.subplots(figsize=(8, 5))
    for index, reader in enumerate(readers):
        subset = [row for row in rows if row["reader_model"] == reader]
        axis.scatter(
            [float(row["total_cost_usd"]) for row in subset],
            [float(row["accuracy"]) for row in subset],
            label=reader,
            color=colors[index % len(colors)],
            s=40,
        )
        for row in subset:
            axis.annotate(
                _row_label(row),
                (float(row["total_cost_usd"]), float(row["accuracy"])),
                textcoords="offset points",
                xytext=(4, 4),
                fontsize=7,
            )
    frontier = [rows[index] for index in pareto_indexes(rows)]
    frontier.sort(key=lambda row: (float(row["total_cost_usd"]), -float(row["accuracy"])))
    axis.plot(
        [float(row["total_cost_usd"]) for row in frontier],
        [float(row["accuracy"]) for row in frontier],
        color="black",
        linewidth=1,
        label="Pareto frontier",
    )
    axis.set_xlabel("Total logical cost (USD)")
    axis.set_ylabel("Accuracy")
    axis.set_title("Memory benchmark cost vs accuracy")
    axis.set_ylim(-0.05, 1.05)
    axis.legend()
    figure.tight_layout()
    path.parent.mkdir(parents=True, exist_ok=True)
    figure.savefig(path, dpi=120)
    plt.close(figure)


def plot_heatmap(rows: list[dict], path: Path) -> None:
    """Per-category accuracy, with one panel per reader model."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np

    if not rows:
        raise ValueError("heatmap needs at least one result row")
    readers = list(dict.fromkeys(row["reader_model"] for row in rows))
    figure, axes = plt.subplots(
        1,
        len(readers),
        figsize=(4 + 2.2 * len(CATEGORIES), 1.2 + 0.45 * max(len(rows), 1)),
        squeeze=False,
    )
    for axis, reader in zip(axes[0], readers):
        subset = [row for row in rows if row["reader_model"] == reader]
        labels = [_row_label(row) for row in subset]
        grid = np.array(
            [[_numeric(row.get(f"accuracy_{category}")) for category in CATEGORIES] for row in subset],
            dtype=float,
        )
        image = axis.imshow(grid, vmin=0, vmax=1, aspect="auto", cmap="viridis")
        axis.set_xticks(range(len(CATEGORIES)), list(CATEGORIES), rotation=45, ha="right")
        axis.set_yticks(range(len(labels)), labels)
        axis.set_title(reader)
        figure.colorbar(image, ax=axis, fraction=0.046, pad=0.04)
    figure.suptitle("Accuracy by question category")
    figure.tight_layout()
    path.parent.mkdir(parents=True, exist_ok=True)
    figure.savefig(path, dpi=120)
    plt.close(figure)
