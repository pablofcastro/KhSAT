#!/usr/bin/env python3
"""Summarize S5 solver benchmark CSVs into Markdown and LaTeX tables.

Supports:
- Ablation & stage-breakdown tables (parse, nnf, dcc, translation, setup, z3,
  verification, total, and speedup vs. the first CSV treated as baseline).
- Kripke model verification overhead tables (verified %, verification_time
  statistics, and verification_time / total_time share).
"""

import argparse
import csv
import math
import statistics
import sys
from pathlib import Path

csv.field_size_limit(sys.maxsize)

STAGE_COLUMNS = (
    ("parse_time", "Parse"),
    ("nnf_time", "NNF"),
    ("dcc_time", "DCC"),
    ("translation_time", "Trans"),
    ("solver_setup_time", "Setup"),
    ("z3_time", "Z3"),
    ("verification_time", "Verif"),
    ("total_time", "Total"),
)


def _as_float(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(number) or math.isinf(number):
        return None
    return number


def _nonneg_float(value):
    number = _as_float(value)
    if number is None or number < 0:
        return None
    return number


def _as_bool(value):
    text = str(value).strip().lower()
    if text == "true":
        return True
    if text == "false":
        return False
    return None


def _verdict(value):
    return str(value or "").strip().upper().rstrip(".")


def _percentile(values, pct):
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    rank = (pct / 100.0) * (len(ordered) - 1)
    low = int(math.floor(rank))
    high = int(math.ceil(rank))
    if low == high:
        return ordered[low]
    weight = rank - low
    return ordered[low] * (1.0 - weight) + ordered[high] * weight


def _geomean(values):
    positives = [value for value in values if value > 0]
    if not positives:
        return None
    return math.exp(sum(math.log(value) for value in positives) / len(positives))


def _row_total_time(row):
    """Extract total time, falling back to legacy 'time' column if present."""
    for key in ("total_time", "time"):
        value = _nonneg_float(row.get(key))
        if value is not None:
            return value
    return None


def _row_key(row, index):
    instance = (row.get("instance") or "").strip()
    run = str(row.get("run") or "1").strip()
    if instance:
        return (instance, run)
    return (f"row-{index}", run)


def load_csv_rows(path):
    path = Path(path)
    if not path.is_file():
        raise ValueError(f"CSV file not found: {path}")
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def parse_labeled_input(spec):
    """Parse 'LABEL=PATH' or plain 'PATH' (using filename stem as label)."""
    if "=" in spec:
        label, raw_path = spec.split("=", 1)
        label = label.strip()
        raw_path = raw_path.strip()
        if not label or not raw_path:
            raise ValueError(f"Invalid input specification: {spec!r}")
        return label, Path(raw_path)
    path = Path(spec)
    return path.stem, path


def summarize_stages(labeled_datasets):
    """Compute per-dataset stage medians, solved counts, and speedup vs. baseline."""
    if not labeled_datasets:
        return []

    baseline_label, baseline_rows = labeled_datasets[0]
    baseline_times = {}
    for idx, row in enumerate(baseline_rows):
        if _verdict(row.get("result")) in ("SAT", "UNSAT"):
            total = _row_total_time(row)
            if total is not None and total > 0:
                baseline_times[_row_key(row, idx)] = total

    summaries = []
    for index, (label, rows) in enumerate(labeled_datasets):
        sat = unsat = timeout = error = 0
        stage_values = {field: [] for field, _ in STAGE_COLUMNS}
        solved_totals = []
        speedups = []

        for row_idx, row in enumerate(rows):
            verdict = _verdict(row.get("result"))
            if verdict == "SAT":
                sat += 1
            elif verdict == "UNSAT":
                unsat += 1
            elif verdict == "TO":
                timeout += 1
            else:
                error += 1

            if verdict not in ("SAT", "UNSAT"):
                continue

            total = _row_total_time(row)
            if total is not None:
                solved_totals.append(total)
                stage_values["total_time"].append(total)
                base_total = baseline_times.get(_row_key(row, row_idx))
                if base_total is not None and total > 0:
                    speedups.append(base_total / total)

            for field, _ in STAGE_COLUMNS:
                if field == "total_time":
                    continue
                val = _nonneg_float(row.get(field))
                if val is not None:
                    stage_values[field].append(val)

        entry = {
            "label": label,
            "baseline_label": baseline_label,
            "is_baseline": index == 0,
            "rows": len(rows),
            "solved": sat + unsat,
            "sat": sat,
            "unsat": unsat,
            "timeout": timeout,
            "error": error,
            "sum_total": sum(solved_totals) if solved_totals else None,
            "paired_with_baseline": len(speedups),
            "median_speedup": (
                1.0
                if index == 0
                else (statistics.median(speedups) if speedups else None)
            ),
            "geomean_speedup": (
                1.0 if index == 0 else _geomean(speedups)
            ),
        }
        for field, _ in STAGE_COLUMNS:
            vals = stage_values[field]
            entry[f"median_{field}"] = statistics.median(vals) if vals else None
        summaries.append(entry)
    return summaries


def summarize_verification(labeled_datasets):
    """Compute Kripke model verification rates and timing overhead."""
    summaries = []
    for label, rows in labeled_datasets:
        sat = verified = failed = unknown = 0
        verif_times = []
        overhead_ratios = []
        sum_verif = 0.0
        sum_total_on_verified = 0.0

        for row in rows:
            if _verdict(row.get("result")) != "SAT":
                continue
            sat += 1
            mv = _as_bool(row.get("model_verified"))
            if mv is True:
                verified += 1
            elif mv is False:
                failed += 1
            else:
                unknown += 1

            vt = _nonneg_float(row.get("verification_time"))
            tt = _row_total_time(row)
            if vt is not None:
                verif_times.append(vt)
                if tt is not None and tt > 0:
                    overhead_ratios.append((vt / tt) * 100.0)
                    sum_verif += vt
                    sum_total_on_verified += tt

        summaries.append(
            {
                "label": label,
                "sat": sat,
                "verified": verified,
                "failed": failed,
                "unknown": unknown,
                "verified_pct": (verified / sat * 100.0) if sat else None,
                "median_verif_s": (
                    statistics.median(verif_times) if verif_times else None
                ),
                "mean_verif_s": (
                    statistics.mean(verif_times) if verif_times else None
                ),
                "p95_verif_s": _percentile(verif_times, 95),
                "max_verif_s": max(verif_times) if verif_times else None,
                "median_overhead_pct": (
                    statistics.median(overhead_ratios) if overhead_ratios else None
                ),
                "mean_overhead_pct": (
                    statistics.mean(overhead_ratios) if overhead_ratios else None
                ),
                "p95_overhead_pct": _percentile(overhead_ratios, 95),
                "aggregate_overhead_pct": (
                    (sum_verif / sum_total_on_verified) * 100.0
                    if sum_total_on_verified > 0
                    else None
                ),
            }
        )
    return summaries


def _fmt_sec(value):
    if value is None:
        return "—"
    return f"{value:.4f}"


def _fmt_pct(value):
    if value is None:
        return "—"
    return f"{value:.2f}%"


def _fmt_speedup(value):
    if value is None:
        return "—"
    return f"{value:.2f}x"


def _latex_escape(text):
    return (
        str(text)
        .replace("\\", r"\textbackslash{}")
        .replace("_", r"\_")
        .replace("%", r"\%")
        .replace("&", r"\&")
    )


def format_stages_markdown(summaries):
    headers = [
        "Config",
        "Solved",
        "SAT",
        "UNSAT",
        "TO",
        "ERR",
        *[title + " (s)" for _, title in STAGE_COLUMNS],
        "Sum Total (s)",
        "Med. Speedup",
        "Geo. Speedup",
    ]
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join(["---"] + ["---:"] * (len(headers) - 1)) + " |",
    ]
    for row in summaries:
        cells = [
            row["label"],
            f"{row['solved']}/{row['rows']}",
            str(row["sat"]),
            str(row["unsat"]),
            str(row["timeout"]),
            str(row["error"]),
            *[_fmt_sec(row[f"median_{field}"]) for field, _ in STAGE_COLUMNS],
            _fmt_sec(row["sum_total"]),
            _fmt_speedup(row["median_speedup"]),
            _fmt_speedup(row["geomean_speedup"]),
        ]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def format_stages_latex(summaries):
    col_spec = "l" + "r" * (5 + len(STAGE_COLUMNS) + 2)
    header_cells = [
        "Config",
        "Solved",
        "SAT",
        "UNSAT",
        "TO",
        "ERR",
        *[f"{title} (s)" for _, title in STAGE_COLUMNS],
        "Med. Speedup",
        "Geo. Speedup",
    ]
    lines = [
        r"\begin{tabular}{" + col_spec + "}",
        r"\hline",
        " & ".join(header_cells) + r" \\",
        r"\hline",
    ]
    for row in summaries:
        cells = [
            _latex_escape(row["label"]),
            f"{row['solved']}/{row['rows']}",
            str(row["sat"]),
            str(row["unsat"]),
            str(row["timeout"]),
            str(row["error"]),
            *[
                _fmt_sec(row[f"median_{field}"]).replace("—", "--")
                for field, _ in STAGE_COLUMNS
            ],
            _fmt_speedup(row["median_speedup"]).replace("—", "--"),
            _fmt_speedup(row["geomean_speedup"]).replace("—", "--"),
        ]
        lines.append(" & ".join(cells) + r" \\")
    lines.extend([r"\hline", r"\end{tabular}"])
    return "\n".join(lines)


