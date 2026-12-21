"""Legacy direct encoding without DCC/IWB, kept for comparison experiments."""

import argparse
import os
import sys
import time

from z3 import Solver, sat

from . import diamond_visitor, encodings, nnf, parser


def get_model(parsed_form):
    """Build a Z3 solver for an already parsed S5 AST (used by the Kh solver)."""
    nnf_form = parsed_form.accept(nnf.ToNNF())
    worlds = nnf_form.accept(diamond_visitor.DiamondVisitor()) + 1
    translator = encodings.ToSAT(worlds)
    boolean_form = nnf_form.accept(translator, 1)
    solver = Solver()
    solver.add(boolean_form)
    return solver


def solve_formula(formula, intohylo=False, verbose=False):
    overall_start = time.perf_counter()

    parse_start = time.perf_counter()
    parsed_form = parser.parse(formula, intohylo=intohylo)
    parse_time = time.perf_counter() - parse_start

    nnf_start = time.perf_counter()
    nnf_form = parsed_form.accept(nnf.ToNNF())
    nnf_time = time.perf_counter() - nnf_start

    translation_start = time.perf_counter()
    worlds = nnf_form.accept(diamond_visitor.DiamondVisitor()) + 1
    translator = encodings.ToSAT(worlds)
    boolean_form = nnf_form.accept(translator, 1)
    to_sat_time = time.perf_counter() - translation_start
    translation_time = time.perf_counter() - overall_start

    if verbose:
        print(f"Parsed Formula: {parsed_form}")
        print(f"NNF Formula: {nnf_form}")
        print(f"Diamond Depth: {worlds}")
        print(f"Boolean Formula: {boolean_form}")

    solver = Solver()
    solver.add(boolean_form)

    z3_start = time.perf_counter()
    result = solver.check()
    z3_time = time.perf_counter() - z3_start
    overall_time = time.perf_counter() - overall_start

    if result == sat:
        print("The formula is SAT.")
        if verbose:
            print("Model:")
            print(solver.model())
    else:
        print("The formula is UNSAT.")

    print(f"Parse time: {parse_time:.6f}")
    print(f"NNF time: {nnf_time:.6f}")
    print(f"To SAT time: {to_sat_time:.6f}")
    print(f"Translation time: {translation_time:.6f}")
    print(f"Z3 time: {z3_time:.6f}")
    print(f"Total time: {overall_time:.6f}")
    return result == sat


def validate_file(path):
    if not os.path.exists(path):
        raise argparse.ArgumentTypeError(f"Couldn't find {path}.")
    return path


def main(argv=None):
    arg_parser = argparse.ArgumentParser(
        description="Legacy S5 solver without DCC/IWB"
    )
    arg_parser.add_argument("-v", "--verbose", action="store_true")
    arg_parser.add_argument(
        "-f", "--file", dest="file", type=validate_file, metavar="FILE"
    )
    arg_parser.add_argument("--intohylo", action="store_true")
    arg_parser.add_argument("-i", "--inline", dest="form", metavar="FORMULA")
    args = arg_parser.parse_args(argv)

    if args.form:
        solve_formula(args.form, intohylo=args.intohylo, verbose=args.verbose)
    elif args.file:
        with open(args.file, "r", encoding="utf-8") as formula_file:
            solve_formula(
                formula_file.read(),
                intohylo=args.intohylo,
                verbose=args.verbose,
            )
    else:
        arg_parser.print_help(sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
