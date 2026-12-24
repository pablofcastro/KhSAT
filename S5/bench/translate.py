#!/usr/bin/env python3

import argparse
import csv
import sys
from pathlib import Path

from lark.exceptions import UnexpectedInput

ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR))

from core import ast, parser


def _to_intohylo(node, variables):
    if isinstance(node, ast.Var):
        if node.name not in variables:
            variables[node.name] = f"p{len(variables) + 1}"
        return variables[node.name]
    if isinstance(node, ast.Top):
        return "true"
    if isinstance(node, ast.Bot):
        return "false"
    if isinstance(node, ast.Not):
        return f"~{_to_intohylo(node.operand, variables)}"
    if isinstance(node, ast.Box):
        return f"[r1] {_to_intohylo(node.operand, variables)}"
    if isinstance(node, ast.Diamond):
        return f"<r1> {_to_intohylo(node.operand, variables)}"
    if isinstance(node, ast.And):
        left = _to_intohylo(node.left, variables)
        right = _to_intohylo(node.right, variables)
        return f"({left} & {right})"
    if isinstance(node, ast.Or):
        left = _to_intohylo(node.left, variables)
        right = _to_intohylo(node.right, variables)
        return f"({left} | {right})"
    raise TypeError(f"Unsupported formula node: {type(node).__name__}")


def _ast_signature(node, variable_names=None):
    """Return a structural representation, optionally renaming variables."""
    if isinstance(node, ast.Var):
        name = node.name
        if variable_names is not None:
            name = variable_names.get(name, name)
        return (ast.Var, name)
    if isinstance(node, (ast.Top, ast.Bot)):
        return (type(node),)
    if isinstance(node, (ast.Not, ast.Box, ast.Diamond)):
        return (type(node), _ast_signature(node.operand, variable_names))
    if isinstance(node, (ast.And, ast.Or)):
        return (
            type(node),
            _ast_signature(node.left, variable_names),
            _ast_signature(node.right, variable_names),
        )
    raise TypeError(f"Unsupported formula node: {type(node).__name__}")


def translate_formula(text):
    """Translate to IntoHylo and verify the generated AST matches the input."""
    formula_ast = parser.parse(text)
    variables = {}
    translated = _to_intohylo(formula_ast, variables)
    result = f"begin {translated} end\n"

    original_names = {into_name: source_name for source_name, into_name in variables.items()}
    try:
        translated_ast = parser.parse(result, intohylo=True)
    except UnexpectedInput as exc:
        raise ValueError(
            "round-trip validation failed: generated formula is not valid IntoHylo"
        ) from exc

    if _ast_signature(formula_ast) != _ast_signature(translated_ast, original_names):
        raise ValueError(
            "round-trip validation failed: translated formula differs from input"
        )

    return result


def select_instances_from_csv(csv_path, result_filter=None):
    """Return unique instance names from a benchmark CSV, optionally filtered by result."""
    target = result_filter.strip().upper() if result_filter else None
    selected = []
    seen = set()
    with Path(csv_path).open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            instance = (row.get("instance") or "").strip()
            if not instance or instance in seen:
                continue
            verdict = (row.get("result") or "").strip().upper().rstrip(".")
            if target is not None and verdict != target:
                continue
            seen.add(instance)
            selected.append(instance)
    return selected


def translate_batch(
    input_dir,
    output_dir,
    from_csv=None,
    result_filter=None,
    limit=None,
):
    """Translate a directory (or CSV-filtered subset) of .s5 formulas to IntoHylo."""
    input_dir = Path(input_dir)
    output_dir = Path(output_dir)
    if not input_dir.is_dir():
        raise ValueError(f"Input directory not found: {input_dir}")

    all_s5 = sorted(
        path for path in input_dir.rglob("*.s5") if path.is_file()
    )
    by_name = {path.name: path for path in all_s5}

    if from_csv is not None:
        names = select_instances_from_csv(from_csv, result_filter=result_filter)
        sources = []
        missing = []
        for name in names:
            if name in by_name:
                sources.append(by_name[name])
            else:
                missing.append(name)
        if missing:
            raise ValueError(
                f"{len(missing)} CSV instance(s) not found in {input_dir}: "
                f"{', '.join(missing[:5])}"
            )
    else:
        sources = all_s5

    if limit is not None:
        if limit < 1:
            raise ValueError("--limit must be at least 1")
        sources = sources[:limit]

    output_dir.mkdir(parents=True, exist_ok=True)
    generated = []
    for source_path in sources:
        rel = source_path.relative_to(input_dir)
        dest_path = (output_dir / rel).with_suffix(".intohylo")
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        translated = translate_formula(source_path.read_text(encoding="utf-8"))
        dest_path.write_text(translated, encoding="utf-8")
        generated.append(dest_path)
    return generated


def main(argv=None):
    arg_parser = argparse.ArgumentParser(
        description=(
            "Translate S5 formula file(s) to IntoHylo format with round-trip "
            "AST verification."
        )
    )
    arg_parser.add_argument(
        "input",
        nargs="?",
        type=Path,
        help="single file containing an S5 formula",
    )
    arg_parser.add_argument(
        "output",
        nargs="?",
        type=Path,
        help="destination IntoHylo file (for single-file mode)",
    )
    arg_parser.add_argument(
        "--input-dir",
        type=Path,
        help="directory of .s5 formulas to translate in batch mode",
    )
    arg_parser.add_argument(
        "--output-dir",
        type=Path,
        help="destination directory for batch-translated .intohylo files",
    )
    arg_parser.add_argument(
        "--from-csv",
        type=Path,
        help="optional bench.run CSV used to select instances in batch mode",
    )
    arg_parser.add_argument(
        "--result",
        help="filter --from-csv rows by verdict (e.g. UNSAT or SAT)",
    )
    arg_parser.add_argument(
        "--limit",
        type=int,
        help="maximum number of formulas to translate in batch mode",
    )
    args = arg_parser.parse_args(argv)

    batch_mode = any(
        value is not None
        for value in (
            args.input_dir,
            args.output_dir,
            args.from_csv,
            args.result,
            args.limit,
        )
    )

    if batch_mode:
        if args.input is not None or args.output is not None:
            arg_parser.error("cannot combine positional input/output with batch flags")
        if args.input_dir is None or args.output_dir is None:
            arg_parser.error("batch mode requires both --input-dir and --output-dir")
        if args.result is not None and args.from_csv is None:
            arg_parser.error("--result requires --from-csv")
        try:
            generated = translate_batch(
                args.input_dir,
                args.output_dir,
                from_csv=args.from_csv,
                result_filter=args.result,
                limit=args.limit,
            )
        except (OSError, UnexpectedInput, ValueError) as exc:
            arg_parser.error(str(exc))
        print(f"Translated {len(generated)} formula(s) into {args.output_dir}")
        return 0

    if args.input is None or args.output is None:
        arg_parser.error(
            "provide positional <input> <output>, or use --input-dir and --output-dir"
        )

    try:
        source = args.input.read_text(encoding="utf-8")
    except OSError as exc:
        arg_parser.error(f"cannot read input file {args.input}: {exc}")

    try:
        result = translate_formula(source)
    except UnexpectedInput as exc:
        arg_parser.error(f"invalid S5 formula in {args.input}:\n{exc}")
    except ValueError as exc:
        arg_parser.error(str(exc))

    try:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(result, encoding="utf-8")
    except OSError as exc:
        arg_parser.error(f"cannot write output file {args.output}: {exc}")

    print(f"Generated: {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
