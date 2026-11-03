"""
Benchmark script to compare S5cheetah (C++ executable) against KhSAT (s5_solver_dcc.py).
Parses outputs from both solvers, compares SAT/UNSAT soundness, generated Kripke worlds,
solver time, total execution time, and independent Kripke Model Verification for SAT.
"""

import argparse
import concurrent.futures
import csv
import functools
import multiprocessing
import os
import queue
import re
import statistics
import subprocess
import sys
import tempfile
import threading
import time

# Recursion limit extension for deep formula parsing
sys.setrecursionlimit(100000)

OUTPUT_DIR = "tiempos_comparacion"
if not os.path.exists(OUTPUT_DIR):
    os.makedirs(OUTPUT_DIR)

# Output parsing and CSV columns.
KHSAT_METRICS = {
    "Parse time:": ("parse_time", r"Parse time:\s*([0-9.]+)"),
    "NNF/Simplify time:": ("nnf_time", r"NNF/Simplify time:\s*([0-9.]+)"),
    "DCC time:": ("dcc_time", r"DCC time:\s*([0-9.]+)"),
    "SAT translation time:": (
        "translation_time",
        r"SAT translation time:\s*([0-9.]+)",
    ),
    "Z3 setup time:": ("solver_setup_time", r"Z3 setup time:\s*([0-9.]+)"),
    "To SAT time:": ("to_sat_time", r"To SAT time:\s*([0-9.]+)"),
    "Z3 time:": ("z3_time", r"Z3 time:\s*([0-9.]+)"),
    "Model verification time:": (
        "verification_time",
        r"Model verification time:\s*([0-9.]+)",
    ),
    "Total time:": ("total_time", r"Total time:\s*([0-9.]+)"),
}

CSV_FIELDS = [
    "status",
    "run",
    "khsat_stage",
    "khsat_stage_elapsed",
    "instance",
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

KHSAT_CSV_METRICS = {
    "parse_time": "parse_time_khsat",
    "nnf_time": "nnf_time_khsat",
    "dcc_time": "dcc_time_khsat",
    "translation_time": "translation_time_khsat",
    "solver_setup_time": "solver_setup_time_khsat",
    "to_sat_time": "to_sat_time_khsat",
    "z3_time": "z3_time_khsat",
    "verification_time": "verification_time_khsat",
}

_PROGRESS_QUEUE = None


# Solver output parsing.
def parse_khsat_line(line, result):
    """Update parsed KhSAT metrics from one line of its streamed output."""
    if line.startswith("Stage: "):
        result["khsat_stage"] = line[len("Stage: "):].strip()
        result["_stage_started_at"] = time.monotonic()
        result["_stage_elapsed"] = 0.0
        return

    if "DCC Worlds:" in line:
        match = re.search(r"DCC Worlds:\s*(\d+)", line)
        if match:
            result["worlds"] = int(match.group(1))
        return

    for label, (field, pattern) in KHSAT_METRICS.items():
        if label in line:
            match = re.search(pattern, line)
            if match:
                result[field] = float(match.group(1))
            return

    if "The formula is SAT." in line:
        result["result"] = "SAT"
    elif "The formula is unsat." in line:
        result["result"] = "UNSAT"
    elif "Model Checker: VERIFIED" in line:
        result["model_verified"] = True
    elif "Model Checker: FAILED" in line:
        result["model_verified"] = False


def parse_cheetah_output(output, result):
    """Parse Cheetah's verdict, worlds, and millisecond timing fields."""
    patterns = (
        ("possible worlds:", "worlds", r"possible worlds:\s*(\d+)", 1.0),
        (
            "Tran2SAT_time(ms):",
            "to_sat_time",
            r"Tran2SAT_time\(ms\):\s*([0-9.]+)",
            1000.0,
        ),
        (
            "SAT-Solver time",
            "sat_time",
            r"SAT-Solver time\s*:\s*([0-9.]+)\s*ms",
            1000.0,
        ),
        (
            "Total_time(ms):",
            "total_time",
            r"Total_time\(ms\):\s*([0-9.]+)",
            1000.0,
        ),
    )
    for line in output.splitlines():
        for marker, field, pattern, divisor in patterns:
            if marker in line:
                match = re.search(pattern, line)
                if match:
                    value = float(match.group(1)) / divisor
                    result[field] = int(value) if field == "worlds" else value
                break

        if "s UNSATISFIABLE" in line or "UNSATISFIABLE" in line:
            result["result"] = "UNSAT"
        elif "SATISFIABLE" in line:
            result["result"] = "SAT"


def empty_khsat_result():
    """Return defaults shared by successful and interrupted KhSAT runs."""
    return {
        "result": "ERR",
        "worlds": -1,
        "parse_time": -1.0,
        "nnf_time": -1.0,
        "dcc_time": -1.0,
        "translation_time": -1.0,
        "solver_setup_time": -1.0,
        "to_sat_time": -1.0,
        "z3_time": -1.0,
        "verification_time": -1.0,
        "total_time": -1.0,
        "model_verified": None,
        "khsat_stage": "",
        "_stage_started_at": None,
        "_stage_elapsed": -1.0,
    }


# Solver execution.
def run_khsat(
    solver_path, instance_path, timeout, encoding="direct", progress_callback=None
):
    """
    Executes Python s5_solver_dcc.py on a formula instance.
    Returns a dictionary with parsed metrics or TIMEOUT/ERROR status.
    """
    res = empty_khsat_result()

    cmd = [
        sys.executable,
        solver_path,
        "--intohylo",
        "--encoding",
        encoding,
        "-f",
        instance_path,
    ]

    try:
        process = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )

        output_lines = queue.Queue()

        def read_output():
            # A reader thread prevents the child from blocking on a full stdout pipe.
            try:
                for output_line in process.stdout:
                    output_lines.put(output_line)
            finally:
                output_lines.put(None)

        reader = threading.Thread(target=read_output, daemon=True)
        reader.start()
        timed_out = threading.Event()

        def stop_process():
            if process.poll() is None:
                try:
                    process.kill()
                    timed_out.set()
                except ProcessLookupError:
                    pass

        timer = threading.Timer(timeout, stop_process)
        timer.start()

        for line in iter(output_lines.get, None):
            parse_khsat_line(line, res)
            if progress_callback:
                progress_callback(dict(res), False)

        # Preserve metrics already received if the process is killed or errors.
        timer.cancel()
        reader.join()
        process.wait()
        if timed_out.is_set():
            res["result"] = "TO"
            res["total_time"] = float(timeout)
        elif process.returncode != 0:
            res["result"] = "ERR"
        if res["_stage_started_at"] is not None:
            res["_stage_elapsed"] = time.monotonic() - res["_stage_started_at"]
            res["_stage_started_at"] = None
        if progress_callback:
            progress_callback(dict(res), True)
        return res
    except Exception as e:
        print(f"Error running KhSAT on {os.path.basename(instance_path)}: {e}")
        if res["_stage_started_at"] is not None:
            res["_stage_elapsed"] = time.monotonic() - res["_stage_started_at"]
            res["_stage_started_at"] = None
        if progress_callback:
            progress_callback(dict(res), True)
        return res


