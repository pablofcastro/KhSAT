#!/usr/bin/env python3
"""Compare KhSAT against Cheetah on S5 benchmark formulas.

Cheetah flags and algorithm modes are described by versioned JSON manifests in
``bench/cheetah_variants/``. Results record the formula family and syntax and a
grouped summary is produced automatically (optionally written to CSV).
"""

import argparse
import csv
import hashlib
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from . import common

MANIFEST_DIR = Path(__file__).with_name("cheetah_variants")
DEFAULT_MANIFEST = MANIFEST_DIR / "v2.0.json"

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
    "res_khsat",
    "res_cheetah",
    "cheetah_error",
    "cheetah_return_code",
    "match",
    "model_verified",
    "worlds_khsat",
    "worlds_cheetah",
    "parse_time_khsat",
    "nnf_time_khsat",
    "dcc_time_khsat",
    "translation_time_khsat",
    "solver_setup_time_khsat",
    "to_sat_time_khsat",
    "z3_time_khsat",
    "verification_time_khsat",
    "sat_time_cheetah",
    "total_time_khsat",
    "total_time_cheetah",
    "speedup_khsat_vs_cheetah",
]

SUMMARY_FIELDS = [
    "manifest",
    "variant",
    "algorithm",
    "formula_family",
    "syntax",
    "runs",
    "comparable",
    "matches",
    "mismatches",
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
    "median_total_time_cheetah",
    "median_speedup",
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
        requires = spec.get("requires", [])
        if not isinstance(requires, list) or not all(
            isinstance(item, str) for item in requires
        ):
            raise ValueError(f"Variant {name!r} requires must be a list of strings")
    if "flags" in data and not isinstance(data["flags"], dict):
        raise ValueError("Cheetah manifest flags must be an object")
    return data


def select_variants(manifest, requested=None, all_variants=False, extra_args=None):
    """Resolve requested manifest variants, including merged extra flags."""
    if all_variants:
        names = list(manifest["variants"])
    else:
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
                "args": [*spec.get("args", []), *(extra_args or [])],
                "requires": list(spec.get("requires", [])),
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


def build_cheetah_env(ld_library_paths=None, python2_bin=None):
    """Build the subprocess environment for running Cheetah on the host."""
    env = os.environ.copy()
    library_paths = [str(Path(path).resolve()) for path in ld_library_paths or []]
    if python2_bin:
        python2_path = Path(python2_bin).resolve()
        if not python2_path.exists():
            raise ValueError(f"Python 2 binary not found: {python2_path}")
        inferred_lib = python2_path.parent.parent / "lib"
        if inferred_lib.is_dir():
            library_paths.append(str(inferred_lib))
        env["PATH"] = (
            str(python2_path.parent)
            + os.pathsep
            + env.get("PATH", "")
        )
    existing_library_path = env.get("LD_LIBRARY_PATH", "")
    if existing_library_path:
        library_paths.append(existing_library_path)
    if library_paths:
        env["LD_LIBRARY_PATH"] = os.pathsep.join(library_paths)
    return env


def python2_available(env):
    executable = shutil.which("python", path=env.get("PATH", ""))
    if executable is None:
        return False
    try:
        process = subprocess.run(
            [
                executable,
                "-c",
                "import sys; raise SystemExit(0 if sys.version_info[0] == 2 else 1)",
            ],
            capture_output=True,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return process.returncode == 0


def validate_runtime(variants, env, docker_image):
    needs_python2 = any("python2.7" in variant["requires"] for variant in variants)
    if needs_python2 and not docker_image and not python2_available(env):
        names = ", ".join(
            variant["name"]
            for variant in variants
            if "python2.7" in variant["requires"]
        )
        raise ValueError(
            f"Variant(s) {names} require Python 2.7 for rc2.py; "
            "pass --python2-bin /path/to/python2.7"
        )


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


def run_khsat(solver_script, formula_path, syntax, encoding, timeout):
    command = [
        sys.executable,
        str(solver_script),
        "-f",
        str(formula_path),
        "--encoding",
        encoding,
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
        metrics = common.parse_khsat_output(process.stdout)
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


def build_row(variant, formula_path, run_index, khsat, cheetah, timeout, metadata=None):
    metadata = metadata or {}
    verdicts = ("SAT", "UNSAT")
    match = ""
    if khsat["result"] in verdicts and cheetah["result"] in verdicts:
        match = khsat["result"] == cheetah["result"]

    total_khsat = timeout if khsat["result"] == "TO" else khsat["total_time"]
    total_cheetah = timeout if cheetah["result"] == "TO" else cheetah["total_time"]
    speedup = -1.0
    if match is True and total_khsat > 0 and total_cheetah > 0:
        speedup = round(total_cheetah / total_khsat, 3)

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
        "res_khsat": khsat["result"],
        "res_cheetah": cheetah["result"],
        "cheetah_error": cheetah["error"],
        "cheetah_return_code": cheetah["return_code"],
        "match": match,
        "model_verified": khsat["model_verified"],
        "worlds_khsat": khsat["worlds"],
        "worlds_cheetah": cheetah["worlds"],
        "parse_time_khsat": khsat["parse_time"],
        "nnf_time_khsat": khsat["nnf_time"],
        "dcc_time_khsat": khsat["dcc_time"],
        "translation_time_khsat": khsat["translation_time"],
        "solver_setup_time_khsat": khsat["solver_setup_time"],
        "to_sat_time_khsat": khsat["to_sat_time"],
        "z3_time_khsat": khsat["z3_time"],
        "verification_time_khsat": khsat["verification_time"],
        "sat_time_cheetah": cheetah["sat_time"],
        "total_time_khsat": total_khsat,
        "total_time_cheetah": total_cheetah,
        "speedup_khsat_vs_cheetah": speedup,
    }


def run_task(task, args, manifest, env):
    variant, formula_path, run_index = task
    syntax = common.formula_syntax(formula_path, args.syntax)
    khsat = run_khsat(
        args.solver_script, formula_path, syntax, args.encoding, args.timeout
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
        khsat,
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


def _as_float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _median(values):
    return round(statistics.median(values), 6) if values else -1.0


def group_summary(rows):
    """Aggregate comparison rows by manifest, variant, family, and syntax."""
    groups = {}
    for row in rows:
        key = (
            row.get("manifest", ""),
            row.get("variant", ""),
            row.get("algorithm", ""),
            row.get("formula_family", ""),
            row.get("syntax", ""),
        )
        group = groups.setdefault(
            key,
            {
                "runs": 0,
                "comparable": 0,
                "matches": 0,
                "mismatches": 0,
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
            },
        )
        group["runs"] += 1
        match = str(row.get("match", "")).lower()
        if match == "true":
            group["comparable"] += 1
            group["matches"] += 1
        elif match == "false":
            group["comparable"] += 1
            group["mismatches"] += 1
        if str(row.get("model_verified", "")).lower() == "true":
            group["verified_models"] += 1

        khsat_result = row.get("res_khsat", "")
        if khsat_result == "SAT":
            group["khsat_sat"] += 1
        elif khsat_result == "UNSAT":
            group["khsat_unsat"] += 1
        elif khsat_result == "TO":
            group["khsat_timeout"] += 1
        else:
            group["khsat_error"] += 1

        cheetah_result = row.get("res_cheetah", "")
        if cheetah_result == "SAT":
            group["cheetah_sat"] += 1
        elif cheetah_result == "UNSAT":
            group["cheetah_unsat"] += 1
        elif cheetah_result == "TO":
            group["cheetah_timeout"] += 1
        else:
            group["cheetah_error"] += 1

        khsat_time = _as_float(row.get("total_time_khsat"))
        if khsat_time is not None and khsat_time >= 0:
            group["khsat_times"].append(khsat_time)
        cheetah_time = _as_float(row.get("total_time_cheetah"))
        if cheetah_time is not None and cheetah_time >= 0:
            group["cheetah_times"].append(cheetah_time)
        speedup = _as_float(row.get("speedup_khsat_vs_cheetah"))
        if speedup is not None and speedup >= 0:
            group["speedups"].append(speedup)

    summary = []
    for key in sorted(groups):
        manifest, variant, algorithm, family, syntax = key
        group = groups[key]
        summary.append(
            {
                "manifest": manifest,
                "variant": variant,
                "algorithm": algorithm,
                "formula_family": family,
                "syntax": syntax,
                "runs": group["runs"],
                "comparable": group["comparable"],
                "matches": group["matches"],
                "mismatches": group["mismatches"],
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
                "median_total_time_cheetah": _median(group["cheetah_times"]),
                "median_speedup": _median(group["speedups"]),
            }
        )
    return summary


def write_summary(path, summary):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as csv_file:
        writer = csv.DictWriter(csv_file, fieldnames=SUMMARY_FIELDS)
        writer.writeheader()
        writer.writerows(summary)


def print_summary(summary):
    if not summary:
        return
    print("Grouped results by variant, family, and syntax:")
    print("\t".join(SUMMARY_FIELDS))
    for row in summary:
        print("\t".join(str(row[field]) for field in SUMMARY_FIELDS))


def parse_arguments():
    root_dir = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path)
    parser.add_argument(
        "--cheetah-bin",
        type=Path,
        help="Cheetah binary or the directory containing it",
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=DEFAULT_MANIFEST,
        help="Versioned Cheetah variant manifest (default: v2.0.json)",
    )
    parser.add_argument(
        "--list-variants",
        action="store_true",
        help="List manifest variants and exit",
    )
    parser.add_argument(
        "--variant",
        action="append",
        default=[],
        help="Manifest variant to run (repeat for multiple variants)",
    )
    parser.add_argument(
        "--all-variants",
        action="store_true",
        help="Run every variant declared in the manifest",
    )
    parser.add_argument(
        "--solver-script", type=Path, default=root_dir / "s5_solver_dcc.py"
    )
    parser.add_argument(
        "--cheetah-arg",
        dest="cheetah_args",
        action="append",
        default=[],
        help="Extra argument appended to every selected Cheetah variant",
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
        "--python2-bin",
        type=Path,
        help="Python 2.7 executable; its directory is prepended to PATH",
    )
    parser.add_argument(
        "--cheetah-docker-image",
        help="Run Cheetah from this Docker image instead of on the host",
    )
    parser.add_argument(
        "--encoding", choices=("direct", "constraints"), default="direct"
    )
    parser.add_argument(
        "--syntax", choices=("auto", "s5", "intohylo"), default="auto"
    )
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--timeout", type=float, default=300.0)
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument(
        "--output",
        type=Path,
        default=root_dir / "results" / "raw" / "cheetah_vs_khsat.csv",
    )
    parser.add_argument(
        "--summary-output",
        type=Path,
        help="Optional CSV path for grouped comparison summary",
    )
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    if args.runs < 1:
        parser.error("--runs must be at least 1")
    if args.timeout <= 0:
        parser.error("--timeout must be positive")
    if args.workers < 1:
        parser.error("--workers must be at least 1")
    if not args.list_variants:
        if args.folder is None:
            parser.error("--folder is required")
        if args.cheetah_bin is None:
            parser.error("--cheetah-bin is required")
    return args


def main():
    args = parse_arguments()
    try:
        manifest = load_manifest(args.manifest)
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc

    if args.list_variants:
        print(f"{manifest['id']} ({'variants'})")
        for name, spec in manifest["variants"].items():
            args_text = " ".join(spec.get("args", [])) or "(none)"
            requires = ", ".join(spec.get("requires", [])) or "-"
            print(
                f"{name}\t{spec.get('algorithm', 'solve')}\t"
                f"requires={requires}\targs={args_text}\t"
                f"{spec.get('description', '')}"
            )
        return

    try:
        variants = select_variants(
            manifest,
            requested=args.variant,
            all_variants=args.all_variants,
            extra_args=args.cheetah_args,
        )
        cheetah_bin = resolve_cheetah_binary(args.cheetah_bin, manifest)
        if not cheetah_bin.exists():
            raise SystemExit(f"Cheetah binary not found: {cheetah_bin}")
        if args.cheetah_docker_image:
            env = os.environ.copy()
        else:
            env = build_cheetah_env(args.ld_library_paths, args.python2_bin)
            validate_runtime(variants, env, args.cheetah_docker_image)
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
                            f"KhSAT={row['res_khsat']} "
                            f"Cheetah={row['res_cheetah']}"
                        )
                if row["model_verified"] is True:
                    verified += 1

    print(
        f"Comparable: {comparable}, matches: {matches}, "
        f"mismatches: {mismatches}, verified SAT models: {verified}"
    )
    summary = group_summary(load_output_rows(args.output))
    print_summary(summary)
    if args.summary_output:
        write_summary(args.summary_output, summary)
        print(f"Summary written to {args.summary_output}")


if __name__ == "__main__":
    main()
