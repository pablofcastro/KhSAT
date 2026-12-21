# S5 benchmarks

One script per purpose:

- `bench/common.py`: shared formula metadata, family/syntax detection, and
  solver-output parsing.
- `bench/generate.py`: deterministic generator for one exact `FormulaSpec`.
- `bench/sweep.py`: campaign generator over ranges of worlds, ratios, modal
  balances, and diamond densities, with auto-scaled or fixed variables,
  predictive per-world ratio windows, and reproducible manifests.
- `bench/run.py`: runs KhSAT on a formula folder and writes one CSV row per run,
  with timed stages and verdict/model-check status. Supports resume, workers,
  and reading sweep manifests.
- `bench/analyze_phase.py`: estimates the critical ratio `P(SAT)=0.5` for each world
  count (and optionally each modal ratio) and fits
  `critical_ratio = slope * worlds + intercept`. It also reports the median-time
  peak ratio.
- `bench/plot.py`: produces phase-transition and difficulty figures in PNG/SVG.
- `bench/translate.py`: converts an S5 formula file to IntoHylo with round-trip
  validation.
- `bench/cheetah.py`: KhSAT-vs-Cheetah runner using versioned variant manifests,
  automatic formula-family/syntax grouping, grouped summaries, and optional Docker
  execution.
- `bench/cheetah_report.py`: summarizes comparison CSV files with verdict
  agreement, KhSAT/Cheetah winners, timeouts/errors, and time distributions.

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
  "sampling": "grid",
  "seed": 20261221,
  "replicates": 5,
  "clause_size": 3,
  "worlds": [100, 250, 500, 750, 1000],
  "ratio": {"min": 2.0, "max": 14.0, "step": 1.0},
  "modal_ratio": 1.0,
  "diamond_density": 1.0,
  "variables": {"mode": "auto", "min": 10}
}
```

For each world count `W` and modal configuration, the sweep derives:

```text
D = max(W - 1, round(diamond_density * W))
B = max(1, round(D / modal_ratio))
m_min = max(W - 1, ceil((D + B) / clause_size))
n(W) = max(variables.min, ceil(max_modal_m_min / min(ratio)))
```

Then each sample uses `m = max(m_min, round(n * ratio))`. This guarantees at
least `W-1` world-creating clauses, exact worlds, and enough literal slots for
all modal operators. Use `modal_ratio` for `diamonds / boxes` ranges, including
values near `1`; use `diamond_density` to vary the number of modal operators
without changing that balance.

`sampling` can be `grid` (full Cartesian product) or `uniform` (stratified
sampling from the feasible grid). Uniform mode uses `samples` distinct axis
combinations and still applies `replicates` seeds to each one:

```json
{
  "sampling": "uniform",
  "samples": 200,
  "replicates": 5
}
```

Each campaign writes `manifest.csv` and `resolved_config.json` next to its
formulas. The manifest records the exact requested and resolved values for each
formula and is read automatically by `bench.run` when present.

Run KhSAT over the generated campaign:

```bash
python3 -m bench.run \
  --folder data/formulas/phase_transition \
  --encoding direct \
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
  --time-column total_time \
  --output-summary results/raw/phase_transition_summary.csv
```

If the campaign varies `modal_ratio`, add `--modal-ratio-column modal_ratio` to
analyze and plot each modal balance independently.

Generate the figures:

```bash
python3 -m bench.plot results/raw/phase_transition.csv \
  --output-dir results/figures/phase_transition \
  --formats png,svg
```

Figures per modal-ratio group:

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
python3 -m bench.analyze_phase results/bell_curve --world-column D_target
```

## Predictive regression campaign

`bench/configs/phase_regression_predictive.json` isolates the world count with
fixed variables (`n=120`), `D=W+10`, `B=D`, `l=3`, and `modal_ratio=1`. Ratios
follow per-world windows around `0.005*W + 5.2` with step `0.25`. Each window
uses 10 replicates, plus 20 replicates within `±0.5` of the predicted crossing:

