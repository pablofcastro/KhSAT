"""S5 solving pipeline: parsing, S5-NF, DCC/IWB, SAT/CNF encoding and Z3."""

import argparse
import os
import sys
import time
from dataclasses import dataclass

from z3 import Bool, Solver, is_and, is_true, main_ctx, sat, unknown, unsat

from . import dcc, encodings, legacy, nnf, normal_form, parser, to_cnf
from .legacy import get_model
from .model_checker import S5ModelChecker

sys.setrecursionlimit(100000)

ENCODINGS = ("direct", "constraints", "tseitin", "cnf")
CNF_ENCODINGS = ("cnf", "tseitin")
DIAMOND_WORLDS_MODES = ("all", "fixed")
S5NF_MODES = ("collapse", "flatten")


def _is_cnf_encoding(encoding):
    return encoding in CNF_ENCODINGS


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


def simplify_ast(ast_node, s5nf="collapse"):
    nnf_form = ast_node.accept(nnf.ToNNF())
    collapsed = nnf_form.accept(normal_form.ModalCollapse())
    if s5nf == "flatten":
        flattened = normal_form.ModalFlatten().flatten(collapsed)
        return collapsed, flattened
    return collapsed, collapsed


def world_bounds(nnf_form, enable_iwb):
    max_worlds = dcc.compute_dcc_worlds(nnf_form)
    if enable_iwb and max_worlds > 15:
        steps = [5, 12, 25, 50, 100, 180, max_worlds]
        bounds = sorted({bound for bound in steps if bound < max_worlds} | {max_worlds})
    else:
        bounds = [max_worlds]
    return max_worlds, bounds


def translate_for_bound(
    nnf_form, worlds, encoding, diamond_world_map, verbose, emit
):
    emit(f"Stage: SAT translation (W={worlds})")
    start = time.perf_counter()
    if _is_cnf_encoding(encoding):
        translator = to_cnf.ToCNF(
            size=worlds,
            diamond_world_map=diamond_world_map,
            bidirectional=(encoding == "tseitin"),
        )
        translator.assert_root(nnf_form, 1)
        payload = translator.to_dimacs()
    elif encoding == "constraints":
        translator = encodings.ToSATConstraint(
            size=worlds, diamond_world_map=diamond_world_map
        )
        payload = nnf_form.accept(translator, 1)
    else:
        translator = encodings.ToSAT(
            size=worlds, diamond_world_map=diamond_world_map
        )
        payload = nnf_form.accept(translator, 1)
    if verbose:
        emit(f"Boolean Formula (W={worlds}):")
        emit(str(payload))
    return translator, payload, time.perf_counter() - start


def setup_solver(payload, encoding, worlds, emit, translator=None):
    emit(f"Stage: Z3 setup (W={worlds})")
    start = time.perf_counter()
    solver = Solver()
    if _is_cnf_encoding(encoding):
        solver.from_string(payload)
    elif encoding == "constraints":
        if is_and(payload):
            solver.add(*payload.children())
        else:
            solver.add(payload)
        if translator is not None and translator.aux_constraints:
            solver.add(*translator.aux_constraints)
    elif is_and(payload):
        solver.add(*payload.children())
    else:
        solver.add(payload)
    return solver, time.perf_counter() - start


def check_solver(solver, worlds, emit):
    emit(f"Stage: Z3 solving (W={worlds})")
    start = time.perf_counter()
    result = solver.check()
    return result, time.perf_counter() - start


def _try_bound(
    simplified, worlds, encoding, diamond_world_map, verbose, emit, times
):
    translator, payload, translation_time = translate_for_bound(
        simplified, worlds, encoding, diamond_world_map, verbose, emit
    )
    times.translation += translation_time
    emit(f"SAT translation time: {times.translation:.6f}")
    emit(f"To SAT time: {times.dcc + times.translation:.6f}")

    solver, setup_time = setup_solver(
        payload, encoding, worlds, emit, translator=translator
    )
    times.solver_setup += setup_time
    emit(f"Z3 setup time: {times.solver_setup:.6f}")

    check_result, z3_time = check_solver(solver, worlds, emit)
    times.z3 += z3_time
    emit(f"Z3 time: {times.z3:.6f}")
    return check_result, solver, translator


