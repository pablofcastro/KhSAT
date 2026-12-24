"""Shared helpers for S5 benchmark scripts."""

import argparse
import re
from pathlib import Path

from s5 import ast, diamond_visitor, nnf, parser
from s5.solver import DIAMOND_WORLDS_MODES, ENCODINGS, S5NF_MODES

FILENAME_PATTERN = re.compile(
    r"^formula(\d+)-(\d+)-(\d+)-(\d+)-([\d.]+)(?:-([\d.]+))?\.(s5|intohylo)$"
)

SOLVER_METRICS = {
    "Parse time:": ("parse_time", r"Parse time:\s*([0-9.]+)"),
    "NNF/Simplify time:": ("nnf_time", r"NNF/Simplify time:\s*([0-9.]+)"),
    "NNF time:": ("nnf_time", r"NNF time:\s*([0-9.]+)"),
    "DCC time:": ("dcc_time", r"DCC time:\s*([0-9.]+)"),
    "SAT translation time:": (
        "translation_time",
        r"SAT translation time:\s*([0-9.]+)",
    ),
    "Translation time:": ("translation_time", r"Translation time:\s*([0-9.]+)"),
    "Z3 setup time:": ("solver_setup_time", r"Z3 setup time:\s*([0-9.]+)"),
    "To SAT time:": ("to_sat_time", r"To SAT time:\s*([0-9.]+)"),
    "Z3 time:": ("z3_time", r"Z3 time:\s*([0-9.]+)"),
    "Model verification time:": (
        "verification_time",
        r"Model verification time:\s*([0-9.]+)",
    ),
    "Total time:": ("total_time", r"Total time:\s*([0-9.]+)"),
}


def list_formulas(folder, suffixes=(".s5", ".intohylo")):
    folder = Path(folder)
    return sorted(
        path
        for path in folder.rglob("*")
        if path.is_file() and path.suffix in suffixes
    )


def formula_syntax(path, override="auto"):
    if override in ("s5", "intohylo"):
        return override
    return "intohylo" if Path(path).suffix == ".intohylo" else "s5"


def formula_family(path, root=None):
    """Infer a stable formula family from its folder layout or filename."""
    path = Path(path)
    if root is not None:
        try:
            relative = path.resolve().relative_to(Path(root).resolve())
            if len(relative.parts) > 1:
                return relative.parts[-2]
        except ValueError:
            pass

    if FILENAME_PATTERN.match(path.name):
        return "generated"

    stem = path.stem
    match = re.match(r"^(.*?)_n\.txt(?:\.\d+)?$", stem)
    if match:
        return match.group(1)

    base = re.sub(r"(?:[._]\d+)+$", "", stem)
    for separator in ("_", "-"):
        if separator in base:
            prefix = base.split(separator, 1)[0]
            if prefix:
                return prefix
    return base or stem


def count_operators(node):
    if isinstance(node, ast.Var) or isinstance(node, (ast.Top, ast.Bot)):
        return 0, 0
    if isinstance(node, ast.Not):
        return count_operators(node.operand)
    if isinstance(node, ast.Box):
        boxes, diamonds = count_operators(node.operand)
        return boxes + 1, diamonds
    if isinstance(node, ast.Diamond):
        boxes, diamonds = count_operators(node.operand)
        return boxes, diamonds + 1
    if isinstance(node, (ast.And, ast.Or)):
        left_boxes, left_diamonds = count_operators(node.left)
        right_boxes, right_diamonds = count_operators(node.right)
        return left_boxes + right_boxes, left_diamonds + right_diamonds
    return 0, 0


def analyze_formula(path, syntax="auto"):
    text = Path(path).read_text(encoding="utf-8")
    parsed = parser.parse(text, intohylo=formula_syntax(path, syntax) == "intohylo")
    boxes, diamonds = count_operators(parsed)
    nnf_form = parsed.accept(nnf.ToNNF())
    worlds = nnf_form.accept(diamond_visitor.DiamondVisitor()) + 1
    return {
        "worlds": worlds,
        "boxes": boxes,
        "diamonds": diamonds,
        "modal_ratio": diamonds / boxes if boxes else 999.9,
    }


def filename_metadata(path):
    match = FILENAME_PATTERN.match(Path(path).name)
    if not match:
        return {}
    form, n, m, clause_size, diamonds, boxes, _ = match.groups()
    metadata = {
        "form": int(form),
        "n": int(n),
        "m": int(m),
        "l": int(clause_size),
        "ratio": round(int(m) / int(n), 4),
        "diamonds": int(diamonds),
    }
    if boxes is not None:
        metadata["boxes"] = int(float(boxes))
    return metadata


def empty_solver_metrics():
    return {
        "result": "ERR",
        "worlds": -1,
        "model_verified": "",
        "parse_time": -1.0,
        "nnf_time": -1.0,
        "dcc_time": -1.0,
        "translation_time": -1.0,
        "solver_setup_time": -1.0,
        "to_sat_time": -1.0,
        "z3_time": -1.0,
        "verification_time": -1.0,
        "total_time": -1.0,
    }


def parse_s5_output(output):
    metrics = empty_solver_metrics()
    for line in output.splitlines():
        if "DCC Worlds:" in line:
            match = re.search(r"DCC Worlds:\s*(\d+)", line)
            if match:
                metrics["worlds"] = int(match.group(1))
        for label, (field, pattern) in SOLVER_METRICS.items():
            if label in line:
                match = re.search(pattern, line)
                if match:
                    metrics[field] = float(match.group(1))
                break
        verdict = re.search(r"The formula is\s+(SAT|UNSAT)\.", line, re.IGNORECASE)
        if verdict:
            metrics["result"] = verdict.group(1).upper()
        elif "Model Checker: VERIFIED" in line:
            metrics["model_verified"] = True
        elif "Model Checker: FAILED" in line:
            metrics["model_verified"] = False
    return metrics


def add_solver_optimization_args(arg_parser):
    """Register the S5 solver optimization flags on a benchmark CLI parser."""
    arg_parser.add_argument(
        "--encoding",
        choices=ENCODINGS,
        default="direct",
        help="SAT encoding: direct, constraints, tseitin, or cnf (default: direct)",
    )
    arg_parser.add_argument(
        "--diamond-worlds",
        choices=DIAMOND_WORLDS_MODES,
        default="all",
        help="Diamond translation mode (default: all)",
    )
    arg_parser.add_argument(
        "--s5nf",
        choices=S5NF_MODES,
        default="collapse",
        help="S5 normal form (default: collapse)",
    )
    arg_parser.add_argument(
        "--iwb",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Enable/disable Incremental World Bound (default: --iwb)",
    )


def solver_cli_flags(args):
    """Build CLI flags for s5_solver_dcc.py from parsed benchmark args."""
    return [
        "--encoding",
        args.encoding,
        "--diamond-worlds",
        args.diamond_worlds,
        "--s5nf",
        args.s5nf,
        "--iwb" if args.iwb else "--no-iwb",
    ]


def solver_config_tag(args):
    """Return '' for default solver options, or a compact config suffix."""
    if (
        args.encoding == "direct"
        and args.diamond_worlds == "all"
        and args.s5nf == "collapse"
        and args.iwb
    ):
        return ""
    iwb_tag = "iwb" if args.iwb else "noiwb"
    return f"{args.encoding}-{args.diamond_worlds}-{args.s5nf}-{iwb_tag}"
