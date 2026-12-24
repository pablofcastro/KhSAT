# Data

Large formula sets are not versioned. They live under `data/formulas/` and are ignored
by Git:

- `data/formulas/s5/`: generated S5 benchmark formulas.
- `data/formulas/cheetah/`: IntoHylo formulas used for Cheetah comparisons.
- `data/formulas/generated/`: local output from `python3 -m bench.generate`.

Generate a reproducible subset with a fixed seed:

```bash
python3 -m bench.generate \
  --variables 120 --ratio 6 --clause-size 3 \
  --diamonds 610 --boxes 677 --worlds 600 \
  --count 10 --seed 42 --output-dir data/formulas/generated
```
