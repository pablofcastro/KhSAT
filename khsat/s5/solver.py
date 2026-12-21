"""S5 solving pipeline: parsing, simplification, DCC/IWB, SAT encoding and Z3."""

import argparse
import gc
import os
import sys
import time
from dataclasses import dataclass

from z3 import Bool, Context, Solver, is_and, is_true, main_ctx, sat, unknown, unsat

from . import dcc, encodings, nnf, normal_form, parser
from .model_checker import S5ModelChecker

sys.setrecursionlimit(100000)


@dataclass
class SolveTimes:
    parse: float = 0.0
    nnf: float = 0.0
    dcc: float = 0.0
    translation: float = 0.0
    solver_setup: float = 0.0
    z3: float = 0.0
    verification: float = 0.0
    total: float = 0.0


@dataclass
class SolveResult:
    status: str
    worlds_used: int
    max_worlds: int
    model_verified: bool | None
    times: SolveTimes


def _print_line(line):
    print(line, flush=True)


def get_all_atomic_vars(node):
    if isinstance(node, parser.ast.Var):
        return {node.name}
    if isinstance(node, parser.ast.Not):
        return get_all_atomic_vars(node.operand)
    if isinstance(node, (parser.ast.And, parser.ast.Or)):
        return get_all_atomic_vars(node.left) | get_all_atomic_vars(node.right)
    if isinstance(node, (parser.ast.Box, parser.ast.Diamond)):
        return get_all_atomic_vars(node.operand)
    return set()


def simplify_ast(ast_node):
    nnf_form = ast_node.accept(nnf.ToNNF())
    return nnf_form.accept(normal_form.ModalCollapse())


def world_bounds(nnf_form, enable_iwb):
    max_worlds = dcc.compute_dcc_worlds(nnf_form)
    if enable_iwb and max_worlds > 15:
        steps = [5, 12, 25, 50, 100, 180, max_worlds]
        bounds = sorted({bound for bound in steps if bound < max_worlds} | {max_worlds})
    else:
        bounds = [max_worlds]
    return max_worlds, bounds


def translate_for_bound(nnf_form, worlds, encoding, verbose, emit):
    emit(f"Stage: SAT translation (W={worlds})")
    start = time.perf_counter()
    if encoding == "constraints":
        ctx = Context()
        translator = encodings.ToSATConstraint(size=worlds, ctx=ctx)
    else:
        ctx = None
        translator = encodings.ToSAT(size=worlds)
    boolean_formula = nnf_form.accept(translator, 1)
    if verbose:
        emit(f"Boolean Formula (W={worlds}):")
        emit(str(boolean_formula))
    return translator, boolean_formula, ctx, time.perf_counter() - start


def setup_solver(boolean_formula, translator, ctx, encoding, worlds, emit):
    emit(f"Stage: Z3 setup (W={worlds})")
    start = time.perf_counter()
    if encoding == "constraints":
        solver = Solver(ctx=ctx)
        solver.add(boolean_formula)
        for constraint in translator.aux_constraints:
            solver.add(constraint)
    else:
        solver = Solver()
        if is_and(boolean_formula):
            solver.add(*boolean_formula.children())
        else:
            solver.add(boolean_formula)
    return solver, time.perf_counter() - start


def check_solver(solver, worlds, emit):
    emit(f"Stage: Z3 solving (W={worlds})")
    start = time.perf_counter()
    result = solver.check()
    return result, time.perf_counter() - start


def verify_model(nnf_form, model, worlds, encoding, final_ctx, verbose, emit):
    emit("Stage: Model verification")
    start = time.perf_counter()

    if verbose:
        declarations = (
            decl
            for decl in model.decls()
            if not decl.name().startswith(("khsat_box!", "khsat_diamond!"))
        )
        emit("[\n" + ",\n".join(
            f"{decl.name()} = {model[decl]}" for decl in declarations
        ) + "]")

    all_vars = get_all_atomic_vars(nnf_form)
    worlds_list = list(range(1, worlds + 1))
    ctx = final_ctx if encoding == "constraints" else main_ctx()
    valuation = {}
    for world in worlds_list:
        for name in all_vars:
            z3_var = Bool(f"{name}@{world}", ctx=ctx)
            value = model.eval(z3_var, model_completion=True)
            valuation[(name, world)] = is_true(value)

    checker = S5ModelChecker(
        worlds=worlds_list,
        valuation=valuation,
        root_world=1,
    )
    verified = checker.verify(nnf_form)
    emit(f"[Model Checker: {'VERIFIED' if verified else 'FAILED'}]")
    return verified, time.perf_counter() - start


def _print_summary(result, emit):
    emit("Stage: Complete")
    emit(f"The formula is {result.status}.")
    emit(
        f"DCC Worlds: {result.worlds_used} "
        f"(Max limit: {result.max_worlds})"
    )
    emit(f"Total time: {result.times.total:.6f}")


