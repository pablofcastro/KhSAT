#!/usr/bin/env python3
"""Estimate SAT critical ratios per world count and fit ratio = a * worlds + b."""

import argparse
import csv
import math
import statistics
from collections import defaultdict
from pathlib import Path


def interpolate_threshold(points, target=0.5):
    points = sorted(points)
    for ratio, probability in points:
        if math.isclose(probability, target):
            return ratio
    for (left_ratio, left_prob), (right_ratio, right_prob) in zip(points, points[1:]):
        if left_prob == right_prob:
            continue
        if (left_prob - target) * (right_prob - target) < 0:
            weight = (target - left_prob) / (right_prob - left_prob)
            return left_ratio + weight * (right_ratio - left_ratio)
    return None


def linear_regression(xs, ys):
    if len(xs) != len(ys):
        raise ValueError("xs and ys must have the same length")
    if len(xs) < 2:
        raise ValueError("At least two points are required for linear regression")

    mean_x = statistics.fmean(xs)
    mean_y = statistics.fmean(ys)
    variance_x = sum((x - mean_x) ** 2 for x in xs)
    if variance_x == 0:
        raise ValueError("Cannot fit a line when all x values are equal")

    covariance = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys))
    slope = covariance / variance_x
    intercept = mean_y - slope * mean_x
    total_variance = sum((y - mean_y) ** 2 for y in ys)
    residual = sum((y - (slope * x + intercept)) ** 2 for x, y in zip(xs, ys))
    r_squared = 1.0 if total_variance == 0 else 1.0 - residual / total_variance
    return slope, intercept, r_squared


def _row_time(row, time_column):
    columns = []
    if time_column:
        columns.append(time_column)
    if "time" not in columns:
        columns.append("time")
    for column in columns:
        if column not in row:
            continue
        try:
            return float(row[column])
        except (TypeError, ValueError):
            continue
    return None


def analyze_rows(
    rows,
    world_column="worlds",
    ratio_column="ratio",
    result_column="result",
    time_column="total_time",
    modal_ratio_column=None,
):
    grouped = defaultdict(list)
    for row in rows:
        try:
            world = float(row[world_column])
            ratio = float(row[ratio_column])
        except (KeyError, TypeError, ValueError):
            continue
        result = str(row.get(result_column, "")).strip().upper().rstrip(".")
        if result not in ("SAT", "UNSAT"):
            continue
        key = world
        if modal_ratio_column:
            try:
                key = (world, float(row[modal_ratio_column]))
            except (KeyError, TypeError, ValueError):
                continue
        time_value = _row_time(row, time_column)
        grouped[key].append((ratio, result, time_value))

    summaries = []
    for key, entries in sorted(grouped.items()):
        if modal_ratio_column:
            world, modal_ratio = key
        else:
            world = key
            modal_ratio = None
        by_ratio = defaultdict(list)
        for ratio, result, time_value in entries:
            by_ratio[ratio].append((result, time_value))

        phase_points = []
        time_points = defaultdict(list)
        for ratio, results in sorted(by_ratio.items()):
            sat_count = sum(result == "SAT" for result, _ in results)
            phase_points.append((ratio, sat_count / len(results)))
            for _, time_value in results:
                if time_value is not None and time_value >= 0:
                    time_points[ratio].append(time_value)

        peak_ratio = None
        peak_time = None
        if time_points:
            medians = {
                ratio: statistics.median(values)
                for ratio, values in time_points.items()
            }
            peak_ratio = max(medians, key=medians.get)
            peak_time = medians[peak_ratio]

        summary = {
            "worlds": world,
            "observations": len(entries),
            "sat": sum(result == "SAT" for _, result, _ in entries),
            "unsat": sum(result == "UNSAT" for _, result, _ in entries),
            "critical_ratio": interpolate_threshold(phase_points),
            "peak_ratio": peak_ratio,
            "peak_time": peak_time,
        }
        if modal_ratio_column:
            summary["modal_ratio"] = modal_ratio
        summaries.append(summary)
    return summaries


def load_rows(paths):
    rows = []
    for path in paths:
        path = Path(path)
        files = [path] if path.is_file() else sorted(path.glob("*.csv"))
        for file_path in files:
            with file_path.open(newline="", encoding="utf-8") as csv_file:
                rows.extend(csv.DictReader(csv_file))
    return rows


def parse_arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", nargs="+", type=Path, help="CSV files or folders")
    parser.add_argument("--world-column", default="worlds")
    parser.add_argument("--ratio-column", default="ratio")
    parser.add_argument("--result-column", default="result")
    parser.add_argument("--time-column", default="total_time")
    parser.add_argument(
        "--modal-ratio-column",
        help="Optional column used to analyze each modal ratio separately",
    )
    parser.add_argument("--output-summary", type=Path)
    return parser.parse_args()


def main():
    args = parse_arguments()
    rows = load_rows(args.inputs)
    summaries = analyze_rows(
        rows,
        world_column=args.world_column,
        ratio_column=args.ratio_column,
        result_column=args.result_column,
        time_column=args.time_column,
        modal_ratio_column=args.modal_ratio_column,
    )
    if not summaries:
        raise SystemExit("No SAT/UNSAT rows found in the selected CSV files")

    modal_header = f" {'modal_ratio':>12}" if args.modal_ratio_column else ""
    print(
        f"{'worlds':>10}{modal_header} {'obs':>6} {'critical_ratio':>15} "
        f"{'peak_ratio':>12} {'peak_time':>12}"
    )
    for summary in summaries:
        critical = summary["critical_ratio"]
        peak_ratio = summary["peak_ratio"]
        peak_time = summary["peak_time"]
        modal_value = (
            f" {summary['modal_ratio']:>12.3f}"
            if args.modal_ratio_column
            else ""
        )
        print(
            f"{summary['worlds']:>10.0f}{modal_value} {summary['observations']:>6} "
            f"{(f'{critical:.4f}' if critical is not None else '-'):>15} "
            f"{(f'{peak_ratio:.4f}' if peak_ratio is not None else '-'):>12} "
            f"{(f'{peak_time:.6f}' if peak_time is not None else '-'):>12}"
        )

    fit_points = [
        (row["worlds"], row["critical_ratio"])
        for row in summaries
        if row["critical_ratio"] is not None
    ]
    if len(fit_points) >= 2:
        xs, ys = zip(*fit_points)
        slope, intercept, r_squared = linear_regression(xs, ys)
        print(
            f"\nCritical ratio fit: ratio = {slope:.6f} * worlds "
            f"+ {intercept:.6f} (R^2 = {r_squared:.6f})"
        )
    else:
        print("\nNot enough world groups with a critical ratio to fit a line.")

    if args.output_summary:
        args.output_summary.parent.mkdir(parents=True, exist_ok=True)
        with args.output_summary.open("w", newline="", encoding="utf-8") as csv_file:
            writer = csv.DictWriter(csv_file, fieldnames=list(summaries[0].keys()))
            writer.writeheader()
            writer.writerows(summaries)


if __name__ == "__main__":
    main()
