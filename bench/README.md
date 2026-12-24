# S5 benchmarks

One script per purpose:

- `bench/common.py`: shared formula metadata, family/syntax detection, and
  solver-output parsing.
- `bench/generate.py`: deterministic generator for one exact `FormulaSpec`.
- `bench/sweep.py`: campaign generator over worlds, ratios, and auto-scaled or
  fixed variables, with predictive per-world ratio windows and reproducible
  manifests.
- `bench/run.py`: runs the S5 solver on a formula folder and writes one CSV row per run,
  with timed stages and verdict/model-check status. Supports resume, workers,
  and reading sweep manifests.
- `bench/analyze_phase.py`: estimates the critical ratio `P(SAT)=0.5` for each
  world count, fits `critical_ratio = slope * worlds + intercept`, and reports
  the median-time peak ratio.
- `bench/plot.py`: produces phase-transition and difficulty figures in PNG/SVG.
- `bench/translate.py`: converts an S5 formula file to IntoHylo with round-trip
  validation.
- `bench/cheetah.py`: S5-vs-Cheetah runner using the versioned variant
  manifest, automatic formula-family detection, and optional Docker execution.
- `bench/cheetah_report.py`: summarizes comparison CSV files with verdict
  agreement, S5/Cheetah winners, timeouts/errors, and median times.

The plotting dependency is optional:

```bash
python3 -m pip install -e ".[bench]"
```

## Phase-transition campaign workflow

The default campaign config is `bench/configs/phase_transition.json`. It uses
5 worlds from 100 to 1000, 5 replicates, auto-scaled variables, a fixed modal
balance `D/B = 1`, and a broad ratio range `2..14` that can be narrowed after a
pilot run.

Inspect the resolved campaign without writing formulas:

```bash
python3 -m bench.sweep --config bench/configs/phase_transition.json --dry-run
```

Generate the formulas and manifest:

```bash
python3 -m bench.sweep --config bench/configs/phase_transition.json
```

A config declares its axes as scalars, lists, or `{min, max, step}` ranges:

```json
{
  "campaign": "phase_transition",
  "seed": 20261221,
  "replicates": 5,
  "clause_size": 3,
  "worlds": [100, 250, 500, 750, 1000],
  "ratio": {"min": 2.0, "max": 14.0, "step": 1.0},
  "variables": {"mode": "auto", "min": 10}
}
```

For each world count `W`, the sweep derives:

```text
D = W + diamond_offset
B = D
m_min = max(W - 1, ceil((D + B) / clause_size))
n(W) = max(variables.min, ceil(m_min / min(ratio)))
```

Here `diamond_offset` defaults to `0`. Each generated formula uses
`m = max(m_min, round(n * ratio))`, which guarantees at least `W-1`
world-creating clauses, exact worlds, and enough literal slots for all modal
operators.

Each campaign writes `manifest.csv` next to its formulas. The manifest records
the exact requested and resolved values for each formula and is read
automatically by `bench.run` when present.

Run the S5 solver over the generated campaign (accepts `--encoding {direct,cnf}`,
`--diamond-worlds {all,fixed}`, `--s5nf {collapse,flatten}`, `--iwb/--no-iwb`):

```bash
python3 -m bench.run \
  --folder data/formulas/phase_transition \
  --workers 4 \
  --timeout 300 \
  --output results/raw/phase_transition.csv \
  --resume
```

The run CSV keeps the formula's actual `worlds` target separate from the
solver's reported `solver_worlds`.

Estimate critical ratios and time peaks:

```bash
python3 -m bench.analyze_phase results/raw/phase_transition.csv \
  --output-summary results/raw/phase_transition_summary.csv
```

Generate the figures:

```bash
python3 -m bench.plot results/raw/phase_transition.csv \
  --output-dir results/figures/phase_transition
```

The figures are:

- `*_curves`: `P(SAT)` vs propositional ratio, paneled by worlds, with the
  interpolated critical ratio marked.
- `*_critical_ratio`: critical ratio vs worlds with the linear regression fit.
- `*_runtime`: median total/Z3/translation time vs ratio on a log scale.
- `*_phase_heatmap`: phase diagram over worlds and ratio.
- `*_runtime_heatmap`: runtime diagram over worlds and ratio.

For a single exact formula, `bench.generate` remains available:

