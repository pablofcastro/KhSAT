# Project Name

A SAT solver for the modal logic **S5** and the Knowing-How logic **Kh**.

The algorithm for S5 is based on the paper:

*Thomas Caridroit, Jean-Marie Lagniez, Daniel Le Berre, Tiago de Lima, Valentin Montmirail. A SAT Based Approach for Solving the Modal Logic S5-Satisfiability Problem. Thirty-First AAAI Conference on Artificial Intelligence (AAAI 2017), Feb 2017, San Francisco, United States.*

The Knowing-how logic is the one presented at:

*Y. Wang. A logic of knowing how. In 5th International Workshop on Logic, Rationality, and Interaction (LORI 2015), volume 9394 of Lecture Notes in Computer Science, pages 392–405. Springer, 2015.*

# Requirements

- Python **3.10+**
- `lark` library for Python
- `z3-solver` library for Python

Install them from `S5/`:
```bash
cd S5
pip install .
```
Or individually:
```bash
pip install lark z3-solver
```

Note: On some systems you have to use `python3` and `pip3` instead of `python` and `pip`.

## Ubuntu
In Ubuntu and other Linux distributions you can also install them using `apt`:
```bash
sudo apt install python3-lark python3-z3
```

# Usage

## SAT for S5

The S5 solver (with DCC, S5-NF, IWB, CNF encodings, Kripke model verification, tests, and benchmarks) lives in the `S5/` folder. See [`S5/README.md`](S5/README.md) for full details.

```bash
cd S5
python3 s5_solver.py -i "E E x"
```

This checks whether the S5 formula `E(E(x))` is SAT and verifies the Kripke model.

Examples with files, IntoHylo syntax, optimized CNF mode, and legacy mode (without DCC/IWB):

```bash
python3 s5_solver.py -f ../Examples/formula1.s5
python3 s5_solver.py --intohylo -f path/to/formula.intohylo
python3 s5_solver.py --encoding cnf --diamond-worlds fixed --s5nf flatten --no-iwb -i "E E x"
python3 s5_solver.py --legacy -i "E E x"
```

Run `python3 s5_solver.py --help` to see all options.

## SAT for Kh

The command line:
```bash
python kh_solver.py
```
executes the solver for Kh formulas, taking plain Kh formulas without nested modalities of the style:
```text
Kh(p,q);Kh(s,t);~Kh(p,t)
```
and checks whether the given collection of knowing-hows is SAT or not.

The command takes a formula from the command line (with `-i`) or from a file (with `-f`). For example:
```bash
python kh_solver.py -i 'Kh(p,q);Kh(s,t);~Kh(p,t)'
python kh_solver.py -f Examples/formula1.kh
```

The option `-v` activates verbose mode.

# Syntax

The syntax for an S5 formula is:

- `&` : Boolean and
- `|` : Boolean or (`|` binds tighter than `&`)
- `~` : Boolean not
- `A` : box modality
- `E` : diamond modality

With `--intohylo`, formulas are enclosed by `begin` ... `end`, using `<r1>` (diamond), `[r1]` (box), `->`, and `<->`.

For Knowing-how formulas you have the knowing-how modality without nested modalities:
```text
Kh(A,B)
```
where `A` and `B` are Boolean formulas without modalities.

# Benchmark

- **S5 benchmarks, tests, and Cheetah 2.0 comparison**: see [`S5/README.md`](S5/README.md) and [`S5/bench/README.md`](S5/bench/README.md).
- **Kh benchmark**: provided in the folder `Benchmark/` as well as scripts in `Benchmark/scripts/`.

The Kh benchmark consists of 500 randomly generated formulas (for each `1 <= k <= 50`, 10 formulas with `p` positive occurrences of `Kh` and `q` occurrences of `~Kh`). Typically you don't need to regenerate it (`Benchmark/scripts/main.py`).

## Running the Kh Benchmark

```bash
cd Benchmark/scripts/
python run_benchmark.py --batch 1
```
Results are saved as `.csv` files (e.g. `output-batch1.csv`). To generate plots:
```bash
cd Benchmark/scripts/
python generate_plot.py
```

# License

Distributed under the GPL v3.0 License.