def format_verification_markdown(summaries):
    headers = [
        "Config",
        "SAT",
        "Verified",
        "Failed",
        "Verified %",
        "Med. Verif (s)",
        "p95 Verif (s)",
        "Max Verif (s)",
        "Med. Verif/Total",
        "p95 Verif/Total",
        "Agg. Verif/Total",
    ]
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join(["---"] + ["---:"] * (len(headers) - 1)) + " |",
    ]
    for row in summaries:
        cells = [
            row["label"],
            str(row["sat"]),
            str(row["verified"]),
            str(row["failed"]),
            _fmt_pct(row["verified_pct"]),
            _fmt_sec(row["median_verif_s"]),
            _fmt_sec(row["p95_verif_s"]),
            _fmt_sec(row["max_verif_s"]),
            _fmt_pct(row["median_overhead_pct"]),
            _fmt_pct(row["p95_overhead_pct"]),
            _fmt_pct(row["aggregate_overhead_pct"]),
        ]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def format_verification_latex(summaries):
    col_spec = "l" + "r" * 10
    header_cells = [
        "Config",
        "SAT",
        "Verified",
        "Failed",
        r"Verified \%",
        "Med. Verif (s)",
        "p95 Verif (s)",
        "Max Verif (s)",
        r"Med. Verif/Total",
        r"p95 Verif/Total",
        r"Agg. Verif/Total",
    ]
    lines = [
        r"\begin{tabular}{" + col_spec + "}",
        r"\hline",
        " & ".join(header_cells) + r" \\",
        r"\hline",
    ]
    for row in summaries:
        cells = [
            _latex_escape(row["label"]),
            str(row["sat"]),
            str(row["verified"]),
            str(row["failed"]),
            _latex_escape(_fmt_pct(row["verified_pct"]).replace("—", "--")),
            _fmt_sec(row["median_verif_s"]).replace("—", "--"),
            _fmt_sec(row["p95_verif_s"]).replace("—", "--"),
            _fmt_sec(row["max_verif_s"]).replace("—", "--"),
            _latex_escape(_fmt_pct(row["median_overhead_pct"]).replace("—", "--")),
            _latex_escape(_fmt_pct(row["p95_overhead_pct"]).replace("—", "--")),
            _latex_escape(_fmt_pct(row["aggregate_overhead_pct"]).replace("—", "--")),
        ]
        lines.append(" & ".join(cells) + r" \\")
    lines.extend([r"\hline", r"\end{tabular}"])
    return "\n".join(lines)


