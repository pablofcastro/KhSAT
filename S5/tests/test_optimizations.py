"""Flag-matrix verification and unit tests for S5 optimizations.

Tests all 32 combinations of:
- encoding: direct, constraints, tseitin, cnf
- diamond_worlds: all, fixed
- s5nf: collapse, flatten
- enable_iwb: True, False

Every result is cross-checked against the independent naive complete solver
(s5.legacy.get_model) and every SAT answer must pass S5ModelChecker.
"""

import argparse
import itertools
import random
import unittest

from z3 import sat

from bench import common
from core import ast, dcc, encodings, legacy, nnf, normal_form, parser, solver, to_cnf

ALL_CONFIGS = list(
    itertools.product(
        solver.ENCODINGS,
        solver.DIAMOND_WORLDS_MODES,
        solver.S5NF_MODES,
        (True, False),
    )
)

VARIABLES = ["p", "q", "r", "s"]


def reference_status(ast_node):
    return "SAT" if legacy.get_model(ast_node).check() == sat else "UNSAT"


def random_formula(rng, depth=0, max_depth=3):
    if depth >= max_depth or (depth > 0 and rng.random() < 0.30):
        choice = rng.random()
        if choice < 0.05:
            return ast.Top()
        if choice < 0.10:
            return ast.Bot()
        return ast.Var(rng.choice(VARIABLES))
    kind = rng.choice(["not", "and", "or", "box", "diamond"])
    if kind == "not":
        return ast.Not(random_formula(rng, depth + 1, max_depth))
    if kind == "and":
        return ast.And(
            random_formula(rng, depth + 1, max_depth),
            random_formula(rng, depth + 1, max_depth),
        )
    if kind == "or":
        return ast.Or(
            random_formula(rng, depth + 1, max_depth),
            random_formula(rng, depth + 1, max_depth),
        )
    if kind == "box":
        return ast.Box(random_formula(rng, depth + 1, max_depth))
    return ast.Diamond(random_formula(rng, depth + 1, max_depth))


HANDCRAFTED_FORMULAS = [
    ("top", "true"),
    ("bot", "false"),
    ("tautology", "p | ~p"),
    ("contradiction", "p & ~p"),
    ("modal_top", "A true & E true"),
    ("modal_bot", "E false"),
    ("box_disj_counterexample", (
        "E a & E b & E c & "
        "A (~a | ~b | x) & A (~a | ~b | ~x) & "
        "A (~a | ~c | y) & A (~a | ~c | ~y) & "
        "A (~b | ~c | z) & A (~b | ~c | ~z)"
    )),
    ("nested_diamonds", "E (p & E (q & ~p))"),
    ("nested_box_or_diamond_sat", "A (p | E (q & A (r | E ~p))) & E ~p"),
    ("nested_box_or_diamond_unsat", "A (p | A q) & E ~p & E ~q"),
    ("duplicate_diamonds_unsat", "E (p & q) & E (p & q) & A (~p | ~q)"),
    ("duplicate_diamonds_sat", "E (p & q) & E (p & q) & E ~p"),
    ("deep_mixed", "A (p | E (q & ~r)) & E (~p & A (r | E ~q)) & E ~r"),
]