def run_cheetah(cheetah_bin, instance_path, timeout):
    """
    Executes Cheetah2.0 C++ executable on a formula instance.
    Parses outputs (converting ms to seconds).
    """
    res = {
        "result": "ERR",
        "worlds": -1,
        "to_sat_time": -1.0,
        "sat_time": -1.0,
        "total_time": -1.0,
        "error": "",
        "return_code": None,
    }

    cmd = [cheetah_bin, instance_path]
    env = os.environ.copy()

    try:
        process = subprocess.run(
            cmd, timeout=timeout, capture_output=True, text=True, env=env
        )
        res["return_code"] = process.returncode

        parse_cheetah_output(process.stdout, res)

        if process.returncode != 0:
            res["error"] = (
                process.stderr.strip()
                or f"Cheetah exited with code {process.returncode}"
            )
        elif res["result"] == "ERR":
            res["error"] = (
                process.stderr.strip()
                or "Cheetah output did not contain a recognized SAT/UNSAT verdict"
            )
        return res

    except subprocess.TimeoutExpired:
        res["result"] = "TO"
        res["total_time"] = float(timeout)
        return res
    except Exception as e:
        res["error"] = str(e)
        print(
            f"Error running Cheetah on {os.path.basename(instance_path)}: {e}"
        )
        return res


# Per-run comparison and formula-level summary.
def publish_run_progress(callback, run_index, values):
    """Send one CSV-row update to the main thread."""
    if callback:
        callback(run_index, values)


