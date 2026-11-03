"""
Main solver pipeline for S5 formulas with DCC integration,
S5-NF Simplification, and Incremental World Bound (IWB).
"""

import argparse
import gc
import os
import sys
import time

import S5.dcc as dcc
import S5.NNFVisitor as tonnf
import S5.parser_s5 as s5parser
import S5.s5_nf as s5nf
import S5.toSAT_DCC as tosat
from S5.model_checker import S5ModelChecker
from z3 import Bool, Context, Solver, is_and, is_true, main_ctx, sat, unsat

sys.setrecursionlimit(100000)
verbose = False


def validate_file(f):
    if not os.path.exists(f):
        raise argparse.ArgumentTypeError(f"Couldn't find {f}.")
    return f


def get_all_atomic_vars(node):
    """Extracts all atomic variable names from the AST."""
    vars_set = set()
    if isinstance(node, s5parser.ast.Var):
        vars_set.add(node.name)
    elif isinstance(node, s5parser.ast.Not):
        vars_set.update(get_all_atomic_vars(node.operand))
    elif isinstance(node, (s5parser.ast.And, s5parser.ast.Or)):
        vars_set.update(get_all_atomic_vars(node.left))
        vars_set.update(get_all_atomic_vars(node.right))
    elif isinstance(node, (s5parser.ast.Box, s5parser.ast.Diamond)):
        vars_set.update(get_all_atomic_vars(node.operand))
    return vars_set


def parse_formula(formula, intohylo, verbose):
    print("Stage: Parse", flush=True)
    start = time.perf_counter()
    parsed_form = s5parser.parse(formula, intohylo=intohylo)
    if verbose:
        print("Parsed Formula:")
        print(parsed_form)
    print(f"Parse time: {time.perf_counter() - start:.6f}", flush=True)
    return parsed_form


def simplify_formula(parsed_form, verbose):
    print("Stage: NNF/Simplify", flush=True)
    start = time.perf_counter()
    nnf_visitor = tonnf.ToNNF()
    nnf_form = parsed_form.accept(nnf_visitor)
    collapse_visitor = s5nf.ModalCollapse()
    simplified_nnf = nnf_form.accept(collapse_visitor)
    if verbose:
        print("NNF Formula:")
        print(simplified_nnf)
    print(f"NNF/Simplify time: {time.perf_counter() - start:.6f}", flush=True)
    return simplified_nnf


def compute_world_bounds(simplified_nnf, enable_iwb):
    print("Stage: DCC", flush=True)
    start = time.perf_counter()
    max_dcc_worlds, diamond_colors = dcc.compute_dcc_worlds(simplified_nnf)
    dcc_calc_time = time.perf_counter() - start
    print(f"DCC time: {dcc_calc_time:.6f}", flush=True)
    print(f"DCC Worlds: {max_dcc_worlds} (Max limit: {max_dcc_worlds})", flush=True)

    if enable_iwb and max_dcc_worlds > 15:
        steps = [5, 12, 25, 50, 100, 180, max_dcc_worlds]
        bounds_to_try = [b for b in steps if b < max_dcc_worlds] + [max_dcc_worlds]
    else:
        bounds_to_try = [max_dcc_worlds]
    return max_dcc_worlds, diamond_colors, bounds_to_try, dcc_calc_time


def translate_for_bound(simplified_nnf, current_W, diamond_colors, encoding, verbose):
    print(f"Stage: SAT translation (W={current_W})", flush=True)
    t_trans = time.perf_counter()
    if encoding == "constraints":
        iter_ctx = Context()
        sat_visitor = tosat.ToSATConstraint(
            size=current_W,
            diamond_colors=diamond_colors,
            ctx=iter_ctx,
        )
    else:
        iter_ctx = None
        sat_visitor = tosat.ToSAT(
            size=current_W,
            diamond_colors=diamond_colors,
        )
    boolean_form = simplified_nnf.accept(sat_visitor, 1)
    if verbose:
        print(f"Boolean Formula (W={current_W}):")
        print(boolean_form)
    return sat_visitor, boolean_form, iter_ctx, time.perf_counter() - t_trans


def setup_solver(boolean_form, sat_visitor, iter_ctx, encoding, current_W):
    print(f"Stage: Z3 setup (W={current_W})", flush=True)
    setup_start = time.perf_counter()
    if encoding == "constraints":
        s = Solver(ctx=iter_ctx)
        s.add(boolean_form)
        for constraint in sat_visitor.aux_constraints:
            s.add(constraint)
    else:
        s = Solver()
        if is_and(boolean_form):
            s.add(*boolean_form.children())
        else:
            s.add(boolean_form)
    return s, time.perf_counter() - setup_start


def check_solver(s, current_W):
    print(f"Stage: Z3 solving (W={current_W})", flush=True)
    z3_start = time.perf_counter()
    check_res = s.check()
    return check_res, time.perf_counter() - z3_start


