# S5 SAT Solver

SAT-based satisfiability solver for modal logic **S5** with Diamond Conflict Coloring (DCC),
S5 normal forms (S5-NF), Incremental World Bound (IWB), CNF encodings, and independent
Kripke model verification.

## Installation

Requires Python **3.10+**. From the `S5/` directory:

```bash
cd S5
pip install .
```

Optional plotting dependencies for benchmarks: `pip install -e ".[bench]"`.

## Quick Usage

```bash
# Default (direct Z3 AST, DCC + IWB, collapse)
python3 s5_solver.py -i "E E x"

# Optimized (Plaisted-Greenbaum DIMACS CNF, fixed diamond worlds, depth-1 flatten, no IWB)
python3 s5_solver.py --encoding cnf --diamond-worlds fixed --s5nf flatten --no-iwb -i "E E x"

# Legacy mode (direct encoding without DCC/IWB, for comparison)
python3 s5_solver.py --legacy -i "E E x"

# From file and IntoHylo syntax
python3 s5_solver.py -f ../Examples/formula1.s5
python3 s5_solver.py --intohylo -f path/to/formula.intohylo
```

## CLI Flags (`s5_solver.py`)

| Flag | Values / Default | Description |
|---|---|---|
| `-i`, `--inline` | `FORMULA` | Solve a formula passed on the command line. |
| `-f`, `--file` | `FILE` | Solve a formula read from a file. |
| `--intohylo` | flag (`False`) | Parse input using IntoHylo syntax. |
| `-v`, `--verbose` | flag (`False`) | Print intermediate formulas (parsed, NNF, S5-NF) and the Z3 model. |
| `--encoding` | `direct` (default), `constraints`, `tseitin`, `cnf` | SAT encoding: `direct` (Z3 AST), `constraints` (Z3 AST with modal auxiliary variables), `tseitin` (bidirectional DIMACS CNF), or `cnf` (Plaisted-Greenbaum DIMACS CNF with structural hashing). |
| `--diamond-worlds` | `all` (default), `fixed` | Diamond translation: disjunction over all worlds (`all`) or fixed witness world per diamond with complete fallback on UNSAT (`fixed`). |
| `--s5nf` | `collapse` (default), `flatten` | S5 normal form: adjacent modality collapse (`collapse`) or depth-1 flattening with global atoms (`flatten`). |
| `--iwb` / `--no-iwb` | `--iwb` (default) | Enable or disable Incremental World Bound (automatically skipped under `--diamond-worlds fixed`). |
| `--legacy` | flag (`False`) | Run the original direct encoding without DCC or IWB (cannot be combined with optimization flags). |

## Syntax

### Plain S5 (default)

```ebnf
form ::= conj
conj ::= disj ( "&" disj )*
disj ::= elem ( "|" elem )*
elem ::= "~" elem | "E" elem | "A" elem | var | "true" | "false" | "(" form ")"
var  ::= /[a-z_][a-z0-9_]*/
```

Example:
```text
A (x | ~y) & E (y & E ~x)
```

### IntoHylo (`--intohylo`)

```ebnf
start ::= "begin" form "end"
form  ::= impl
impl  ::= conj ( ("->" | "<->") impl )?
conj  ::= disj ( "&" disj )*
disj  ::= unary ( "|" unary )*
unary ::= "~" unary | "<" rel ">" unary | "[" rel "]" unary | var | "true" | "false" | "(" form ")"
var   ::= /p\d+/
rel   ::= /r\d+/
```

Example:
```text
begin [r1] (p1 | ~p2) & <r1> (p2 -> <r1> ~p1) end
```

## Output & Model Verification

The solver reports per-stage timings (`Parse`, `NNF/Simplify`, `DCC`, `SAT translation`, `Z3 setup`, `Z3 solving`, `Model verification`) and the verdict (`SAT` / `UNSAT`). Every `SAT` answer is independently verified by the S5 Kripke model checker; verification time is reported separately and excluded from `Total time`.

## Tests

The standard-library `unittest` suite requires no external test runner and covers:

- Plain and IntoHylo parsers, operator precedence, and AST round-trips (`test_parser.py`).
- Independent Kripke model checker soundness and corrupted-model rejection (`test_model_checker.py`).
- S5 axioms, DCC conflict cliques, safe-bound fallback, and a semantic oracle on small formulas (`test_solver.py`).
- Cross-checking all encoding, S5-NF, diamond-world, and IWB combinations (`test_optimizations.py`).
- Deterministic fuzzing on random modal formulas (`test_fuzzing.py`).
- Legacy API (`get_model`, `--legacy`) and benchmark generators/parsers/reports (`test_legacy_api.py`, `test_bench.py`).

Run the full suite from `S5/`:

```bash
cd S5
python3 -m unittest discover -s tests -v
```

## Layout & Further Documentation

- `s5_solver.py`, `core/`: CLI entrypoint and solver core.
- **Benchmarks, phase-transition campaigns, and Cheetah 2.0 comparison**: see [`bench/README.md`](bench/README.md).
- **Generated formula datasets** (`data/formulas/`, gitignored): see [`data/README.md`](data/README.md).
- **Final CSVs and plots** (`results/`): see [`results/README.md`](results/README.md).
- **Docker (Cheetah 2.0 only)**: the S5 solver runs natively on Python 3; `docker/cheetah.Dockerfile` is only needed to run the legacy Cheetah 2.0 binary (`libpython2.7.so.1.0`):
  ```bash
  docker build -f docker/cheetah.Dockerfile -t s5-cheetah:2.0 .
  ```
  See [`bench/README.md`](bench/README.md) for the full Cheetah comparison commands.
