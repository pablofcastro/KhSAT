#!/usr/bin/env python3
"""Plot phase-transition and difficulty figures from KhSAT benchmark CSVs."""

import argparse
import math
import statistics
from collections import defaultdict
from pathlib import Path

from . import analyze_phase


def _load_pyplot():
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    return plt


def _number(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return number


def _row_time(row, time_column):
    for column in (time_column, "time", "total_time"):
        if column and column in row:
            value = _number(row[column])
            if value is not None:
                return value
    return None


def _modal_key(row, modal_ratio_column):
    if not modal_ratio_column:
        return None
    value = _number(row.get(modal_ratio_column))
    if value is None:
        return None
    return round(value, 6)


def split_modal_groups(rows, modal_ratio_column):
    groups = defaultdict(list)
    for row in rows:
        groups[_modal_key(row, modal_ratio_column)].append(row)
    return dict(sorted(groups.items(), key=lambda item: (item[0] is None, item[0])))


def summarize_rows(
    rows,
    world_column="worlds",
    ratio_column="ratio",
    result_column="result",
    time_column="total_time",
):
    buckets = defaultdict(
        lambda: {"sat": 0, "unsat": 0, "total": [], "z3": [], "translation": []}
    )
    for row in rows:
        world = _number(row.get(world_column))
        ratio = _number(row.get(ratio_column))
        if world is None or ratio is None:
            continue
        result = str(row.get(result_column, "")).strip().upper().rstrip(".")
        bucket = buckets[(world, ratio)]
        if result == "SAT":
            bucket["sat"] += 1
        elif result == "UNSAT":
            bucket["unsat"] += 1
        time_value = _row_time(row, time_column)
        if time_value is not None and time_value >= 0:
            bucket["total"].append(time_value)
        z3_value = _number(row.get("z3_time"))
        if z3_value is not None and z3_value >= 0:
            bucket["z3"].append(z3_value)
        translation_value = _number(row.get("translation_time"))
        if translation_value is not None and translation_value >= 0:
            bucket["translation"].append(translation_value)

    summary = defaultdict(dict)
    for (world, ratio), bucket in buckets.items():
        decided = bucket["sat"] + bucket["unsat"]
        if decided == 0:
            continue
        summary[world][ratio] = {
            "ratio": ratio,
            "sat": bucket["sat"],
            "unsat": bucket["unsat"],
            "decided": decided,
            "p_sat": bucket["sat"] / decided,
            "median_total": (
                statistics.median(bucket["total"]) if bucket["total"] else None
            ),
            "median_z3": (
                statistics.median(bucket["z3"]) if bucket["z3"] else None
            ),
            "median_translation": (
                statistics.median(bucket["translation"])
                if bucket["translation"]
                else None
            ),
        }
    return {world: dict(sorted(values.items())) for world, values in sorted(summary.items())}


def _save_figure(plt, fig, output_base, formats):
    paths = []
    for extension in formats:
        path = Path(f"{output_base}.{extension}")
        fig.savefig(path, bbox_inches="tight", dpi=160)
        paths.append(path)
    plt.close(fig)
    return paths


def plot_phase_curves(plt, summary, output_base, formats, title="Phase transition"):
    worlds = sorted(summary)
    if not worlds:
        return []
    ncols = min(3, len(worlds))
    nrows = math.ceil(len(worlds) / ncols)
    fig, axes = plt.subplots(
        nrows, ncols, figsize=(5.5 * ncols, 4.4 * nrows), squeeze=False
    )
    flat_axes = axes.ravel()
    for index, world in enumerate(worlds):
        ax = flat_axes[index]
        points = list(summary[world].values())
        ratios = [point["ratio"] for point in points]
        probabilities = [point["p_sat"] for point in points]
        ax.plot(ratios, probabilities, marker="o", linewidth=1.8, color="tab:blue")
        ax.axhline(0.5, color="black", linestyle="--", linewidth=1, alpha=0.7)
        critical = analyze_phase.interpolate_threshold(
            list(zip(ratios, probabilities))
        )
        if critical is not None:
            ax.axvline(
                critical, color="tab:red", linestyle=":", linewidth=1.6,
                label=f"critical={critical:.2f}",
            )
            ax.legend(loc="best", fontsize=8)
        ax.set_title(f"W = {world:.0f}")
        ax.set_xlabel("Propositional ratio (m/n)")
        ax.set_ylabel("P(SAT)")
        ax.set_ylim(-0.05, 1.05)
        ax.grid(True, alpha=0.3)
    for ax in flat_axes[len(worlds):]:
        ax.set_visible(False)
    fig.suptitle(title, fontsize=14)
    fig.tight_layout()
    return _save_figure(plt, fig, output_base, formats)


def plot_critical_ratio(plt, summary, output_base, formats, title="Critical ratio"):
    points = []
    for world in sorted(summary):
        points_for_world = list(summary[world].values())
        ratios = [point["ratio"] for point in points_for_world]
        probabilities = [point["p_sat"] for point in points_for_world]
        critical = analyze_phase.interpolate_threshold(
            list(zip(ratios, probabilities))
        )
        if critical is not None:
            points.append((world, critical))
    if not points:
        return []

    fig, ax = plt.subplots(figsize=(7.5, 5))
    xs = [point[0] for point in points]
    ys = [point[1] for point in points]
    ax.scatter(xs, ys, s=70, color="tab:red", edgecolor="black", zorder=3)
    if len(points) >= 2:
        slope, intercept, r_squared = analyze_phase.linear_regression(xs, ys)
        line_x = [min(xs), max(xs)]
        line_y = [slope * x + intercept for x in line_x]
        ax.plot(
            line_x,
            line_y,
            linestyle="--",
            color="tab:blue",
            linewidth=1.8,
            label=f"r = {slope:.5f} * W + {intercept:.3f} (R²={r_squared:.3f})",
        )
        ax.legend(loc="best")
    ax.set_xlabel("Worlds (W)")
    ax.set_ylabel("Critical ratio (P(SAT)=0.5)")
    ax.set_title(title)
    ax.grid(True, linestyle=":", alpha=0.5)
    fig.tight_layout()
    return _save_figure(plt, fig, output_base, formats)


def plot_runtime_curves(plt, summary, output_base, formats, title="Difficulty"):
    worlds = sorted(summary)
    if not worlds:
        return []
    ncols = min(3, len(worlds))
    nrows = math.ceil(len(worlds) / ncols)
    fig, axes = plt.subplots(
        nrows, ncols, figsize=(5.5 * ncols, 4.4 * nrows), squeeze=False
    )
    flat_axes = axes.ravel()
    for index, world in enumerate(worlds):
        ax = flat_axes[index]
        points = list(summary[world].values())
        series = [
            ("total", "median_total", "tab:blue", "total"),
            ("z3", "median_z3", "tab:orange", "Z3"),
            ("translation", "median_translation", "tab:green", "translation"),
        ]
        plotted = False
        for name, key, color, label in series:
            pairs = [
                (point["ratio"], point[key])
                for point in points
                if point[key] is not None and point[key] > 0
            ]
            if not pairs:
                continue
            ax.plot(
                [pair[0] for pair in pairs],
                [pair[1] for pair in pairs],
                marker="o",
                linewidth=1.6,
                color=color,
                label=label,
            )
            plotted = True
            if name == "total":
                peak = max(pairs, key=lambda pair: pair[1])
                ax.axvline(peak[0], color=color, linestyle=":", alpha=0.5)
        if plotted:
            ax.set_yscale("log")
            ax.legend(loc="best", fontsize=8)
        ax.set_title(f"W = {world:.0f}")
        ax.set_xlabel("Propositional ratio (m/n)")
        ax.set_ylabel("Median time (s)")
        ax.grid(True, alpha=0.3)
    for ax in flat_axes[len(worlds):]:
        ax.set_visible(False)
    fig.suptitle(title, fontsize=14)
    fig.tight_layout()
    return _save_figure(plt, fig, output_base, formats)


def plot_heatmap(
    plt, summary, output_base, formats, value_key, label, title="Heatmap",
    log_scale=False, vmin=None, vmax=None,
):
    points = []
    for world in sorted(summary):
        for point in summary[world].values():
            value = point[value_key]
            if value is None:
                continue
            if log_scale and value <= 0:
                continue
            points.append((point["ratio"], world, value))
    if not points:
        return []

    ratios = sorted({point[0] for point in points})
    worlds = sorted({point[1] for point in points})
    fig, ax = plt.subplots(figsize=(9, 5.5))
    x_values = [point[0] for point in points]
    y_values = [point[1] for point in points]
    color_values = [point[2] for point in points]
    if log_scale:
        from matplotlib.colors import LogNorm

        norm = LogNorm(
            vmin=vmin if vmin is not None else min(color_values),
            vmax=vmax if vmax is not None else max(color_values),
        )
        scatter = ax.scatter(
            x_values, y_values, c=color_values, marker="s", s=180,
            cmap="viridis", norm=norm, edgecolors="white", linewidth=0.4,
        )
    else:
        scatter = ax.scatter(
            x_values, y_values, c=color_values, marker="s", s=180,
            cmap="RdYlGn_r" if vmin is None else "viridis",
            vmin=vmin, vmax=vmax, edgecolors="white", linewidth=0.4,
        )
    colorbar = fig.colorbar(scatter, ax=ax)
    colorbar.set_label(label)
    ax.set_xticks(ratios)
    ax.set_yticks(worlds)
    ax.set_xlabel("Propositional ratio (m/n)")
    ax.set_ylabel("Worlds (W)")
    ax.set_title(title)
    fig.tight_layout()
    return _save_figure(plt, fig, output_base, formats)


def plot_group(
    rows,
    output_dir,
    formats,
    time_column="total_time",
    stem="phase",
    world_column="worlds",
    ratio_column="ratio",
    result_column="result",
):
    plt = _load_pyplot()
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    summary = summarize_rows(
        rows,
        world_column=world_column,
        ratio_column=ratio_column,
        result_column=result_column,
        time_column=time_column,
    )
    if not summary:
        return []
    paths = []
    paths.extend(
        plot_phase_curves(
            plt, summary, output_dir / f"{stem}_curves", formats,
            title="S5 phase transition",
        )
    )
    paths.extend(
        plot_critical_ratio(
            plt, summary, output_dir / f"{stem}_critical_ratio", formats,
            title="Critical propositional ratio vs worlds",
        )
    )
    paths.extend(
        plot_runtime_curves(
            plt, summary, output_dir / f"{stem}_runtime", formats,
            title="Median runtime vs propositional ratio",
        )
    )
    paths.extend(
        plot_heatmap(
            plt, summary, output_dir / f"{stem}_phase_heatmap", formats,
            value_key="p_sat", label="P(SAT)", title="Phase diagram",
            vmin=0, vmax=1,
        )
    )
    paths.extend(
        plot_heatmap(
            plt, summary, output_dir / f"{stem}_runtime_heatmap", formats,
            value_key="median_total", label="Median total time (s)",
            title="Runtime diagram", log_scale=True,
        )
    )
    return paths


def plot_all(
    inputs,
    output_dir,
    formats=("png", "svg"),
    time_column="total_time",
    world_column="worlds",
    ratio_column="ratio",
    result_column="result",
    modal_ratio_column="modal_ratio",
):
    rows = analyze_phase.load_rows(inputs)
    if not rows:
        raise ValueError("No benchmark rows found")
    normalized_formats = tuple(
        item.strip().lower().lstrip(".") for item in formats if item.strip()
    )
    groups = split_modal_groups(rows, modal_ratio_column)
    output_dir = Path(output_dir)
    all_paths = []
    for modal_value, group_rows in groups.items():
        stem = "phase"
        if len(groups) > 1:
            stem = f"phase_modal_{modal_value:.3f}" if modal_value is not None else "phase_modal_unknown"
        all_paths.extend(
            plot_group(
                group_rows,
                output_dir,
                normalized_formats,
                time_column=time_column,
                stem=stem,
                world_column=world_column,
                ratio_column=ratio_column,
                result_column=result_column,
            )
        )
    return all_paths


def parse_arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", nargs="+", type=Path, help="CSV files or folders")
    parser.add_argument(
        "--output-dir", type=Path, default=Path("results/figures/phase_transition")
    )
    parser.add_argument("--formats", default="png,svg")
    parser.add_argument("--time-column", default="total_time")
    parser.add_argument("--world-column", default="worlds")
    parser.add_argument("--ratio-column", default="ratio")
    parser.add_argument("--result-column", default="result")
    parser.add_argument("--modal-ratio-column", default="modal_ratio")
    return parser.parse_args()


def main():
    args = parse_arguments()
    try:
        paths = plot_all(
            args.inputs,
            args.output_dir,
            formats=args.formats.split(","),
            time_column=args.time_column,
            world_column=args.world_column,
            ratio_column=args.ratio_column,
            result_column=args.result_column,
            modal_ratio_column=args.modal_ratio_column,
        )
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc
    if not paths:
        raise SystemExit("No plottable rows found")
    for path in paths:
        print(path)


if __name__ == "__main__":
    main()