class OptimizationMatrixTests(unittest.TestCase):
    def test_handcrafted_all_configs(self):
        self.assertEqual(len(ALL_CONFIGS), 32)
        for name, formula_text in HANDCRAFTED_FORMULAS:
            ast_node = parser.parse(formula_text)
            expected = reference_status(ast_node)
            for encoding, dw, s5nf, iwb in ALL_CONFIGS:
                with self.subTest(
                    case=name,
                    encoding=encoding,
                    diamond_worlds=dw,
                    s5nf=s5nf,
                    iwb=iwb,
                ):
                    result = solver.solve_ast(
                        ast_node,
                        encoding=encoding,
                        diamond_worlds=dw,
                        s5nf=s5nf,
                        enable_iwb=iwb,
                        emit=lambda _: None,
                    )
                    self.assertEqual(result.status, expected)
                    if expected == "SAT":
                        self.assertTrue(result.model_verified)

    def test_random_formulas_all_configs_match_reference(self):
        for seed in range(60):
            rng = random.Random(1000 + seed)
            formula = random_formula(rng, max_depth=rng.randint(2, 4))
            expected = reference_status(formula)
            for encoding, dw, s5nf, iwb in ALL_CONFIGS:
                with self.subTest(
                    seed=seed,
                    encoding=encoding,
                    diamond_worlds=dw,
                    s5nf=s5nf,
                    iwb=iwb,
                ):
                    result = solver.solve_ast(
                        formula,
                        encoding=encoding,
                        diamond_worlds=dw,
                        s5nf=s5nf,
                        enable_iwb=iwb,
                        emit=lambda _: None,
                    )
                    self.assertEqual(result.status, expected)
                    if expected == "SAT":
                        self.assertTrue(result.model_verified)


class ModalFlattenTests(unittest.TestCase):
    def test_flatten_reduces_nested_modalities_to_depth_one(self):
        formula = parser.parse("A (p | E (q & A (r | E ~p))) & E (p & A ~r)")
        nnf_form = formula.accept(nnf.ToNNF()).accept(normal_form.ModalCollapse())
        self.assertTrue(dcc.has_nested_modalities(nnf_form))

        flattener = normal_form.ModalFlatten()
        flattened = flattener.flatten(nnf_form)
        self.assertFalse(dcc.has_nested_modalities(flattened))
        self.assertGreater(len(flattener.definitions), 0)

    def test_flatten_reuses_global_var_for_identical_modal_subformulas(self):
        formula = parser.parse("A (p | E q) & A (r | E q)")
        nnf_form = formula.accept(nnf.ToNNF()).accept(normal_form.ModalCollapse())
        flattener = normal_form.ModalFlatten()
        flattener.flatten(nnf_form)
        self.assertEqual(len(flattener.global_vars), 1)
        self.assertEqual(len(flattener.definitions), 1)


