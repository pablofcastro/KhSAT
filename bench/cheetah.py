#!/usr/bin/env python3
"""Compare the S5 solver against Cheetah on S5 benchmark formulas.

Cheetah flags and algorithm modes are described by the versioned JSON manifest
in ``bench/cheetah_variants/``.
"""

import argparse
import csv
import hashlib
import json
import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from . import common

MANIFEST_DIR = Path(__file__).with_name("cheetah_variants")
DEFAULT_MANIFEST = MANIFEST_DIR / "v2.0.json"
SOLVER_SCRIPT = Path(__file__).resolve().parents[1] / "s5_solver_dcc.py"

CSV_FIELDS = [
    "variant",
    "manifest",
    "cheetah_version",
    "algorithm",
    "formula_family",
    "syntax",
    "cheetah_args",
    "instance",
    "run",
    "res_s5",
    "res_cheetah",
    "cheetah_error",
    "cheetah_return_code",
    "match",
    "model_verified",
    "worlds_s5",
    "worlds_cheetah",
    "parse_time_s5",
    "nnf_time_s5",
    "dcc_time_s5",
    "translation_time_s5",
    "solver_setup_time_s5",
    "to_sat_time_s5",
    "z3_time_s5",
    "verification_time_s5",
    "sat_time_cheetah",
    "total_time_s5",
    "total_time_cheetah",
    "speedup_s5_vs_cheetah",
]

CHEETAH_PATTERNS = (
    ("possible worlds:", "worlds", r"possible worlds:\s*(\d+)", 1.0, int),
    (
        "Tran2SAT_time(ms):",
        "to_sat_time",
        r"Tran2SAT_time\(ms\):\s*([0-9.]+)",
        1000.0,
        float,
    ),
    (
        "SAT-Solver time",
        "sat_time",
        r"SAT-Solver time\s*:\s*([0-9.]+)\s*ms",
        1000.0,
        float,
    ),
    (
        "Total_time(ms):",
        "total_time",
        r"Total_time\(ms\):\s*([0-9.]+)",
        1000.0,
        float,
    ),
)