def verify_model(verify_ast, model, worlds, encoding, translator, verbose, emit):
    emit("Stage: Model verification")
    start = time.perf_counter()

    all_vars = get_all_atomic_vars(verify_ast)
    worlds_list = list(range(1, worlds + 1))

    if _is_cnf_encoding(encoding):
        valuation = translator.extract_valuation(model, all_vars, worlds_list)
    else:
        ctx = main_ctx()
        valuation = {}
        for world in worlds_list:
            for name in all_vars:
                z3_var = Bool(f"{name}@{world}", ctx=ctx)
                value = model.eval(z3_var, model_completion=True)
                valuation[(name, world)] = is_true(value)

    if verbose:
        emit(
            "[\n"
            + ",\n".join(
                f"{name}@{world} = {valuation[(name, world)]}"
                for world in worlds_list
                for name in sorted(all_vars)
            )
            + "]"
        )

    checker = S5ModelChecker(
        worlds=worlds_list,
        valuation=valuation,
        root_world=1,
    )
    verified = checker.verify(verify_ast)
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


def _validate_options(encoding, diamond_worlds, s5nf):
    if encoding not in ENCODINGS:
        raise ValueError(f"encoding must be one of {ENCODINGS}")
    if diamond_worlds not in DIAMOND_WORLDS_MODES:
        raise ValueError(f"diamond_worlds must be one of {DIAMOND_WORLDS_MODES}")
    if s5nf not in S5NF_MODES:
        raise ValueError(f"s5nf must be one of {S5NF_MODES}")