```bash
python3 -m bench.generate --variables 120 --ratio 6 --clause-size 3 \
  --diamonds 610 --boxes 677 --worlds 600 --count 10 --seed 42 \
  --output-dir data/formulas/generated
```

For the archived historical phase data:

```bash
python3 -m bench.analyze_phase results/bell_curve
```

## Predictive regression campaign

`bench/configs/phase_regression_predictive.json` isolates the world count with
fixed variables (`n=120`), `D=W+10`, `B=D`, and `l=3`. Ratios follow per-world
windows around `0.005*W + 5.2` with step `0.25`. Each window uses 10
replicates, plus 20 replicates within `±0.5` of the predicted crossing:

```bash
python3 -m bench.sweep \
  --config bench/configs/phase_regression_predictive.json --dry-run

python3 -m bench.sweep \
  --config bench/configs/phase_regression_predictive.json

python3 -m bench.run \
  --folder data/formulas/phase_regression_predictive \
  --workers 4 --timeout 600 \
  --output results/raw/phase_regression_predictive.csv --resume

python3 -m bench.analyze_phase results/raw/phase_regression_predictive.csv \
  --output-summary results/raw/phase_regression_predictive_summary.csv

python3 -m bench.plot results/raw/phase_regression_predictive.csv \
  --output-dir results/figures/phase_regression_predictive
```

## Cheetah 2.0 comparison

Cheetah flags and algorithm modes are declared in
`bench/cheetah_variants/v2.0.json`. The manifest records the Cheetah version,
binary SHA-256, runtime requirements, and named variants:

- `default`: standard solve mode.
- `model`: solve and print the S5 model (`-model`).

Run the comparison with the Docker runtime (recommended for reproducible
results) and write the raw comparison CSV, then summarize it:

```bash
python3 -m bench.cheetah \
  --folder data/formulas/cheetah \
  --cheetah-bin /path/to/S5Cheetah2.0_bin \
  --cheetah-docker-image s5-cheetah:2.0 \
  --variant default --variant model \
  --workers 4 --timeout 300 \
  --output results/raw/cheetah_vs_s5.csv --resume

python3 -m bench.cheetah_report \
  results/raw/cheetah_vs_s5.csv \
  --output-summary results/raw/cheetah_vs_s5_summary.csv
```

Run these from the repository root with the project environment (for example,
`.venv/bin/python` instead of `python3`). For timing comparisons, keep
`--workers 1` constant across runs, or use a smaller balanced sample with
`--runs 3 --workers 1`.

The report counts S5/Cheetah winners among matched SAT/UNSAT pairs with
positive times, and reports timeouts and errors separately:

- `s5_faster`, `cheetah_faster`, `ties`
- `comparable`, `matches`, `mismatches`, `verified_models`
- `s5_timeout`, `cheetah_timeout`, `s5_error`, `cheetah_error`
- median total times for S5 and Cheetah
- `median_speedup` and `geomean_speedup` where
  `speedup = total_time_cheetah / total_time_s5` (greater than `1` means
  S5 is faster)

Group the report by formula family, in addition to the default grouping by
variant:

```bash
python3 -m bench.cheetah_report \
  results/raw/cheetah_vs_s5.csv --group-by family
```

Expected full corpus size is 1962 formulas per variant. With `default` and
`model`, the complete run has 3924 data rows plus the CSV header. The report can
also read a folder containing multiple comparison CSV files.

For the host runtime:

```bash
python3 -m bench.cheetah --folder data/formulas/cheetah \
  --cheetah-bin /path/to/S5Cheetah2.0_bin \
  --ld-library-path /path/to/python2.7/lib \
  --variant default --variant model \
  --output results/raw/cheetah_vs_s5.csv --resume
```

Repeat `--variant` to select specific variants. The runner also accepts the
solver optimization flags (`--encoding {direct,cnf}`,
`--diamond-worlds {all,fixed}`, `--s5nf {collapse,flatten}`, `--iwb/--no-iwb`);
when `--output` is omitted, non-default options automatically append the config
tag (e.g. `results/raw/cheetah_vs_s5_cnf-fixed-flatten-noiwb.csv`). Each CSV row
records `manifest`, `variant`, `algorithm`, `formula_family`, `syntax`, and
`cheetah_args`.

For legacy runtime isolation, build `docker/cheetah/Dockerfile` and pass
`--cheetah-docker-image s5-cheetah:2.0` with `--cheetah-bin` pointing to the
host directory containing `Cheetah2.0`. See `docker/README.md`.