def verify_model(simplified_nnf, model, worlds, encoding, final_ctx, verbose):
    print("Stage: Model verification", flush=True)
    start = time.perf_counter()
    if verbose:
        print("Model:")
        # Exclude auxiliary modal variables so only propositional values are shown.
        model_decls = (
            decl for decl in model.decls()
            if not decl.name().startswith(("khsat_box!", "khsat_diamond!"))
        )
        # Keep Z3's model-style bracketed output for the remaining declarations.
        print("[\n" + ",\n".join(
            f"{decl.name()} = {model[decl]}" for decl in model_decls
        ) + "]")

    all_vars = get_all_atomic_vars(simplified_nnf)
    worlds_list = list(range(1, worlds + 1))
    ctx = final_ctx if encoding == "constraints" else main_ctx()
    valuation = {}
    for w in worlds_list:
        for v_name in all_vars:
            z3_var = Bool(f"{v_name}@{w}", ctx=ctx)
            eval_res = model.eval(z3_var, model_completion=True)
            valuation[(v_name, w)] = is_true(eval_res)
    checker = S5ModelChecker(
        worlds=worlds_list,
        valuation=valuation,
        root_world=1,
    )
    is_valid_model = checker.verify(simplified_nnf)
    if is_valid_model:
        print("[Model Checker: VERIFIED ✅]")
    else:
        print("[Model Checker: FAILED ❌]")
    return time.perf_counter() - start


def solve_iwb(
    simplified_nnf, bounds_to_try, diamond_colors, encoding, verbose, dcc_calc_time
):
    res = unsat
    final_worlds_used = bounds_to_try[-1]
    final_z3_model = None
    final_ctx = None
    total_z3_time = 0.0
    total_solver_setup_time = 0.0
    total_translation_time = 0.0

    for current_W in bounds_to_try:
        sat_visitor, boolean_form, iter_ctx, translation_time = translate_for_bound(
            simplified_nnf, current_W, diamond_colors, encoding, verbose
        )
        total_translation_time += translation_time
        print(f"SAT translation time: {total_translation_time:.6f}", flush=True)
        print(f"To SAT time: {dcc_calc_time + total_translation_time:.6f}", flush=True)

        s, setup_time = setup_solver(
            boolean_form, sat_visitor, iter_ctx, encoding, current_W
        )
        total_solver_setup_time += setup_time
        print(f"Z3 setup time: {total_solver_setup_time:.6f}", flush=True)

        check_res, z3_time = check_solver(s, current_W)
        total_z3_time += z3_time
        print(f"Z3 time: {total_z3_time:.6f}", flush=True)

        if check_res == sat:
            res = sat
            final_worlds_used = current_W
            final_z3_model = s.model()
            if encoding == "constraints":
                final_ctx = iter_ctx
            break

        if encoding == "constraints":
            del s, boolean_form, sat_visitor, iter_ctx
            gc.collect()

    return (
        res,
        final_worlds_used,
        final_z3_model,
        final_ctx,
    )


def print_summary(res, final_worlds_used, max_dcc_worlds, overall_time):
    print("Stage: Complete", flush=True)
    print("The formula is " + ("SAT." if res == sat else "unsat."))
    print(f"DCC Worlds: {final_worlds_used} (Max limit: {max_dcc_worlds})", flush=True)
    print(f"Total time: {overall_time:.6f}", flush=True)


def satS5(formula, intohylo=False, enable_iwb=True, verbose=False, encoding="direct"):
    if encoding not in ("direct", "constraints"):
        raise ValueError("encoding must be 'direct' or 'constraints'")

    overall_start = time.perf_counter()
    parsed_form = parse_formula(formula, intohylo, verbose)
    simplified_nnf = simplify_formula(parsed_form, verbose)
    (
        max_dcc_worlds,
        diamond_colors,
        bounds_to_try,
        dcc_calc_time,
    ) = compute_world_bounds(simplified_nnf, enable_iwb)
    (
        res,
        final_worlds_used,
        final_z3_model,
        final_ctx,
    ) = solve_iwb(
        simplified_nnf,
        bounds_to_try,
        diamond_colors,
        encoding,
        verbose,
        dcc_calc_time,
    )

    verification_time = 0.0
    if res == sat and final_z3_model is not None:
        verification_time = verify_model(
            simplified_nnf,
            final_z3_model,
            final_worlds_used,
            encoding,
            final_ctx,
            verbose,
        )
        print(f"Model verification time: {verification_time:.6f}", flush=True)

    overall_time = time.perf_counter() - overall_start
    print_summary(res, final_worlds_used, max_dcc_worlds, overall_time)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="S5 Modal Logic Solver with DCC & IWB")
    parser.add_argument("-v", "--verbose", action="store_true")
    parser.add_argument("-f", "--file", dest="file", type=validate_file, metavar="FILE")
    parser.add_argument("--intohylo", action="store_true")
    parser.add_argument(
        "--encoding",
        choices=("direct", "constraints"),
        default="direct",
        help="SAT encoding to use (default: direct)",
    )
    parser.add_argument("-i", "--inline", dest="form", metavar="FORMULA")
    args = parser.parse_args()

    if args.verbose:
        verbose = True
    if args.form:
        satS5(
            args.form,
            intohylo=args.intohylo,
            verbose=args.verbose,
            encoding=args.encoding,
        )
    elif args.file:
        with open(args.file, "r") as f:
            satS5(
                f.read(),
                intohylo=args.intohylo,
                verbose=args.verbose,
                encoding=args.encoding,
            )
    else:
        parser.print_help(sys.stderr)
        sys.exit(1)