def load_manifest(path):
    """Load and validate a versioned Cheetah variant manifest."""
    path = Path(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Could not load Cheetah manifest {path}: {exc}") from exc

    if not isinstance(data, dict):
        raise ValueError(f"Cheetah manifest {path} must contain a JSON object")
    required = (
        "schema_version",
        "id",
        "cheetah_version",
        "binary",
        "default_variant",
        "variants",
    )
    missing = [key for key in required if key not in data]
    if missing:
        raise ValueError(f"Cheetah manifest {path} is missing: {', '.join(missing)}")
    if data["schema_version"] != 1:
        raise ValueError(
            f"Unsupported Cheetah manifest schema_version: {data['schema_version']}"
        )
    if not isinstance(data["variants"], dict) or not data["variants"]:
        raise ValueError(f"Cheetah manifest {path} has no variants")
    if data["default_variant"] not in data["variants"]:
        raise ValueError(
            f"Default variant {data['default_variant']!r} is not in the manifest"
        )

    for name, spec in data["variants"].items():
        if not isinstance(spec, dict):
            raise ValueError(f"Variant {name!r} must be an object")
        args = spec.get("args", [])
        if not isinstance(args, list) or not all(
            isinstance(arg, str) for arg in args
        ):
            raise ValueError(f"Variant {name!r} args must be a list of strings")
        if not isinstance(spec.get("algorithm", ""), str):
            raise ValueError(f"Variant {name!r} algorithm must be a string")
    return data


def select_variants(manifest, requested=None):
    """Resolve requested manifest variants."""
    names = list(requested or [manifest["default_variant"]])

    selected = []
    seen = set()
    for name in names:
        if name in seen:
            continue
        if name not in manifest["variants"]:
            available = ", ".join(manifest["variants"])
            raise ValueError(
                f"Unknown Cheetah variant {name!r}; available: {available}"
            )
        spec = manifest["variants"][name]
        selected.append(
            {
                "name": name,
                "algorithm": spec.get("algorithm", "solve"),
                "args": list(spec.get("args", [])),
            }
        )
        seen.add(name)
    return selected


def resolve_cheetah_binary(path, manifest):
    """Accept either the binary file or the directory containing it."""
    path = Path(path).resolve()
    if path.is_dir():
        path = path / manifest["binary"]
    return path


def file_sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def binary_checksum_warning(binary, manifest):
    expected = manifest.get("binary_sha256")
    if not expected:
        return ""
    actual = file_sha256(binary)
    if actual != expected:
        return (
            f"Warning: Cheetah binary checksum {actual} does not match "
            f"manifest {manifest['id']} ({expected})"
        )
    return ""


def build_cheetah_env(ld_library_paths=None):
    """Build the subprocess environment for running Cheetah on the host."""
    env = os.environ.copy()
    library_paths = [str(Path(path).resolve()) for path in ld_library_paths or []]
    existing_library_path = env.get("LD_LIBRARY_PATH", "")
    if existing_library_path:
        library_paths.append(existing_library_path)
    if library_paths:
        env["LD_LIBRARY_PATH"] = os.pathsep.join(library_paths)
    return env


def build_cheetah_command(cheetah_bin, formula_path, cheetah_args, docker_image=None):
    """Return the subprocess command and working directory for Cheetah."""
    binary = Path(cheetah_bin).resolve()
    formula = Path(formula_path).resolve()
    if docker_image:
        command = [
            "docker",
            "run",
            "--rm",
            "-v",
            f"{binary.parent}:/opt/cheetah:ro",
            "-v",
            f"{formula}:/formula:ro",
            docker_image,
            *cheetah_args,
            "/formula",
        ]
        return command, None
    command = [str(binary), *cheetah_args, str(formula)]
    return command, str(binary.parent)


def parse_cheetah_output(output):
    metrics = {
        "result": "ERR",
        "worlds": -1,
        "to_sat_time": -1.0,
        "sat_time": -1.0,
        "total_time": -1.0,
    }
    for line in output.splitlines():
        for marker, field, pattern, divisor, converter in CHEETAH_PATTERNS:
            if marker in line:
                match = re.search(pattern, line)
                if match:
                    value = float(match.group(1)) / divisor
                    metrics[field] = converter(value)
                break
        if "UNSATISFIABLE" in line:
            metrics["result"] = "UNSAT"
        elif "SATISFIABLE" in line:
            metrics["result"] = "SAT"
    return metrics


def run_s5(solver_script, formula_path, syntax, timeout, extra_args=None):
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
        if process.returncode != 0:
            metrics["result"] = "ERR"
        return metrics
    except subprocess.TimeoutExpired:
        metrics = common.empty_solver_metrics()
        metrics["result"] = "TO"
        metrics["total_time"] = float(timeout)
        return metrics
    except OSError:
        return common.empty_solver_metrics()


def run_cheetah(
    cheetah_bin,
    formula_path,
    cheetah_args,
    timeout,
    env=None,
    docker_image=None,
):
    metrics = {
        "result": "ERR",
        "worlds": -1,
        "to_sat_time": -1.0,
        "sat_time": -1.0,
        "total_time": -1.0,
        "error": "",
        "return_code": "",
    }
    command, cwd = build_cheetah_command(
        cheetah_bin, formula_path, cheetah_args, docker_image
    )
    try:
        process = subprocess.run(
            command,
            cwd=cwd,
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        metrics.update(parse_cheetah_output(process.stdout))
        metrics["return_code"] = process.returncode
        if process.returncode != 0:
            metrics["result"] = "ERR"
            metrics["error"] = (
                process.stderr.strip()
                or f"Cheetah exited with code {process.returncode}"
            )
        elif metrics["result"] == "ERR":
            metrics["error"] = (
                process.stderr.strip()
                or "Cheetah output had no SAT/UNSAT verdict"
            )
        return metrics
    except subprocess.TimeoutExpired:
        metrics["result"] = "TO"
        metrics["total_time"] = float(timeout)
        metrics["error"] = "timeout"
        return metrics
    except OSError as exc:
        metrics["error"] = str(exc)
        return metrics


def build_row(variant, formula_path, run_index, s5_metrics, cheetah, timeout, metadata=None):
    metadata = metadata or {}
    verdicts = ("SAT", "UNSAT")
    match = ""
    if s5_metrics["result"] in verdicts and cheetah["result"] in verdicts:
        match = s5_metrics["result"] == cheetah["result"]

    total_s5 = timeout if s5_metrics["result"] == "TO" else s5_metrics["total_time"]
    total_cheetah = timeout if cheetah["result"] == "TO" else cheetah["total_time"]
    speedup = -1.0
    if match is True and total_s5 > 0 and total_cheetah > 0:
        speedup = round(total_cheetah / total_s5, 3)

    cheetah_args = metadata.get("cheetah_args", [])
    if isinstance(cheetah_args, (list, tuple)):
        cheetah_args = " ".join(cheetah_args)
    formula_path = Path(formula_path)
    family = metadata.get("formula_family")
    if family is None:
        family = common.formula_family(formula_path)
    syntax = metadata.get("syntax")
    if syntax is None:
        syntax = common.formula_syntax(formula_path)

    return {
        "variant": variant,
        "manifest": metadata.get("manifest", ""),
        "cheetah_version": metadata.get("cheetah_version", ""),
        "algorithm": metadata.get("algorithm", ""),
        "formula_family": family,
        "syntax": syntax,
        "cheetah_args": cheetah_args,
        "instance": formula_path.name,
        "run": run_index,
        "res_s5": s5_metrics["result"],
        "res_cheetah": cheetah["result"],
        "cheetah_error": cheetah["error"],
        "cheetah_return_code": cheetah["return_code"],
        "match": match,
        "model_verified": s5_metrics["model_verified"],
        "worlds_s5": s5_metrics["worlds"],
        "worlds_cheetah": cheetah["worlds"],
        "parse_time_s5": s5_metrics["parse_time"],
        "nnf_time_s5": s5_metrics["nnf_time"],
        "dcc_time_s5": s5_metrics["dcc_time"],
        "translation_time_s5": s5_metrics["translation_time"],
        "solver_setup_time_s5": s5_metrics["solver_setup_time"],
        "to_sat_time_s5": s5_metrics["to_sat_time"],
        "z3_time_s5": s5_metrics["z3_time"],
        "verification_time_s5": s5_metrics["verification_time"],
        "sat_time_cheetah": cheetah["sat_time"],
        "total_time_s5": total_s5,
        "total_time_cheetah": total_cheetah,
        "speedup_s5_vs_cheetah": speedup,
    }


def run_task(task, args, manifest, env):
    variant, formula_path, run_index = task
    syntax = common.formula_syntax(formula_path)
    s5_metrics = run_s5(
        SOLVER_SCRIPT,
        formula_path,
        syntax,
        args.timeout,
        extra_args=common.solver_cli_flags(args),
    )
    cheetah = run_cheetah(
        args.cheetah_bin,
        formula_path,
        variant["args"],
        args.timeout,
        env=env,
        docker_image=args.cheetah_docker_image,
    )
    metadata = {
        "manifest": manifest["id"],
        "cheetah_version": manifest["cheetah_version"],
        "algorithm": variant["algorithm"],
        "formula_family": common.formula_family(formula_path, args.folder),
        "syntax": syntax,
        "cheetah_args": variant["args"],
    }
    return build_row(
        variant["name"],
        formula_path,
        run_index,
        s5_metrics,
        cheetah,
        args.timeout,
        metadata=metadata,
    )


def load_output_rows(output_path):
    if not output_path.exists() or output_path.stat().st_size == 0:
        return []
    with output_path.open(newline="", encoding="utf-8") as csv_file:
        return list(csv.DictReader(csv_file))


def load_completed(output_path):
    return {
        (
            row.get("manifest", ""),
            row.get("variant", ""),
            row["instance"],
            str(row["run"]),
        )
        for row in load_output_rows(output_path)
    }


def output_has_expected_schema(output_path):
    if not output_path.exists() or output_path.stat().st_size == 0:
        return True
    with output_path.open(newline="", encoding="utf-8") as csv_file:
        reader = csv.reader(csv_file)
        header = next(reader, [])
    return header == CSV_FIELDS


def parse_arguments():
    root_dir = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, required=True)
    parser.add_argument(
        "--cheetah-bin",
        type=Path,
        required=True,
        help="Cheetah binary or the directory containing it",
    )
    parser.add_argument(
        "--variant",
        action="append",
        default=[],
        help="Manifest variant to run (repeat for multiple variants)",
    )
    parser.add_argument(
        "--ld-library-path",
        dest="ld_library_paths",
        action="append",
        type=Path,
        default=[],
        help="Library directory for libpython2.7 (repeat for multiple paths)",
    )
    parser.add_argument(
        "--cheetah-docker-image",
        help="Run Cheetah from this Docker image instead of on the host",
    )
    common.add_solver_optimization_args(parser)
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--timeout", type=float, default=300.0)
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
    )
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    if args.output is None:
        tag = common.solver_config_tag(args)
        filename = f"cheetah_vs_s5_{tag}.csv" if tag else "cheetah_vs_s5.csv"
        args.output = root_dir / "results" / "raw" / filename
    if args.runs < 1:
        parser.error("--runs must be at least 1")
    if args.timeout <= 0:
        parser.error("--timeout must be positive")
    if args.workers < 1:
        parser.error("--workers must be at least 1")
    return args


