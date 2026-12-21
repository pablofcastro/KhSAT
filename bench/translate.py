#!/usr/bin/env python3

import argparse
import sys
from pathlib import Path

from lark.exceptions import UnexpectedInput

ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR))

from khsat.s5 import ast, parser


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


def main():
    parser = argparse.ArgumentParser(
        description="Translate an S5 formula file to IntoHylo format."
    )
    parser.add_argument("input", type=Path, help="file containing an S5 formula")
    parser.add_argument("output", type=Path, help="destination IntoHylo file")
    args = parser.parse_args()

    try:
        source = args.input.read_text(encoding="utf-8")
    except OSError as exc:
        parser.error(f"cannot read input file {args.input}: {exc}")

    try:
        result = translate_formula(source)
    except UnexpectedInput as exc:
        parser.error(f"invalid S5 formula in {args.input}:\n{exc}")
    except ValueError as exc:
        parser.error(str(exc))

    try:
        args.output.write_text(result, encoding="utf-8")
    except OSError as exc:
        parser.error(f"cannot write output file {args.output}: {exc}")

    print(f"Generated: {args.output}")


if __name__ == "__main__":
    main()
