#!/usr/bin/env python3
"""Summarize KhSAT vs Cheetah comparison CSV files."""

import argparse
import csv
import math
import statistics
from pathlib import Path

GROUP_FIELDS = {
    "variant": ("variant",),
    "family": ("variant", "formula_family"),
    "syntax": ("variant", "syntax"),
    "all": ("manifest", "variant", "algorithm", "formula_family", "syntax"),
}

METRIC_FIELDS = [
    "rows",
    "instances",
    "comparable",
    "matches",
    "mismatches",
    "khsat_faster",
    "cheetah_faster",
    "ties",
    "timed_pairs",
    "verified_models",
    "khsat_sat",
    "khsat_unsat",
    "khsat_timeout",
    "khsat_error",
    "cheetah_sat",
    "cheetah_unsat",
    "cheetah_timeout",
    "cheetah_error",
    "median_total_time_khsat",
    "mean_total_time_khsat",
    "sum_total_time_khsat",
    "max_total_time_khsat",
    "median_total_time_cheetah",
    "mean_total_time_cheetah",
    "sum_total_time_cheetah",
    "max_total_time_cheetah",
    "median_speedup",
    "geomean_speedup",
]

VERDICTS = ("SAT", "UNSAT")


def _as_float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _positive_float(value):
    number = _as_float(value)
    if number is None or number <= 0:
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
    return str(value).strip().upper().rstrip(".")


def _round(value):
    return round(value, 6)


def _median(values):
    return _round(statistics.median(values)) if values else -1.0


def _mean(values):
    return _round(statistics.fmean(values)) if values else -1.0


def _sum(values):
    return _round(sum(values)) if values else -1.0


def _max(values):
    return _round(max(values)) if values else -1.0


def _geomean(values):
    if not values:
        return -1.0
    return _round(math.exp(sum(math.log(value) for value in values) / len(values)))


def load_rows(paths):
    rows = []
    for path in paths:
        path = Path(path)
        if path.is_file():
            files = [path]
        elif path.is_dir():
            files = sorted(path.rglob("*.csv"))
        else:
            raise SystemExit(f"Input not found: {path}")
        for file_path in files:
            with file_path.open(newline="", encoding="utf-8") as csv_file:
                rows.extend(csv.DictReader(csv_file))
    return rows


def _new_group():
    return {
        "rows": 0,
        "instances": set(),
        "comparable": 0,
        "matches": 0,
        "mismatches": 0,
        "khsat_faster": 0,
        "cheetah_faster": 0,
        "ties": 0,
        "verified_models": 0,
        "khsat_sat": 0,
        "khsat_unsat": 0,
        "khsat_timeout": 0,
        "khsat_error": 0,
        "cheetah_sat": 0,
        "cheetah_unsat": 0,
        "cheetah_timeout": 0,
        "cheetah_error": 0,
        "khsat_times": [],
        "cheetah_times": [],
        "speedups": [],
    }


def _count_result(group, prefix, value):
    if value == "SAT":
        group[f"{prefix}_sat"] += 1
    elif value == "UNSAT":
        group[f"{prefix}_unsat"] += 1
    elif value == "TO":
        group[f"{prefix}_timeout"] += 1
    else:
        group[f"{prefix}_error"] += 1


def _finalize(group):
    return {
        "rows": group["rows"],
        "instances": len(group["instances"]),
        "comparable": group["comparable"],
        "matches": group["matches"],
        "mismatches": group["mismatches"],
        "khsat_faster": group["khsat_faster"],
        "cheetah_faster": group["cheetah_faster"],
        "ties": group["ties"],
        "timed_pairs": len(group["speedups"]),
        "verified_models": group["verified_models"],
        "khsat_sat": group["khsat_sat"],
        "khsat_unsat": group["khsat_unsat"],
        "khsat_timeout": group["khsat_timeout"],
        "khsat_error": group["khsat_error"],
        "cheetah_sat": group["cheetah_sat"],
        "cheetah_unsat": group["cheetah_unsat"],
        "cheetah_timeout": group["cheetah_timeout"],
        "cheetah_error": group["cheetah_error"],
        "median_total_time_khsat": _median(group["khsat_times"]),
        "mean_total_time_khsat": _mean(group["khsat_times"]),
        "sum_total_time_khsat": _sum(group["khsat_times"]),
        "max_total_time_khsat": _max(group["khsat_times"]),
        "median_total_time_cheetah": _median(group["cheetah_times"]),
        "mean_total_time_cheetah": _mean(group["cheetah_times"]),
        "sum_total_time_cheetah": _sum(group["cheetah_times"]),
        "max_total_time_cheetah": _max(group["cheetah_times"]),
        "median_speedup": _median(group["speedups"]),
        "geomean_speedup": _geomean(group["speedups"]),
    }