class ToCNFTests(unittest.TestCase):
    def test_structural_hashing_reuses_tseitin_vars(self):
        # Two distinct And AST nodes with identical operand sets share one Tseitin var.
        a = ast.And(ast.Var("p"), ast.Var("q"))
        b = ast.And(ast.Var("q"), ast.Var("p"))
        for bidirectional in (False, True):
            with self.subTest(bidirectional=bidirectional):
                encoder = to_cnf.ToCNF(size=1, bidirectional=bidirectional)
                lit_a = encoder.encode(a, 1)
                lit_b = encoder.encode(b, 1)
                self.assertEqual(lit_a, lit_b)

    def test_tseitin_emits_bidirectional_clauses_vs_plaisted_greenbaum(self):
        and_node = ast.And(ast.And(ast.Var("p"), ast.Var("q")), ast.Var("r"))
        or_node = ast.Or(ast.Or(ast.Var("p"), ast.Var("q")), ast.Var("r"))

        pg_and = to_cnf.ToCNF(size=1, bidirectional=False)
        t_pg_and = pg_and.encode(and_node, 1)
        ts_and = to_cnf.ToCNF(size=1, bidirectional=True)
        t_ts_and = ts_and.encode(and_node, 1)
        self.assertEqual(len(pg_and.clauses), 3)
        self.assertEqual(len(ts_and.clauses), 4)
        self.assertEqual(ts_and.clauses[:3], pg_and.clauses)
        p_id, q_id, r_id = (
            ts_and.var_ids[("p", 1)],
            ts_and.var_ids[("q", 1)],
            ts_and.var_ids[("r", 1)],
        )
        self.assertIn((t_ts_and, -p_id, -q_id, -r_id), ts_and.clauses)
        self.assertNotIn((t_pg_and, -p_id, -q_id, -r_id), pg_and.clauses)

        pg_or = to_cnf.ToCNF(size=1, bidirectional=False)
        pg_or.encode(or_node, 1)
        ts_or = to_cnf.ToCNF(size=1, bidirectional=True)
        t_ts_or = ts_or.encode(or_node, 1)
        self.assertEqual(len(pg_or.clauses), 1)
        self.assertEqual(len(ts_or.clauses), 4)
        self.assertEqual(ts_or.clauses[0], pg_or.clauses[0])
        for name in ("p", "q", "r"):
            self.assertIn((t_ts_or, -ts_or.var_ids[(name, 1)]), ts_or.clauses)

    def test_constraints_encoding_creates_modal_aux_constraints(self):
        formula = parser.parse("A p & E q")
        nnf_form = formula.accept(nnf.ToNNF())
        translator = encodings.ToSATConstraint(size=2)
        translator.visit_and(nnf_form, 1)
        self.assertEqual(len(translator.aux_constraints), 2)
        self.assertEqual(len(translator.modal_aux_vars), 2)

        fixed_translator = encodings.ToSATConstraint(
            size=2, diamond_world_map={"q": 2}
        )
        fixed_translator.visit_and(nnf_form, 1)
        self.assertEqual(len(fixed_translator.aux_constraints), 2)

    def test_fixed_diamond_worlds_retry_message(self):
        formula = (
            "E a & E b & E c & "
            "A (~a | ~b | x) & A (~a | ~b | ~x) & "
            "A (~a | ~c | y) & A (~a | ~c | ~y) & "
            "A (~b | ~c | z) & A (~b | ~c | ~z)"
        )
        lines = []
        result = solver.solve_formula(
            formula,
            encoding="cnf",
            diamond_worlds="fixed",
            s5nf="flatten",
            enable_iwb=False,
            emit=lines.append,
        )
        self.assertEqual(result.status, "SAT")
        self.assertTrue(result.model_verified)
        self.assertEqual(result.worlds_used, 4)
        self.assertTrue(any("retrying with unshared bound W=4" in l for l in lines))

    def test_invalid_options_raise_value_error(self):
        node = ast.Var("p")
        with self.assertRaises(ValueError):
            solver.solve_ast(node, encoding="invalid", emit=lambda _: None)
        with self.assertRaises(ValueError):
            solver.solve_ast(node, diamond_worlds="invalid", emit=lambda _: None)
        with self.assertRaises(ValueError):
            solver.solve_ast(node, s5nf="invalid", emit=lambda _: None)


class BenchOptimizationFlagsTests(unittest.TestCase):
    def test_solver_config_tag_and_cli_flags(self):
        arg_parser = argparse.ArgumentParser()
        common.add_solver_optimization_args(arg_parser)

        defaults = arg_parser.parse_args([])
        self.assertEqual(common.solver_config_tag(defaults), "")
        self.assertEqual(
            common.solver_cli_flags(defaults),
            [
                "--encoding", "direct",
                "--diamond-worlds", "all",
                "--s5nf", "collapse",
                "--iwb",
            ],
        )

        cheetah_like = arg_parser.parse_args(
            ["--encoding", "cnf", "--diamond-worlds", "fixed", "--s5nf", "flatten", "--no-iwb"]
        )
        self.assertEqual(
            common.solver_config_tag(cheetah_like),
            "cnf-fixed-flatten-noiwb",
        )
        self.assertEqual(
            common.solver_cli_flags(cheetah_like),
            [
                "--encoding", "cnf",
                "--diamond-worlds", "fixed",
                "--s5nf", "flatten",
                "--no-iwb",
            ],
        )

        for enc in ("constraints", "tseitin"):
            parsed = arg_parser.parse_args(["--encoding", enc])
            self.assertEqual(
                common.solver_config_tag(parsed),
                f"{enc}-all-collapse-iwb",
            )
            self.assertEqual(
                common.solver_cli_flags(parsed),
                [
                    "--encoding", enc,
                    "--diamond-worlds", "all",
                    "--s5nf", "collapse",
                    "--iwb",
                ],
            )


if __name__ == "__main__":
    unittest.main()
