# S5 Solver with DCC

A SAT solver for S5 with DCC (Diamond Conflict Coloring) and IWB (Incremental World Bound).

## Requirements

- `Python >3.0`
- `Lark library for python`
- `z3 library for python`

Install them with :
```bash
pip install lark 
```

and
```bash
pip install z3-solver
```

> Note: In some system you have to use the command `python3` and `pip3` instead of `python` and `pip`.

## Ubuntu
In UBUNTU and other Linux distributions you can also install them using `apt-get`, for instance:

For installing Lark:
```bash
sudo apt install python3-lark
```


For installing Z3:
```bash
sudo apt install python3-z3
```


## Formula syntax

The solver accepts formulas in two formats.

### S5 format

This is the default format; do not pass `--intohylo`.

- `E` means diamond and `A` means box: `E x`, `A x`.
- `~` means negation, `&` conjunction, and `|` disjunction.
- Parentheses can be used to group expressions. The constants `true` and `false` are also supported.
- `|` has higher precedence than `&`. For example, `x | y & z` is interpreted as `(x | y) & z`.
- Variable names start with a lowercase letter or `_`, followed by lowercase letters, digits, or `_`.

Examples:

```text
E x
A (x | ~y)
E E x
```

### IntoHylo format

Pass `--intohylo` to use this format. Formulas must be enclosed by `begin` and `end`.

- `<r1>` means diamond and `[r1]` means box.
- `~`, `&`, `|`, parentheses, `true`, and `false` are supported.
- Implication (`->`) and equivalence (`<->`) are also supported.
- Variables must be `p` followed by one or more digits, such as `p1` or `p23`.
- Relation labels must be `r` followed by one or more digits, such as `r1`.
- `|` has higher precedence than `&`, as in the S5 format. For example, `p1 | p2 & p3` is interpreted as `(p1 | p2) & p3`. Use parentheses to make the intended grouping clear.

Examples:

```text
begin <r1> p1 end
begin [r1] (p1 | ~p2) end
begin p1 -> <r1> p2 end
```

## Usage

First you have to go to the main folder. For example, if the main folder is KhSAT:

```bash
cd KhSAT
```


Now, from the command line you can execute:

```bash
python3 s5_solver_dcc.py
```


and you will see all the options for the solver. The direct encoding is used by default:

```bash
python3 s5_solver_dcc.py -i "E E x"
```

To use the constraint-based encoding instead, pass `--encoding constraints`:

```bash
python3 s5_solver_dcc.py --encoding constraints -i "E E x"
```

It can also be executed using the following command with the intohylo format:
```bash
python3 s5_solver_dcc.py --intohylo -i "begin <r1> <r1> p1 end"
```


This will check whether the S5 formula "E(E(X))" is SAT.

The solver also accepts files as inputs with the option -f. For example:

```bash
python3 s5_solver_dcc.py -f Examples/formula1.s5
```

Other variant is:
```bash
python3 s5_solver_dcc.py --intohylo -f Examples/formula1.intohylo
```

### Options

- `-i`, `--inline` - takes a formula as inline input
- `-f`, `--file` - the file with the formula
- `-v`, `--verbose` - increase output verbosity
- `--intohylo` - interprets diamonds as `<r1>` and boxes as `[r1]`
- `--encoding {direct,constraints}` - SAT translation mode (`direct` by default)

### Encoding modes: `direct` vs. `constraints`

Both modes solve the same formula over the world bounds selected by DCC/IWB, but
translate modal operators differently:

- **`direct`** (default) expands each box or diamond directly into a conjunction or
  disjunction over the worlds in the current bound. It uses Z3's default context and
  does not create modal auxiliary variables or auxiliary constraints.
- **`constraints`** represents each modal subformula with a fresh Boolean auxiliary
  variable and adds an equivalence constraint connecting it to the expansion over the
  current worlds. It creates a separate Z3 context and solver for each IWB bound.
  After an UNSAT attempt, it releases that attempt's translation and solver state and
  invokes garbage collection; a SAT attempt keeps its context alive through model
  verification.

In verbose output, both modes show the propositional variables in the final model;
the auxiliary modal variables used internally by `constraints` are omitted. Neither
encoding is guaranteed to be faster for every formula, so select a mode explicitly
when comparing their performance:

```bash
python3 s5_solver_dcc.py -i "E E x"                         # direct
python3 s5_solver_dcc.py --encoding constraints -i "E E x"  # constraints
```

## Benchmarks

### Run the test suite

```bash
python3 test.py
```
`test.py` runs the deterministic test suite of the solver. It pushes 22 edge cases -
propositional basics, violations of the S5 axioms K, T, 4 and 5, modal dualities,
box/diamond conflicts and nested modal depth - through the internal pipeline
(NNF -> modal collapse -> DCC world bound -> SAT translation -> Z3) and checks that each
one returns the expected SAT/UNSAT verdict, re-verifying every SAT model with the Kripke
`S5ModelChecker`. Three extra cases check the robustness of the model checker itself
(invalid root world, orphan world in the valuation, corrupted model). The suite finishes
with a summary of the passed tests. By default, it runs every case with both encodings.
To run only one encoding, pass `--encoding direct` or `--encoding constraints`:

```bash
python3 test.py --encoding direct
python3 test.py --encoding constraints
```

> Note: the formulas are built directly in the AST, so this script does not exercise the
parser.