```bash
python3 -m bench.sweep \
  --config bench/configs/phase_regression_predictive.json --dry-run

python3 -m bench.sweep \
  --config bench/configs/phase_regression_predictive.json

python3 -m bench.run \
  --folder data/formulas/phase_regression_predictive \
  --encoding direct --workers 4 --timeout 600 \
  --output results/raw/phase_regression_predictive.csv --resume

python3 -m bench.analyze_phase results/raw/phase_regression_predictive.csv \
  --time-column total_time \
  --output-summary results/raw/phase_regression_predictive_summary.csv

python3 -m bench.plot results/raw/phase_regression_predictive.csv \
  --output-dir results/figures/phase_regression_predictive --formats png,svg
```

## Cheetah 2.0 comparison

Cheetah flags and algorithm modes are declared in
`bench/cheetah_variants/v2.0.json`. The manifest records the Cheetah version,
binary SHA-256, known flags, runtime requirements, and named variants:

- `default`: standard solve mode.
- `model`: solve and print the S5 model (`-model`).
- `minimal-1`, `minimal-2`, `minimal-3`: minimal-model modes.
- `minimal-4`: minimal-model RC2 mode (requires Python 2.7 and `rc2.py`).

List variants:

```bash
python3 -m bench.cheetah --list-variants
```

Run the comparison with the Docker runtime (recommended for reproducible results)
and write the raw comparison plus grouped summary:

```bash
python3 -m bench.cheetah \
  --folder data/formulas/cheetah \
  --cheetah-bin /path/to/S5Cheetah2.0_bin \
  --cheetah-docker-image khsat-cheetah:2.0 \
  --variant default --variant model \
  --workers 4 --timeout 300 \
  --output results/raw/cheetah_vs_khsat.csv --resume

python3 -m bench.cheetah_report \
  results/raw/cheetah_vs_khsat.csv \
  --output-summary results/raw/cheetah_vs_khsat_summary.csv
```

Run these from the repository root with the project environment (for example,
`.venv/bin/python` instead of `python3`). For timing comparisons, keep
`--workers 1` constant across runs, or use a smaller balanced sample with
`--runs 3 --workers 1`.

The report counts KhSAT/Cheetah winners among matched SAT/UNSAT pairs with
positive times, and reports timeouts and errors separately:

- `khsat_faster`, `cheetah_faster`, `ties`
- `comparable`, `matches`, `mismatches`, `verified_models`
- `khsat_timeout`, `cheetah_timeout`, `khsat_error`, `cheetah_error`
- median, mean, sum, and maximum total times for KhSAT and Cheetah
- `median_speedup` and `geomean_speedup` where
  `speedup = total_time_cheetah / total_time_khsat` (greater than `1` means
  KhSAT is faster)

Group the report by formula family, syntax, or all identity fields:

```bash
python3 -m bench.cheetah_report \
  results/raw/cheetah_vs_khsat.csv --group-by family

python3 -m bench.cheetah_report \
  results/raw/cheetah_vs_khsat.csv --group-by syntax

python3 -m bench.cheetah_report \
  results/raw/cheetah_vs_khsat.csv --group-by all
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
  --output results/raw/cheetah_vs_khsat.csv --resume \
  --summary-output results/cheetah/cheetah_summary.csv
```

Use `--all-variants` to run every manifest variant, repeat `--variant` to select
specific ones, and repeat `--cheetah-arg` to append extra raw flags. Each CSV row
records `manifest`, `variant`, `algorithm`, `formula_family`, `syntax`, and
`cheetah_args`; the console summary and optional `--summary-output` CSV aggregate
results by manifest, variant, formula family, and syntax.

For legacy runtime isolation, build `docker/cheetah/Dockerfile` and pass
`--cheetah-docker-image khsat-cheetah:2.0` with `--cheetah-bin` pointing to the
host directory containing `Cheetah2.0`. See `docker/README.md`.
