#!/usr/bin/env python3
"""Run the S5 solver on a folder of formulas and save one CSV row per execution."""

import argparse
import csv
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from . import common

SOLVER_SCRIPT = Path(__file__).resolve().parents[1] / "s5_solver_dcc.py"
LEGACY_SOLVER_SCRIPT = Path(__file__).resolve().parents[1] / "s5_solver.py"

CSV_FIELDS = [
    "instance",
    "form",
    "n",
    "m",
    "l",
    "ratio",
    "diamonds",
    "boxes",
    "worlds",
    "modal_ratio",
    "syntax",
    "run",
    "result",
    "model_verified",
    "parse_time",
    "nnf_time",
    "dcc_time",
    "translation_time",
    "solver_setup_time",
    "to_sat_time",
    "z3_time",
    "verification_time",
    "total_time",
    "size",
    "error",
    "formula_id",
    "campaign",
    "replicate",
    "seed",
    "diamond_density",
    "solver_worlds",
]


def run_solver(solver_script, formula_path, syntax, timeout, extra_args=None):
    command = [
        sys.executable,
        str(solver_script),
        "-f",
        str(formula_path),
        *(extra_args or []),
    ]
    if syntax == "intohylo":
        command.append("--intohylo")

    try:
        process = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        metrics = common.parse_s5_output(process.stdout)
        error = ""
        if process.returncode != 0:
            metrics["result"] = "ERR"
            error = (process.stderr or process.stdout).strip()
        elif metrics["result"] == "ERR":
            error = process.stderr.strip() or "No SAT/UNSAT verdict in solver output"
        return metrics, error
    except subprocess.TimeoutExpired:
        metrics = common.empty_solver_metrics()
        metrics["result"] = "TO"
        metrics["total_time"] = float(timeout)
        return metrics, "timeout"
    except OSError as exc:
        metrics = common.empty_solver_metrics()
        return metrics, str(exc)


def build_row(
    formula_path,
    run_index,
    syntax,
    metadata,
    metrics,
    error,
    timeout,
):
    row = {field: "" for field in CSV_FIELDS}
    row.update(metadata)
    row.update(
        {
            "instance": formula_path.name,
            "syntax": syntax,
            "run": run_index,
            "error": error,
            "size": formula_path.stat().st_size,
        }
    )
    solver_worlds = metrics.get("worlds", "")
    row.update(metrics)
    row["solver_worlds"] = solver_worlds
    row["worlds"] = metadata.get("worlds", "")
    if row["result"] == "TO":
        row["total_time"] = float(timeout)
    return row


INTEGER_MANIFEST_FIELDS = {
    "worlds",
    "n",
    "m",
    "l",
    "diamonds",
    "boxes",
    "replicate",
    "seed",
}
FLOAT_MANIFEST_FIELDS = {"ratio", "modal_ratio", "diamond_density"}


def load_manifest(path):
    """Load a sweep manifest keyed by formula filename."""
    path = Path(path)
    if not path.exists():
        raise ValueError(f"Manifest not found: {path}")
    with path.open(newline="", encoding="utf-8") as csv_file:
        reader = csv.DictReader(csv_file)
        rows = {}
        for row in reader:
            entry = dict(row)
            for field in INTEGER_MANIFEST_FIELDS:
                if entry.get(field) not in (None, ""):
                    entry[field] = int(float(entry[field]))
            for field in FLOAT_MANIFEST_FIELDS:
                if entry.get(field) not in (None, ""):
                    entry[field] = float(entry[field])
            instance = entry.get("instance")
            if instance:
                rows[instance] = entry
    return rows


def load_completed_rows(output_path):
    if not output_path.exists() or output_path.stat().st_size == 0:
        return set(), []
    with output_path.open(newline="", encoding="utf-8") as csv_file:
        rows = list(csv.DictReader(csv_file))
    completed = {(row["instance"], row["run"]) for row in rows}
    return completed, rows


def parse_arguments(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, required=True)
    parser.add_argument(
        "--legacy",
        action="store_true",
        help="Run legacy s5_solver.py (without DCC/IWB) instead of s5_solver_dcc.py",
    )
    common.add_solver_optimization_args(parser)
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--timeout", type=float, default=300.0)
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument(
        "--output", type=Path, default=Path("results/raw/s5_runs.csv")
    )
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args(argv)
    if args.legacy and common.solver_config_tag(args):
        parser.error(
            "--legacy cannot be combined with s5_solver_dcc.py optimization flags "
            "(--encoding, --diamond-worlds, --s5nf, --no-iwb)"
        )
    return args


def resolve_solver_invocation(args):
    """Return (solver_script, extra_args) for the parsed CLI arguments."""
    if args.legacy:
        return LEGACY_SOLVER_SCRIPT, []
    return SOLVER_SCRIPT, common.solver_cli_flags(args)


def main():
    args = parse_arguments()
    formulas = common.list_formulas(args.folder)
    if not formulas:
        raise SystemExit(f"No .s5 or .intohylo formulas found in {args.folder}")

    manifest_path = args.folder / "manifest.csv"
    manifest_rows = {}
    if manifest_path.exists():
        try:
            manifest_rows = load_manifest(manifest_path)
        except ValueError as exc:
            raise SystemExit(str(exc)) from exc

    args.output.parent.mkdir(parents=True, exist_ok=True)
    completed, _ = (load_completed_rows(args.output) if args.resume else (set(), []))

    if not args.resume or not args.output.exists():
        with args.output.open("w", newline="", encoding="utf-8") as csv_file:
            csv.DictWriter(csv_file, fieldnames=CSV_FIELDS).writeheader()

    metadata_cache = {}
    for path in formulas:
        syntax = common.formula_syntax(path)
        try:
            metadata = common.filename_metadata(path)
            manifest_row = manifest_rows.get(path.name)
            if manifest_row:
                metadata.update(
                    {
                        key: value
                        for key, value in manifest_row.items()
                        if key not in ("instance",)
                    }
                )
            metadata.update(common.analyze_formula(path))
            metadata["syntax"] = syntax
        except Exception as exc:
            metadata = {"error": f"metadata error: {exc}"}
        metadata_cache[path] = metadata

    tasks = [
        (path, run_index)
        for path in formulas
        for run_index in range(1, args.runs + 1)
        if (path.name, str(run_index)) not in completed
    ]

    solver_script, extra_args = resolve_solver_invocation(args)
    with args.output.open("a", newline="", encoding="utf-8") as csv_file:
        writer = csv.DictWriter(csv_file, fieldnames=CSV_FIELDS)
        with ThreadPoolExecutor(max_workers=args.workers) as executor:
            futures = {}
            for path, run_index in tasks:
                syntax = common.formula_syntax(path)
                future = executor.submit(
                    run_solver,
                    solver_script,
                    path,
                    syntax,
                    args.timeout,
                    extra_args,
                )
                futures[future] = (path, run_index, syntax)

            for future in as_completed(futures):
                path, run_index, syntax = futures[future]
                metrics, error = future.result()
                row = build_row(
                    path,
                    run_index,
                    syntax,
                    metadata_cache[path],
                    metrics,
                    error,
                    args.timeout,
                )
                writer.writerow({field: row.get(field, "") for field in CSV_FIELDS})
                csv_file.flush()
                print(f"{path.name} run={run_index}: {row['result']}")


if __name__ == "__main__":
    main()