def render_report(labeled_datasets, mode="both", output_format="markdown"):
    blocks = []
    include_md = output_format in ("markdown", "both")
    include_tex = output_format in ("latex", "both")

    if mode in ("stages", "both"):
        stage_summary = summarize_stages(labeled_datasets)
        if include_md:
            blocks.append("## Stage Breakdown & Ablation\n\n" + format_stages_markdown(stage_summary))
        if include_tex:
            blocks.append("% Stage Breakdown & Ablation\n" + format_stages_latex(stage_summary))

    if mode in ("verification", "both"):
        verif_summary = summarize_verification(labeled_datasets)
        if include_md:
            blocks.append("## Kripke Model Verification Overhead\n\n" + format_verification_markdown(verif_summary))
        if include_tex:
            blocks.append("% Kripke Model Verification Overhead\n" + format_verification_latex(verif_summary))

    return "\n\n".join(blocks) + "\n"


def parse_arguments(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "inputs",
        nargs="+",
        help="CSV files as LABEL=PATH or PATH (first entry is the speedup baseline)",
    )
    parser.add_argument(
        "--mode",
        choices=("stages", "verification", "both"),
        default="both",
        help="Which summary table(s) to generate (default: both)",
    )
    parser.add_argument(
        "--format",
        dest="output_format",
        choices=("markdown", "latex", "both"),
        default="markdown",
        help="Output table format (default: markdown)",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="Optional output file path (prints to stdout when omitted)",
    )
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_arguments(argv)
    labeled_datasets = []
    for spec in args.inputs:
        try:
            label, path = parse_labeled_input(spec)
            rows = load_csv_rows(path)
        except ValueError as exc:
            raise SystemExit(str(exc)) from exc
        labeled_datasets.append((label, rows))

    report = render_report(
        labeled_datasets,
        mode=args.mode,
        output_format=args.output_format,
    )
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(report, encoding="utf-8")
        print(f"Wrote summary to {args.output}")
    else:
        print(report, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
