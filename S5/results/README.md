# Results

Versioned files here are the final datasets used for the thesis analysis:

- `results/bell_curve/`: phase-transition runs used to estimate the critical
  propositional ratio as a function of the number of worlds.
- `results/figures/`: generated phase-transition and difficulty figures.
- `results/cheetah/cheetah_vs_khsat.csv`: archived S5 vs Cheetah comparison
  (new runs default to `results/raw/cheetah_vs_s5.csv`).

Raw runs and old optimization snapshots are local and ignored by Git
(`results/raw/`, `results/archive/`). Summaries can be generated with
`python3 -m bench.analyze_phase results/bell_curve`.
New sweep campaigns are documented in `bench/README.md`.