def _solve_parsed(
    ast_node,
    encoding,
    diamond_worlds,
    s5nf,
    enable_iwb,
    verbose,
    emit,
    overall_start,
    parse_time=0.0,
):
    times = SolveTimes(parse=parse_time)

    emit("Stage: NNF/Simplify")
    start = time.perf_counter()
    verify_ast, simplified = simplify_ast(ast_node, s5nf=s5nf)
    times.nnf = time.perf_counter() - start
    if verbose:
        emit("NNF Formula:")
        emit(str(simplified))
    emit(f"NNF/Simplify time: {times.nnf:.6f}")

    result_status = unknown
    final_model = None
    final_translator = None

    emit("Stage: DCC")
    start = time.perf_counter()
    if diamond_worlds == "fixed":
        (shared_worlds, shared_map), (unshared_worlds, unshared_map) = (
            dcc.assign_diamond_worlds(simplified)
        )
        max_worlds = shared_worlds
        times.dcc = time.perf_counter() - start
        emit(f"DCC time: {times.dcc:.6f}")
        emit(f"DCC Worlds: {max_worlds} (Max limit: {max_worlds})")

        final_worlds = shared_worlds
        check_result, solver, translator = _try_bound(
            simplified, shared_worlds, encoding, shared_map, verbose, emit, times
        )
        if check_result == sat:
            result_status = sat
            final_model = solver.model()
            final_translator = translator
        elif check_result == unsat:
            result_status = unsat
            if shared_worlds < unshared_worlds:
                emit(
                    f"Shared diamond worlds UNSAT (W={shared_worlds}): "
                    f"retrying with unshared bound W={unshared_worlds}"
                )
                check_result, solver, translator = _try_bound(
                    simplified,
                    unshared_worlds,
                    encoding,
                    unshared_map,
                    verbose,
                    emit,
                    times,
                )
                final_worlds = unshared_worlds
                if check_result == sat:
                    result_status = sat
                    final_model = solver.model()
                    final_translator = translator
                elif check_result == unsat:
                    result_status = unsat
    else:
        max_worlds, bounds = world_bounds(simplified, enable_iwb)
        times.dcc = time.perf_counter() - start
        emit(f"DCC time: {times.dcc:.6f}")
        emit(f"DCC Worlds: {max_worlds} (Max limit: {max_worlds})")

        final_worlds = max_worlds
        for worlds in bounds:
            check_result, solver, translator = _try_bound(
                simplified, worlds, encoding, None, verbose, emit, times
            )
            if check_result == sat:
                result_status = sat
                final_worlds = worlds
                final_model = solver.model()
                final_translator = translator
                break
            if check_result == unsat:
                result_status = unsat

        safe_worlds = dcc.count_effective_diamonds(simplified) + 1
        if result_status == unsat and safe_worlds > max_worlds:
            emit(f"DCC bound UNSAT: retrying with safe bound W={safe_worlds}")
            check_result, solver, translator = _try_bound(
                simplified, safe_worlds, encoding, None, verbose, emit, times
            )
            if check_result == sat:
                result_status = sat
                final_worlds = safe_worlds
                final_model = solver.model()
                final_translator = translator
            elif check_result == unsat:
                result_status = unsat
                final_worlds = safe_worlds

    # Exclude model verification from Total time for fair comparison against solvers
    # that do not run an independent Kripke model checker (e.g. Cheetah).
    times.total = time.perf_counter() - overall_start

    verified = None
    if result_status == sat and final_model is not None:
        verified, times.verification = verify_model(
            verify_ast,
            final_model,
            final_worlds,
            encoding,
            final_translator,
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

    result = SolveResult(
        status=status,
        worlds_used=final_worlds,
        max_worlds=max_worlds,
        model_verified=verified,
        times=times,
    )
    _print_summary(result, emit)
    return result


def solve_ast(
    ast_node,
    encoding="direct",
    diamond_worlds="all",
    s5nf="collapse",
    enable_iwb=True,
    verbose=False,
    emit=None,
):
    _validate_options(encoding, diamond_worlds, s5nf)
    emit = _print_line if emit is None else emit
    return _solve_parsed(
        ast_node,
        encoding,
        diamond_worlds,
        s5nf,
        enable_iwb,
        verbose,
        emit,
        time.perf_counter(),
    )


def solve_formula(
    formula,
    intohylo=False,
    encoding="direct",
    diamond_worlds="all",
    s5nf="collapse",
    enable_iwb=True,
    verbose=False,
    emit=None,
):
    _validate_options(encoding, diamond_worlds, s5nf)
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

    return _solve_parsed(
        ast_node,
        encoding,
        diamond_worlds,
        s5nf,
        enable_iwb,
        verbose,
        emit,
        overall_start,
        parse_time=parse_time,
    )


def validate_file(path):
    if not os.path.exists(path):
        raise argparse.ArgumentTypeError(f"Couldn't find {path}.")
    return path


def main(argv=None):
    arg_parser = argparse.ArgumentParser(
        description="S5 modal logic solver with DCC, S5-NF, IWB and CNF encoding"
    )
    arg_parser.add_argument("-v", "--verbose", action="store_true")
    arg_parser.add_argument(
        "-f", "--file", dest="file", type=validate_file, metavar="FILE"
    )
    arg_parser.add_argument("--intohylo", action="store_true")
    arg_parser.add_argument(
        "--encoding",
        choices=ENCODINGS,
        default="direct",
        help=(
            "SAT encoding: direct Z3 AST, constraints (Z3 AST with modal aux vars), "
            "tseitin (bidirectional DIMACS CNF), or cnf (Plaisted-Greenbaum DIMACS CNF) "
            "(default: direct)"
        ),
    )
    arg_parser.add_argument(
        "--diamond-worlds",
        choices=DIAMOND_WORLDS_MODES,
        default="all",
        help="Diamond translation: disjunction over all worlds or fixed witness (default: all)",
    )
    arg_parser.add_argument(
        "--s5nf",
        choices=S5NF_MODES,
        default="collapse",
        help="S5 normal form: adjacent collapse or depth-1 flatten (default: collapse)",
    )
    arg_parser.add_argument(
        "--iwb",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Enable/disable Incremental World Bound (default: --iwb)",
    )
    arg_parser.add_argument(
        "--legacy",
        action="store_true",
        help="Run legacy direct encoding without DCC/IWB",
    )
    arg_parser.add_argument("-i", "--inline", dest="form", metavar="FORMULA")
    args = arg_parser.parse_args(argv)

    if args.legacy and (
        args.encoding != "direct"
        or args.diamond_worlds != "all"
        or args.s5nf != "collapse"
        or not args.iwb
    ):
        arg_parser.error(
            "--legacy cannot be combined with optimization flags "
            "(--encoding, --diamond-worlds, --s5nf, --no-iwb)"
        )

    if args.form:
        formula_text = args.form
    elif args.file:
        with open(args.file, "r", encoding="utf-8") as formula_file:
            formula_text = formula_file.read()
    else:
        arg_parser.print_help(sys.stderr)
        return 1

    if args.legacy:
        legacy.solve_formula(
            formula_text,
            intohylo=args.intohylo,
            verbose=args.verbose,
        )
    else:
        solve_formula(
            formula_text,
            intohylo=args.intohylo,
            encoding=args.encoding,
            diamond_worlds=args.diamond_worlds,
            s5nf=args.s5nf,
            enable_iwb=args.iwb,
            verbose=args.verbose,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