def main():
    args = parse_arguments()
    try:
        manifest = load_manifest(DEFAULT_MANIFEST)
        variants = select_variants(
            manifest,
            requested=args.variant,
        )
        cheetah_bin = resolve_cheetah_binary(args.cheetah_bin, manifest)
        if not cheetah_bin.exists():
            raise SystemExit(f"Cheetah binary not found: {cheetah_bin}")
        if args.cheetah_docker_image:
            env = os.environ.copy()
        else:
            env = build_cheetah_env(args.ld_library_paths)
        warning = binary_checksum_warning(cheetah_bin, manifest)
        if warning:
            print(warning)
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc

    args.cheetah_bin = cheetah_bin
    formulas = common.list_formulas(args.folder)
    if not formulas:
        raise SystemExit(f"No formulas found in {args.folder}")

    args.output.parent.mkdir(parents=True, exist_ok=True)
    if args.resume and not output_has_expected_schema(args.output):
        raise SystemExit(
            f"{args.output} has an older or incompatible CSV schema; "
            "choose a new --output path"
        )
    completed = load_completed(args.output) if args.resume else set()
    if not args.resume or not args.output.exists() or args.output.stat().st_size == 0:
        with args.output.open("w", newline="", encoding="utf-8") as csv_file:
            csv.DictWriter(csv_file, fieldnames=CSV_FIELDS).writeheader()

    tasks = [
        (variant, formula, run_index)
        for variant in variants
        for formula in formulas
        for run_index in range(1, args.runs + 1)
        if (
            manifest["id"],
            variant["name"],
            formula.name,
            str(run_index),
        )
        not in completed
    ]

    matches = comparable = mismatches = verified = 0
    with args.output.open("a", newline="", encoding="utf-8") as csv_file:
        writer = csv.DictWriter(csv_file, fieldnames=CSV_FIELDS)
        with ThreadPoolExecutor(max_workers=args.workers) as executor:
            futures = {
                executor.submit(run_task, task, args, manifest, env): task
                for task in tasks
            }
            for future in as_completed(futures):
                row = future.result()
                writer.writerow(row)
                csv_file.flush()
                if row["match"] != "":
                    comparable += 1
                    if row["match"]:
                        matches += 1
                    else:
                        mismatches += 1
                        print(
                            f"MISMATCH {row['instance']}: "
                            f"S5={row['res_s5']} "
                            f"Cheetah={row['res_cheetah']}"
                        )
                if row["model_verified"] is True:
                    verified += 1

    print(
        f"Comparable: {comparable}, matches: {matches}, "
        f"mismatches: {mismatches}, verified SAT models: {verified}"
    )


if __name__ == "__main__":
    main()