### Run DCC fuzzing tests


```bash
python3 test_fuzzing_dcc.py
```
`test_fuzzing_dcc.py` stresses the DCC chromatic bound with incompatible-diamond cliques
(K3 and K4, requiring at least 3 and 4 worlds) and then fuzzes 50 random S5 formulas,
verifying that every SAT model is accepted by the `S5ModelChecker`. By default, it runs
both encodings. To run only one:

```bash
python3 test_fuzzing_dcc.py --encoding direct
python3 test_fuzzing_dcc.py --encoding constraints
```

### Compare against Cheetah

You can compare the solver against the S5 Cheetah2.0 solver.

Prerequisites (not included in the repository):

- The `Cheetah2.0` executable, located anywhere and passed with `--cheetah-bin` (default: `./Cheetah2.0`).
- A folder with benchmark formulas (`.s5` or `.intohylo` files), passed with `--folder` (default: `formulasCheetahS5` in the project root).

The benchmark formulas are available in [this Google Drive folder](https://drive.google.com/drive/folders/1amtcF3VoWUthrBfqWBzj9XyBsLnJN28i). The archive is too large to include in the repository; download it from the link, extract it, and pass the folder containing the formulas with `--folder`.

The solver also accepts formulas in the default S5 format, but the comparison script runs KhSAT using IntoHylo syntax. All formulas in the Google Drive folder are in IntoHylo format

Run from the main folder (`KhSAT`):

```bash
python3 Benchmark/scriptsS5/cheetah_benchmarks.py --runs 5 --timeout 300
```

Each formula is run once by default (`--runs 1`). To repeat measurements, set `--runs` to the desired number; the CSV records one raw timing row per run, while the console summary aggregates runs per formula. Formula files are processed alphabetically by filename. The benchmark uses a process pool and runs formulas sequentially by default to limit memory use; set `--workers` to process multiple formulas concurrently. At most that many formulas are submitted at a time. KhSAT and Cheetah run one after the other for each formula.

The script creates and checkpoints `tiempos_comparacion/cheetah_vs_khsat.csv` while the benchmark is running. It writes the header immediately and adds one row per formula and repetition when that repetition starts. Each row is updated at stage changes and at least once per second during a long stage, so a killed solver leaves a readable partial CSV while completed repetitions remain saved. Repetitions not yet started are absent. The `status`, `run`, `khsat_stage`, and `khsat_stage_elapsed` columns show whether a repetition is running or done, its repetition number, the current KhSAT stage, and elapsed time in that stage. Timing columns contain that individual repetition's measurements (not a median); verdicts, worlds, and model verification are also per repetition. `cheetah_error` and `cheetah_return_code` record Cheetah's stderr/reason and process exit code if it fails. The final console summary still aggregates results per formula. If a run returns Timeout (TO) or Error (ERR), completed stages keep their measured values and unfinished stages remain `-1.0`. A timeout reports the timeout limit as total time.

KhSAT emits a stage marker on entry and its timing when that stage completes. The benchmark reads this output while KhSAT runs and periodically saves it, so if a stage crashes or times out the CSV identifies the active stage and preserves earlier timings. KhSAT's output separates parsing, NNF/simplification, DCC calculation, SAT translation, Z3 setup, Z3 solving, and model verification. Its `Total time` includes verification. `To SAT time` includes DCC calculation and SAT translation. The speedup column compares the solvers' reported total times; interpret it cautiously because KhSAT measures elapsed time while Cheetah reports its own internal timing.

Speedup is `-1.0` when either solver has a TO/ERR result. The `match` column is populated only when both solvers return SAT or UNSAT; TO/ERR comparisons are left blank and are not counted as soundness mismatches. A mismatch is counted only when one solver returns SAT and the other returns UNSAT.

An example for execute benchmarks compare with Cheetah:
``` bash
LD_LIBRARY_PATH=$(mise where python@2.7.18)/lib python3 ./Benchmark/scriptsS5/cheetah_benchmarks.py \
  --encoding constraints \
  --folder Benchmark/formulasCheetah/... \
  --cheetah-bin /home/.../S5Cheetah2.0_bin/Cheetah2.0 \
  --solver-script s5_solver_dcc.py \
  --workers 4
```

#### Options

- `--folder` - folder with the benchmark formulas (default: `formulasCheetahS5`)
- `--cheetah-bin` - path to the Cheetah2.0 executable (default: `./Cheetah2.0`)
- `--solver-script` - path to the KhSAT solver (default: `s5_solver_dcc.py`)
- `--encoding` - KhSAT encoding: `direct` (default) or `constraints`
- `--runs` - executions per formula (default: `1`; every execution gets its own CSV row)
- `--timeout` - timeout in seconds per solver run (default: `300`)
- `--workers` - formulas processed concurrently (default: `1`; increase cautiously for memory-heavy formulas)

> Note: with `--workers 1`, formulas are processed sequentially. With a larger value, separate worker processes run formulas concurrently, while both solvers for each formula remain sequential. Increasing workers can increase memory use substantially; it does not force each solver to use multiple CPU threads. Absolute paths are used as given; relative paths for `--folder`, `--cheetah-bin` and `--solver-script` are resolved from the project root, not from the current directory. The CSV is written relative to the directory where you run the script.

Previous comparison results can be found in the `tiempos_comparacion/` folder.