def build_run_row(filename, run_index, khsat, cheetah, timeout):
    """Build the final CSV values for one KhSAT/Cheetah execution pair."""
    # None means verdicts cannot be compared; only SAT-vs-UNSAT is a mismatch.
    match = None
    valid_results = ("SAT", "UNSAT")
    if khsat["result"] in valid_results and cheetah["result"] in valid_results:
        match = khsat["result"] == cheetah["result"]

    if cheetah["result"] == "ERR":
        print(
            f"Cheetah failed on {filename} (run {run_index}, "
            f"exit {cheetah['return_code']}): {cheetah['error']}"
        )
    if match is False:
        print(
            f"\n⚠️ MISMATCH in {filename} (run {run_index}): "
            f"KhSAT={khsat['result']} vs Cheetah={cheetah['result']}\n"
        )

    total_khsat = timeout if khsat["result"] == "TO" else khsat["total_time"]
    total_cheetah = timeout if cheetah["result"] == "TO" else cheetah["total_time"]
    speedup = -1.0
    if match is not None and total_khsat > 0 and total_cheetah > 0:
        speedup = round(total_cheetah / total_khsat, 3)

    return {
        "status": "DONE",
        "run": run_index,
        "khsat_stage": khsat["khsat_stage"] or "Complete",
        "khsat_stage_elapsed": max(0.0, khsat["_stage_elapsed"]),
        "instance": filename,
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


def run_single_comparison(
    filename,
    run_index,
    directory,
    cheetah_bin,
    solver_path,
    encoding,
    timeout,
    progress_callback,
):
    """Run KhSAT then Cheetah once, reporting KhSAT stage progress as it arrives."""
    instance_path = os.path.join(directory, filename)
    publish_run_progress(
        progress_callback,
        run_index,
        {"status": "RUNNING", "instance": filename, "run": run_index},
    )

    def report_khsat_progress(metrics, finished=False):
        progress = {
            "status": "RUNNING",
            "res_khsat": (
                metrics["result"]
                if finished or metrics["result"] != "ERR"
                else ""
            ),
            "khsat_stage": metrics["khsat_stage"],
            "khsat_stage_elapsed": metrics["_stage_elapsed"],
            "_stage_started_at": metrics["_stage_started_at"],
            "worlds_khsat": metrics["worlds"],
        }
        progress.update(
            {
                column: metrics[key]
                for key, column in KHSAT_CSV_METRICS.items()
            }
        )
        progress["total_time_khsat"] = (
            timeout if metrics["result"] == "TO" else metrics["total_time"]
        )
        publish_run_progress(progress_callback, run_index, progress)

    khsat = run_khsat(
        solver_path,
        instance_path,
        timeout,
        encoding=encoding,
        progress_callback=report_khsat_progress,
    )
    cheetah = run_cheetah(cheetah_bin, instance_path, timeout)
    row = build_run_row(filename, run_index, khsat, cheetah, timeout)
    publish_run_progress(progress_callback, run_index, row)
    return khsat, cheetah, row["match"]


def aggregate_metric(runs, metric, timeout):
    """Use a failed run's metric, or the median when all runs have verdicts."""
    failed_run = next(
        (run for run in runs if run["result"] not in ("SAT", "UNSAT")), None
    )
    if failed_run:
        value = failed_run[metric]
        if metric == "total_time" and failed_run["result"] == "TO":
            value = timeout
        return round(value, 6) if value >= 0 else -1.0

    values = [run[metric] for run in runs if run[metric] >= 0]
    return round(statistics.median(values), 6) if values else -1.0


def combined_result(runs):
    """Return ERR/TO if any repetition failed, otherwise its SAT/UNSAT verdict."""
    results = [run["result"] for run in runs]
    if "ERR" in results:
        return "ERR"
    if "TO" in results:
        return "TO"
    return results[0]


def aggregate_formula(filename, khsat_runs, cheetah_runs, timeout):
    """Summarize repeated solver runs for the console report."""
    khsat_result = combined_result(khsat_runs)
    cheetah_result = combined_result(cheetah_runs)
    match = None
    if khsat_result in ("SAT", "UNSAT") and cheetah_result in ("SAT", "UNSAT"):
        match = khsat_result == cheetah_result

    khsat_total = aggregate_metric(khsat_runs, "total_time", timeout)
    cheetah_total = aggregate_metric(cheetah_runs, "total_time", timeout)
    speedup = -1.0
    if match is not None and khsat_total > 0 and cheetah_total > 0:
        speedup = round(cheetah_total / khsat_total, 3)

    return {
        "instance": filename,
        "match": match,
        "model_verified": khsat_runs[0]["model_verified"],
        "total_time_khsat": khsat_total,
        "total_time_cheetah": cheetah_total,
        "speedup_khsat_vs_cheetah": speedup,
    }


def process_single_file(
    filename,
    directory_path,
    cheetah_bin,
    solver_path,
    encoding,
    runs,
    timeout,
    progress_callback=None,
):
    """Run each repetition and return its per-formula console summary."""
    khsat_runs = []
    cheetah_runs = []

    for run_index in range(1, runs + 1):
        khsat, cheetah, _ = run_single_comparison(
            filename,
            run_index,
            directory_path,
            cheetah_bin,
            solver_path,
            encoding,
            timeout,
            progress_callback,
        )
        khsat_runs.append(khsat)
        cheetah_runs.append(cheetah)

    return aggregate_formula(filename, khsat_runs, cheetah_runs, timeout)


def initialize_worker(progress_queue):
    """Make the parent-owned progress queue available to each worker process."""
    global _PROGRESS_QUEUE
    _PROGRESS_QUEUE = progress_queue


def publish_worker_progress(filename, run_index, row):
    """Forward a worker update to the parent process for CSV checkpointing."""
    if _PROGRESS_QUEUE is None:
        raise RuntimeError("Benchmark progress queue was not initialized")
    _PROGRESS_QUEUE.put((filename, run_index, row))


def process_file_worker(
    filename, formulas_dir, cheetah_bin, solver_path, encoding, runs, timeout
):
    """Process one formula and send its progress events to the parent process."""
    if _PROGRESS_QUEUE is None:
        raise RuntimeError("Benchmark progress queue was not initialized")

    callback = functools.partial(publish_worker_progress, filename)
    return process_single_file(
        filename,
        formulas_dir,
        cheetah_bin,
        solver_path,
        encoding,
        runs,
        timeout,
        callback,
    )


# CSV checkpointing and benchmark orchestration.
def write_csv_snapshot(csv_filename, fieldnames, rows):
    """Atomically replace the CSV so an interrupted write cannot corrupt it."""
    output_dir = os.path.dirname(os.path.abspath(csv_filename))
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            newline="",
            encoding="utf-8",
            dir=output_dir,
            delete=False,
        ) as temp_file:
            temp_path = temp_file.name
            writer = csv.DictWriter(temp_file, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(rows)
            temp_file.flush()
            os.fsync(temp_file.fileno())
        os.replace(temp_path, csv_filename)
    finally:
        if temp_path and os.path.exists(temp_path):
            os.unlink(temp_path)


def parse_arguments():
    """Parse and validate command-line options."""
    parser = argparse.ArgumentParser(
        description="Run S5cheetah vs KhSAT comparison on benchmark formulas."
    )
    parser.add_argument(
        "--folder",
        type=str,
        default="formulasCheetahS5",
        help="Folder containing formulas (relative to project root or absolute)",
    )
    parser.add_argument(
        "--cheetah-bin",
        type=str,
        default="./Cheetah2.0",
        help="Path to Cheetah2.0 executable",
    )
    parser.add_argument(
        "--solver-script",
        type=str,
        default="s5_solver_dcc.py",
        help="Path to KhSAT DCC solver script",
    )
    parser.add_argument(
        "--encoding",
        choices=("direct", "constraints"),
        default="direct",
        help="KhSAT SAT encoding (default: direct)",
    )
    parser.add_argument(
        "--runs",
        type=int,
        default=1,
        help="Executions per formula; each execution gets its own CSV row",
    )
    parser.add_argument(
        "--timeout", type=int, default=300, help="Timeout in seconds per solver run"
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=1,
        help="Formulas to process concurrently (default: 1 to limit memory use)",
    )
    args = parser.parse_args()
    if args.runs < 1:
        parser.error("--runs must be at least 1")
    if args.timeout < 1:
        parser.error("--timeout must be at least 1")
    if args.workers < 1:
        parser.error("--workers must be at least 1")
    return args


def resolve_benchmark_inputs(args):
    """Resolve paths and return the input files in deterministic order."""
    base_dir = os.path.dirname(os.path.abspath(__file__))
    root_dir = os.path.abspath(os.path.join(base_dir, "../.."))
    formulas_dir = resolve_path(root_dir, args.folder)
    solver_path = resolve_path(root_dir, args.solver_script)
    cheetah_bin = resolve_path(root_dir, args.cheetah_bin)

    required_paths = (
        (formulas_dir, "Formulas directory"),
        (solver_path, "Solver script"),
        (cheetah_bin, "Cheetah binary"),
    )
    for path, label in required_paths:
        if not os.path.exists(path):
            print(f"❌ Error: {label} not found at {path}")
            sys.exit(1)

    files = sorted(
        f
        for f in os.listdir(formulas_dir)
        if f.endswith(".s5") or f.endswith(".intohylo")
    )
    if not files:
        print(f"No .s5 or .intohylo benchmark files found in {formulas_dir}")
        sys.exit(1)
    return formulas_dir, solver_path, cheetah_bin, files


def resolve_path(root_dir, path):
    """Resolve absolute paths as-is and relative paths from the project root."""
    if os.path.isabs(path):
        return path
    return os.path.abspath(os.path.join(root_dir, path))


def empty_csv_row(filename, run_index):
    """Create the initial, not-yet-started CSV row for one repetition."""
    row = {field: -1.0 for field in CSV_FIELDS}
    row.update(
        status="PENDING",
        run=run_index,
        instance=filename,
        khsat_stage="",
        res_khsat="",
        res_cheetah="",
        cheetah_error="",
        cheetah_return_code="",
        match="",
        model_verified="",
        worlds_khsat=-1,
        worlds_cheetah=-1,
    )
    return row


def apply_progress_event(event, rows_by_run, stage_start_times):
    """Apply one worker update and report whether it requires an immediate save."""
    filename, run_index, update = event
    row_key = (filename, run_index)
    row = rows_by_run[row_key]
    previous_stage = row["khsat_stage"].split(" (", 1)[0]
    previous_status = row["status"]

    stage_started_at = update.pop("_stage_started_at", None)
    if stage_started_at is None:
        stage_start_times.pop(row_key, None)
    else:
        stage_start_times[row_key] = stage_started_at
    row.update(update)

    current_stage = row["khsat_stage"].split(" (", 1)[0]
    return current_stage != previous_stage or row["status"] != previous_status


def save_csv_checkpoint(csv_filename, rows_by_run, stage_start_times):
    """Persist all started rows and refresh elapsed time for active stages."""
    now = time.monotonic()
    for row_key, started_at in stage_start_times.items():
        rows_by_run[row_key]["khsat_stage_elapsed"] = round(now - started_at, 6)

    visible_rows = (
        row for row in rows_by_run.values() if row["status"] != "PENDING"
    )
    write_csv_snapshot(csv_filename, CSV_FIELDS, visible_rows)


def update_summary(summary, counters):
    """Accumulate comparable verdicts, verified models, and timing wins."""
    if summary["match"] is not None:
        counters["comparable"] += 1
        if summary["match"]:
            counters["matches"] += 1
        else:
            counters["mismatches"] += 1

    if summary["model_verified"] is True:
        counters["verified"] += 1

    khsat_time = summary["total_time_khsat"]
    cheetah_time = summary["total_time_cheetah"]
    if summary["match"] is True and khsat_time > 0 and cheetah_time > 0:
        winner = "khsat_wins" if khsat_time < cheetah_time else "cheetah_wins"
        counters[winner] += 1


def submit_available_formulas(
    executor,
    files_to_submit,
    pending,
    futures,
    max_workers,
    formulas_dir,
    cheetah_bin,
    solver_path,
    args,
    failed_formulas,
):
    """Keep only max_workers formulas in flight and record submission failures."""
    failed_count = 0
    while len(pending) < max_workers:
        filename = next(files_to_submit, None)
        if filename is None:
            break
        try:
            future = executor.submit(
                process_file_worker,
                filename,
                formulas_dir,
                cheetah_bin,
                solver_path,
                args.encoding,
                args.runs,
                args.timeout,
            )
        except Exception as exc:
            print(f"Could not start benchmark for {filename}: {exc}")
            failed_formulas.add(filename)
            failed_count += 1
            continue
        futures[future] = filename
        pending.add(future)
    return failed_count


def run_benchmark(files, formulas_dir, cheetah_bin, solver_path, args, csv_filename):
    """Run formulas and checkpoint per-run CSV rows until every worker finishes."""
    rows_by_run = {
        (filename, run_index): empty_csv_row(filename, run_index)
        for filename in files
        for run_index in range(1, args.runs + 1)
    }
    write_csv_snapshot(csv_filename, CSV_FIELDS, ())

    multiprocessing_context = multiprocessing.get_context()
    progress_events = multiprocessing_context.Queue()
    stage_start_times = {}
    counters = {
        "comparable": 0,
        "matches": 0,
        "mismatches": 0,
        "verified": 0,
        "khsat_wins": 0,
        "cheetah_wins": 0,
    }
    failed_formulas = set()
    last_checkpoint = time.monotonic()
    completed_count = 0
    files_to_submit = iter(files)

    with concurrent.futures.ProcessPoolExecutor(
        max_workers=args.workers,
        mp_context=multiprocessing_context,
        initializer=initialize_worker,
        initargs=(progress_events,),
    ) as executor:
        futures = {}
        pending = set()
        completed_count += submit_available_formulas(
            executor,
            files_to_submit,
            pending,
            futures,
            args.workers,
            formulas_dir,
            cheetah_bin,
            solver_path,
            args,
            failed_formulas,
        )

        while pending:
            checkpoint_needed = False
            try:
                while True:
                    event = progress_events.get(timeout=0.1)
                    checkpoint_needed |= apply_progress_event(
                        event, rows_by_run, stage_start_times
                    )
            except queue.Empty:
                pass

            completed = [future for future in pending if future.done()]
            for future in completed:
                filename = futures[future]
                try:
                    update_summary(future.result(), counters)
                except Exception as exc:
                    print(f"Benchmark failed for {filename}: {exc}")
                    failed_formulas.add(filename)

                pending.remove(future)
                completed_count += 1
                if completed_count % 5 == 0 or completed_count == len(files):
                    progress = (completed_count / len(files)) * 100
                    print(
                        f"Progress: {round(progress, 1)}% ({completed_count}/{len(files)})"
                    )

            submission_failures = submit_available_formulas(
                executor,
                files_to_submit,
                pending,
                futures,
                args.workers,
                formulas_dir,
                cheetah_bin,
                solver_path,
                args,
                failed_formulas,
            )
            completed_count += submission_failures

            now = time.monotonic()
            save_checkpoint = (
                bool(completed)
                or checkpoint_needed
                or now - last_checkpoint >= 1.0
            )
            if save_checkpoint:
                save_csv_checkpoint(
                    csv_filename,
                    rows_by_run,
                    stage_start_times,
                )
                last_checkpoint = now

    # Worker processes flush their queue buffers when the executor shuts down.
    while True:
        try:
            event = progress_events.get_nowait()
        except queue.Empty:
            break
        apply_progress_event(event, rows_by_run, stage_start_times)

    for filename in failed_formulas:
        for run_index in range(1, args.runs + 1):
            failed_row = rows_by_run[(filename, run_index)]
            if failed_row["status"] != "DONE":
                failed_row["status"] = "ERROR"
                if not failed_row["res_khsat"]:
                    failed_row["res_khsat"] = "ERR"
    save_csv_checkpoint(csv_filename, rows_by_run, stage_start_times)
    progress_events.close()
    progress_events.join_thread()
    return counters


def print_summary(total_files, counters):
    """Print soundness and performance totals after all formulas finish."""
    print("\n" + "=" * 60)
    print(" SUMMARY RESULTS")
    print("=" * 60)
    print(f" Total formulas processed: {total_files}")
    print(
        f" Verdict Matches:          {counters['matches']}/{counters['comparable']} comparable"
    )
    print(f" Not comparable (TO/ERR):  {total_files - counters['comparable']}")
    print(f" SAT Models Verified:      {counters['verified']}")
    print(f" KhSAT Total Wins:         {counters['khsat_wins']}")
    print(f" Cheetah Total Wins:       {counters['cheetah_wins']}")
    if counters["mismatches"] > 0:
        print(f" ❌ Mismatches:            {counters['mismatches']}")
    elif counters["comparable"] > 0:
        print(" ✅ Soundness Verification: 100% Verdict Match")
    else:
        print(" ⚠️ No comparable SAT/UNSAT verdicts")
    print("=" * 60)


def main():
    """Configure paths, run the benchmark, and print its summary."""
    args = parse_arguments()
    formulas_dir, solver_path, cheetah_bin, files = resolve_benchmark_inputs(args)
    csv_filename = os.path.join(OUTPUT_DIR, "cheetah_vs_khsat.csv")

    print("🚀 Starting benchmark comparison:")
    print(f" - Formulas folder: {formulas_dir} ({len(files)} files)")
    print(f" - KhSAT script:    {solver_path}")
    print(f" - KhSAT encoding:  {args.encoding}")
    print(f" - Cheetah binary:  {cheetah_bin}")
    print(f" - Concurrent formulas: {args.workers}")
    print(f" - Output CSV:       {csv_filename}\n")

    counters = run_benchmark(
        files, formulas_dir, cheetah_bin, solver_path, args, csv_filename
    )
    print_summary(len(files), counters)


if __name__ == "__main__":
    main()
