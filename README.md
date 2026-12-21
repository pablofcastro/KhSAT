# KhSAT: S5 SAT solver with DCC and IWB

KhSAT decides satisfiability for modal logic S5 using a SAT-based translation with
Diamond Conflict Coloring (DCC) and Incremental World Bound (IWB). The implementation
follows the SAT-based S5 approach of Caridroit, Lagniez, Le Berre, de Lima, and
Montmirail (AAAI 2017).

## Requirements

- Python 3.10+ (tested with Python 3.15)
- `lark` and `z3-solver` (versions pinned in `pyproject.toml`)

```bash
pip install .
```

## Formula syntax

### Default S5 syntax

- `E` diamond, `A` box.
- `~` negation, `&` conjunction, `|` disjunction.
- `true` and `false` constants; parentheses for grouping.
- `|` binds tighter than `&`, so `x | y & z` means `(x | y) & z`.
- Variables start with a lowercase letter or `_`.

```text
E x
A (x | ~y)
E E x
```

### IntoHylo syntax (`--intohylo`)

Formulas are enclosed by `begin` and `end`. `<r1>` is diamond, `[r1]` is box;
`->` and `<->` are supported. Variables are `p1`, `p2`, ... and relations `r1`, `r2`, ...

```text
begin <r1> p1 end
begin [r1] (p1 | ~p2) end
begin p1 -> <r1> p2 end
```

## Usage

```bash
# Direct encoding (default)
python3 s5_solver_dcc.py -i "E E x"

# Constraint encoding (fresh auxiliary variable per modal subformula)
python3 s5_solver_dcc.py --encoding constraints -i "E E x"

# Files and IntoHylo
python3 s5_solver_dcc.py -f Examples/formula1.s5
python3 s5_solver_dcc.py --intohylo -f Examples/formula1.intohylo
```

Options: `-i/--inline`, `-f/--file`, `-v/--verbose`, `--intohylo`,
`--encoding {direct,constraints}`.

The solver prints one line per stage (`Parse`, `NNF/Simplify`, `DCC`,
`SAT translation`, `Z3 setup`, `Z3 solving`, `Model verification`) with stage times.
For SAT answers, the model is independently checked by the S5 Kripke model checker.

The legacy solver without DCC/IWB remains in `s5_solver.py` for algorithm comparison.

## Tests

The standard-library `unittest` suite covers the parser, model checker, solver
pipeline in both encodings, S5 axioms, DCC cliques, a semantic oracle on small
formulas, deterministic fuzzing, generator/analysis helpers, and output parsers:

```bash
python3 -m unittest discover -s tests -v
```

No external test runner is required. SAT models are always verified; timing values
are not asserted in tests.

## Benchmarks and experiments

Benchmark code lives in `bench/`; see `bench/README.md` for details.

- `bench/generate.py`: reproducible generator for one exact S5 formula spec.
- `bench/sweep.py`: range-based campaign generator with auto-scaled variables,
  feasible modal/ratio resolution, grid or stratified-uniform sampling, and a
  reproducible manifest.
- `bench/run.py`: runs KhSAT over a folder, merges campaign manifests, and records
  CSV metrics/verdicts while keeping formula worlds separate from solver worlds.
- `bench/analyze_phase.py`: computes the phase-transition critical ratio per world
  count (and optionally per modal ratio) with the linear regression
  `ratio = a * worlds + b`, plus difficulty peaks.
- `bench/plot.py`: generates phase-transition and difficulty plots in PNG/SVG.
- `bench/cheetah.py`: KhSAT-vs-Cheetah runner driven by versioned variant
  manifests (`bench/cheetah_variants/v2.0.json`), with automatic family/syntax
  grouping and optional Docker execution for the legacy Python 2.7 runtime.
- `bench/cheetah_report.py`: summarizes Cheetah comparison CSV files with verdict
  agreement, KhSAT/Cheetah winners, timeouts/errors, and time distributions.
- `bench/translate.py`: S5-to-IntoHylo conversion with round-trip validation.

Final CSVs are in `results/bell_curve/` and `results/cheetah/`. Large formula sets
go under `data/formulas/` and are ignored by Git.

## Docker

A pinned KhSAT image is provided in `Dockerfile`:

```bash
docker-compose run --rm khsat python3 s5_solver_dcc.py -i "E E x"
```

Cheetah 2.0 uses a separate pinned Python 2.7 image in
`docker/cheetah/Dockerfile`; see `docker/README.md` for host and container
comparison commands.

Summarize a comparison CSV, including KhSAT/Cheetah winners and time
distributions:

```bash
python3 -m bench.cheetah_report \
  results/raw/cheetah_vs_khsat.csv \
  --output-summary results/raw/cheetah_vs_khsat_summary.csv
```

Use `--group-by family`, `--group-by syntax`, or `--group-by all` for a detailed
breakdown. See `bench/README.md` for the full Cheetah comparison workflow.