def _solve_parsed(ast_node, encoding, enable_iwb, verbose, emit, overall_start):
    times = SolveTimes()

    emit("Stage: NNF/Simplify")
    start = time.perf_counter()
    simplified = simplify_ast(ast_node)
    times.nnf = time.perf_counter() - start
    if verbose:
        emit("NNF Formula:")
        emit(str(simplified))
    emit(f"NNF/Simplify time: {times.nnf:.6f}")

    emit("Stage: DCC")
    start = time.perf_counter()
    max_worlds, bounds = world_bounds(simplified, enable_iwb)
    times.dcc = time.perf_counter() - start
    emit(f"DCC time: {times.dcc:.6f}")
    emit(f"DCC Worlds: {max_worlds} (Max limit: {max_worlds})")

    result_status = unknown
    final_worlds = max_worlds
    final_model = None
    final_ctx = None

    for worlds in bounds:
        translator, formula, ctx, translation_time = translate_for_bound(
            simplified, worlds, encoding, verbose, emit
        )
        times.translation += translation_time
        emit(f"SAT translation time: {times.translation:.6f}")
        emit(f"To SAT time: {times.dcc + times.translation:.6f}")

        solver, setup_time = setup_solver(
            formula, translator, ctx, encoding, worlds, emit
        )
        times.solver_setup += setup_time
        emit(f"Z3 setup time: {times.solver_setup:.6f}")

        check_result, z3_time = check_solver(solver, worlds, emit)
        times.z3 += z3_time
        emit(f"Z3 time: {times.z3:.6f}")

        if check_result == sat:
            result_status = sat
            final_worlds = worlds
            final_model = solver.model()
            if encoding == "constraints":
                final_ctx = ctx
            break

        if check_result == unsat:
            result_status = unsat
        if encoding == "constraints":
            del solver, formula, translator, ctx
            gc.collect()

    verified = None
    if result_status == sat and final_model is not None:
        verified, times.verification = verify_model(
            simplified,
            final_model,
            final_worlds,
            encoding,
            final_ctx,
            verbose,
            emit,
        )
        emit(f"Model verification time: {times.verification:.6f}")

    if result_status == sat:
        status = "SAT"
    elif result_status == unsat:
        status = "UNSAT"
    else:
        status = "UNKNOWN"

    times.total = time.perf_counter() - overall_start
    result = SolveResult(
        status=status,
        worlds_used=final_worlds,
        max_worlds=max_worlds,
        model_verified=verified,
        times=times,
    )
    _print_summary(result, emit)
    return result


def solve_ast(ast_node, encoding="direct", enable_iwb=True, verbose=False, emit=None):
    if encoding not in ("direct", "constraints"):
        raise ValueError("encoding must be 'direct' or 'constraints'")
    emit = _print_line if emit is None else emit
    return _solve_parsed(
        ast_node,
        encoding,
        enable_iwb,
        verbose,
        emit,
        time.perf_counter(),
    )


def solve_formula(
    formula,
    intohylo=False,
    enable_iwb=True,
    verbose=False,
    encoding="direct",
    emit=None,
):
    if encoding not in ("direct", "constraints"):
        raise ValueError("encoding must be 'direct' or 'constraints'")
    emit = _print_line if emit is None else emit
    overall_start = time.perf_counter()

    emit("Stage: Parse")
    start = time.perf_counter()
    ast_node = parser.parse(formula, intohylo=intohylo)
    parse_time = time.perf_counter() - start
    if verbose:
        emit("Parsed Formula:")
        emit(str(ast_node))
    emit(f"Parse time: {parse_time:.6f}")

    result = _solve_parsed(
        ast_node,
        encoding,
        enable_iwb,
        verbose,
        emit,
        overall_start,
    )
    result.times.parse = parse_time
    return result


def satS5(formula, intohylo=False, enable_iwb=True, verbose=False, encoding="direct"):
    return solve_formula(
        formula,
        intohylo=intohylo,
        enable_iwb=enable_iwb,
        verbose=verbose,
        encoding=encoding,
    )


def validate_file(path):
    if not os.path.exists(path):
        raise argparse.ArgumentTypeError(f"Couldn't find {path}.")
    return path


def main(argv=None):
    arg_parser = argparse.ArgumentParser(
        description="S5 modal logic solver with DCC and IWB"
    )
    arg_parser.add_argument("-v", "--verbose", action="store_true")
    arg_parser.add_argument(
        "-f", "--file", dest="file", type=validate_file, metavar="FILE"
    )
    arg_parser.add_argument("--intohylo", action="store_true")
    arg_parser.add_argument(
        "--encoding",
        choices=("direct", "constraints"),
        default="direct",
        help="SAT encoding to use (default: direct)",
    )
    arg_parser.add_argument("-i", "--inline", dest="form", metavar="FORMULA")
    args = arg_parser.parse_args(argv)

    if args.form:
        solve_formula(
            args.form,
            intohylo=args.intohylo,
            verbose=args.verbose,
            encoding=args.encoding,
        )
    elif args.file:
        with open(args.file, "r", encoding="utf-8") as formula_file:
            solve_formula(
                formula_file.read(),
                intohylo=args.intohylo,
                verbose=args.verbose,
                encoding=args.encoding,
            )
    else:
        arg_parser.print_help(sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