def summarize(rows, group_by="variant"):
    """Aggregate comparison rows, counting winners among timed matches."""
    if group_by not in GROUP_FIELDS:
        raise ValueError(f"Unknown group_by: {group_by}")
    fields = GROUP_FIELDS[group_by]
    groups = {}

    for row in rows:
        key = tuple(str(row.get(field, "")) for field in fields)
        group = groups.setdefault(key, _new_group())
        group["rows"] += 1
        instance = row.get("instance", "")
        if instance:
            group["instances"].add(instance)

        match = _as_bool(row.get("match"))
        if match is not None:
            group["comparable"] += 1
            if match:
                group["matches"] += 1
            else:
                group["mismatches"] += 1
        if _as_bool(row.get("model_verified")) is True:
            group["verified_models"] += 1

        khsat_result = _verdict(row.get("res_khsat", ""))
        cheetah_result = _verdict(row.get("res_cheetah", ""))
        _count_result(group, "khsat", khsat_result)
        _count_result(group, "cheetah", cheetah_result)

        khsat_time = _positive_float(row.get("total_time_khsat"))
        cheetah_time = _positive_float(row.get("total_time_cheetah"))
        if (
            match is True
            and khsat_result in VERDICTS
            and cheetah_result in VERDICTS
            and khsat_time is not None
            and cheetah_time is not None
        ):
            group["khsat_times"].append(khsat_time)
            group["cheetah_times"].append(cheetah_time)
            speedup = cheetah_time / khsat_time
            group["speedups"].append(speedup)
            if khsat_time < cheetah_time:
                group["khsat_faster"] += 1
            elif cheetah_time < khsat_time:
                group["cheetah_faster"] += 1
            else:
                group["ties"] += 1

    summary = []
    for key in sorted(groups):
        row = dict(zip(fields, key))
        row.update(_finalize(groups[key]))
        summary.append(row)
    return summary


def summary_fields(group_by):
    return [*GROUP_FIELDS[group_by], *METRIC_FIELDS]


def write_summary(path, summary, group_by="variant"):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as csv_file:
        writer = csv.DictWriter(csv_file, fieldnames=summary_fields(group_by))
        writer.writeheader()
        writer.writerows(summary)


def _display(value):
    if isinstance(value, float):
        return f"{value:.6f}" if value >= 0 else "-"
    return str(value)


def print_report(summary, group_by="variant"):
    if not summary:
        print("No rows to report.")
        return
    print(f"Grouped by: {', '.join(GROUP_FIELDS[group_by])}")
    print(
        "Winners use matched SAT/UNSAT pairs with positive times; "
        "speedup = Cheetah time / KhSAT time."
    )
    for row in summary:
        label = " | ".join(
            f"{field}={row[field] or '-'}" for field in GROUP_FIELDS[group_by]
        )
        print(f"\n{label}")
        print(
            f"  rows={row['rows']} instances={row['instances']} "
            f"timed_pairs={row['timed_pairs']}"
        )
        print(
            f"  verdicts: comparable={row['comparable']} "
            f"matches={row['matches']} mismatches={row['mismatches']}"
        )
        print(
            f"  winners: KhSAT={row['khsat_faster']} "
            f"Cheetah={row['cheetah_faster']} ties={row['ties']}"
        )
        print(
            f"  KhSAT: SAT={row['khsat_sat']} UNSAT={row['khsat_unsat']} "
            f"TO={row['khsat_timeout']} ERR={row['khsat_error']} "
            f"verified_models={row['verified_models']}"
        )
        print(
            f"  Cheetah: SAT={row['cheetah_sat']} UNSAT={row['cheetah_unsat']} "
            f"TO={row['cheetah_timeout']} ERR={row['cheetah_error']}"
        )
        print(
            "  KhSAT time: "
            f"median={_display(row['median_total_time_khsat'])} "
            f"mean={_display(row['mean_total_time_khsat'])} "
            f"sum={_display(row['sum_total_time_khsat'])} "
            f"max={_display(row['max_total_time_khsat'])}"
        )
        print(
            "  Cheetah time: "
            f"median={_display(row['median_total_time_cheetah'])} "
            f"mean={_display(row['mean_total_time_cheetah'])} "
            f"sum={_display(row['sum_total_time_cheetah'])} "
            f"max={_display(row['max_total_time_cheetah'])}"
        )
        print(
            f"  speedup: median={_display(row['median_speedup'])} "
            f"geomean={_display(row['geomean_speedup'])}"
        )


def parse_arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "inputs",
        nargs="+",
        type=Path,
        help="Comparison CSV files or folders containing CSV files",
    )
    parser.add_argument(
        "--group-by",
        choices=tuple(GROUP_FIELDS),
        default="variant",
        help="Grouping dimension (default: variant)",
    )
    parser.add_argument(
        "--output-summary",
        type=Path,
        help="Optional CSV path for the aggregated report",
    )
    return parser.parse_args()


def main():
    args = parse_arguments()
    rows = load_rows(args.inputs)
    if not rows:
        raise SystemExit("No comparison rows found")

    summary = summarize(rows, args.group_by)
    instances = {row.get("instance", "") for row in rows}
    instances.discard("")
    print(f"Loaded {len(rows)} rows, {len(instances)} unique instances")
    print_report(summary, args.group_by)

    if args.output_summary:
        write_summary(args.output_summary, summary, args.group_by)
        print(f"\nSummary written to {args.output_summary}")


if __name__ == "__main__":
    main()
