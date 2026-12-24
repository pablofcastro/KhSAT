import itertools
import unittest

from core import ast, dcc, parser, solver


def solve(node):
    return solver.solve_ast(node, emit=lambda _: None)


def brute_force_satisfiable(node, variable_names):
    """Semantic S5 oracle for small formulas over at most two variables."""
    valuations = [
        dict(zip(variable_names, values))
        for values in itertools.product((False, True), repeat=len(variable_names))
    ]
    worlds = range(len(valuations))
    all_worlds = set(worlds)

    def evaluate(subformula, world, accessible):
        if isinstance(subformula, ast.Var):
            return valuations[world][subformula.name]
        if isinstance(subformula, ast.Top):
            return True
        if isinstance(subformula, ast.Bot):
            return False
        if isinstance(subformula, ast.Not):
            return not evaluate(subformula.operand, world, accessible)
        if isinstance(subformula, ast.And):
            return evaluate(subformula.left, world, accessible) and evaluate(
                subformula.right, world, accessible
            )
        if isinstance(subformula, ast.Or):
            return evaluate(subformula.left, world, accessible) or evaluate(
                subformula.right, world, accessible
            )
        if isinstance(subformula, ast.Box):
            return all(
                evaluate(subformula.operand, candidate, accessible)
                for candidate in accessible
            )
        if isinstance(subformula, ast.Diamond):
            return any(
                evaluate(subformula.operand, candidate, accessible)
                for candidate in accessible
            )
        raise TypeError(type(subformula).__name__)

    # The set of worlds may be any non-empty subset; all worlds are accessible.
    for root in worlds:
        for size in range(1, len(valuations) + 1):
            for world_subset in itertools.combinations(worlds, size):
                if root not in world_subset:
                    continue
                if evaluate(node, root, set(world_subset)):
                    return True
    return False


p, q, r = ast.Var("p"), ast.Var("q"), ast.Var("r")

TEST_CASES = [
    ("propositional variable", p, "SAT"),
    ("propositional contradiction", ast.And(p, ast.Not(p)), "UNSAT"),
    ("propositional tautology", ast.Or(p, ast.Not(p)), "SAT"),
    ("top", ast.Top(), "SAT"),
    ("bottom", ast.Bot(), "UNSAT"),
    ("top simplification", ast.And(p, ast.Top()), "SAT"),
    ("bottom simplification", ast.And(p, ast.Bot()), "UNSAT"),
    (
        "axiom K violation",
        ast.And(
            ast.Box(ast.Or(ast.Not(p), q)),
            ast.And(ast.Box(p), ast.Diamond(ast.Not(q))),
        ),
        "UNSAT",
    ),
    ("axiom T violation", ast.And(ast.Box(p), ast.Not(p)), "UNSAT"),
    ("axiom 4 violation", ast.And(ast.Box(p), ast.Diamond(ast.Not(p))), "UNSAT"),
    (
        "axiom 5 violation",
        ast.And(ast.Diamond(p), ast.Diamond(ast.Box(ast.Not(p)))),
        "UNSAT",
    ),
    ("modal duality box", ast.And(ast.Not(ast.Box(p)), ast.Box(p)), "UNSAT"),
    (
        "modal duality diamond",
        ast.And(ast.Not(ast.Diamond(p)), ast.Diamond(p)),
        "UNSAT",
    ),
    ("box diamond conflict", ast.And(ast.Box(p), ast.Diamond(ast.Not(p))), "UNSAT"),
    (
        "independent diamonds",
        ast.And(ast.Diamond(p), ast.Diamond(ast.Not(p))),
        "SAT",
    ),
    (
        "compatible shared diamonds",
        ast.And(
            ast.Diamond(ast.And(p, q)),
            ast.Diamond(ast.And(p, r)),
        ),
        "SAT",
    ),
    ("diamond internal contradiction", ast.Diamond(ast.And(p, ast.Not(p))), "UNSAT"),
    ("contradictory boxes", ast.And(ast.Box(p), ast.Box(ast.Not(p))), "UNSAT"),
    (
        "nested positive collapse",
        ast.And(
            ast.Box(ast.Diamond(ast.Box(p))),
            ast.Diamond(ast.Not(p)),
        ),
        "UNSAT",
    ),
    (
        "nested satisfiable collapse",
        ast.And(ast.Box(ast.Diamond(p)), ast.Diamond(ast.Not(p))),
        "SAT",
    ),
    (
        "critical cross interaction",
        ast.And(
            ast.Diamond(ast.And(p, ast.Box(q))),
            ast.Diamond(ast.And(p, ast.Diamond(ast.Not(q)))),
        ),
        "UNSAT",
    ),
    (
        "complex nesting satisfiable",
        ast.And(
            ast.Diamond(ast.And(p, ast.Box(ast.Or(q, ast.Diamond(r))))),
            ast.Diamond(ast.Not(q)),
        ),
        "SAT",
    ),
]


class SolverTests(unittest.TestCase):
    def test_formula_cases(self):
        for name, formula, expected in TEST_CASES:
            with self.subTest(case=name):
                result = solve(formula)
                self.assertEqual(result.status, expected)
                if expected == "SAT":
                    self.assertTrue(result.model_verified)

    def test_parser_roundtrip_in_both_syntaxes(self):
        plain = solver.solve_formula("A (x | ~y)", emit=lambda _: None)
        intohylo = solver.solve_formula(
            "begin [r1] p1 | ~p2 end",
            intohylo=True,
            emit=lambda _: None,
        )
        self.assertEqual(plain.status, "SAT")
        self.assertEqual(intohylo.status, "SAT")
        self.assertTrue(plain.model_verified)
        self.assertTrue(intohylo.model_verified)

    def test_small_formulas_against_semantic_oracle(self):
        formula = ast.Or(
            ast.Diamond(ast.And(p, q)),
            ast.Box(ast.Not(q)),
        )
        expected = "SAT" if brute_force_satisfiable(formula, ["p", "q"]) else "UNSAT"
        self.assertEqual(solve(formula).status, expected)

    def test_dcc_incompatible_cliques(self):
        k3 = ast.And(
            ast.Diamond(ast.And(p, q)),
            ast.And(
                ast.Diamond(ast.And(ast.Not(p), q)),
                ast.Diamond(ast.Not(q)),
            ),
        )
        k4 = ast.And(
            ast.And(ast.Diamond(ast.And(p, q)), ast.Diamond(ast.And(ast.Not(p), q))),
            ast.And(
                ast.Diamond(ast.And(p, ast.Not(q))),
                ast.Diamond(ast.And(ast.Not(p), ast.Not(q))),
            ),
        )
        result_k3 = solve(k3)
        result_k4 = solve(k4)
        self.assertEqual(result_k3.status, "SAT")
        self.assertEqual(result_k4.status, "SAT")
        self.assertGreaterEqual(result_k3.max_worlds, 3)
        self.assertGreaterEqual(result_k4.max_worlds, 4)
        self.assertTrue(result_k3.model_verified)
        self.assertTrue(result_k4.model_verified)

    def test_dcc_basic_bounds(self):
        self.assertEqual(dcc.compute_dcc_worlds(parser.parse("p & ~q")), 1)
        self.assertEqual(
            dcc.compute_dcc_worlds(parser.parse("E p & E ~p")),
            3,
        )

    def test_dcc_safe_bound_retry_on_disjunctive_box_conflict(self):
        formula = (
            "E a & E b & E c & "
            "A (~a | ~b | x) & A (~a | ~b | ~x) & "
            "A (~a | ~c | y) & A (~a | ~c | ~y) & "
            "A (~b | ~c | z) & A (~b | ~c | ~z)"
        )
        lines = []
        result = solver.solve_formula(formula, emit=lines.append)
        self.assertEqual(result.status, "SAT")
        self.assertTrue(result.model_verified)
        self.assertEqual(result.max_worlds, 2)
        self.assertEqual(result.worlds_used, 4)
        self.assertTrue(any("retrying with safe bound W=4" in line for line in lines))

    def test_verbose_and_parse_time(self):
        lines = []
        result = solver.solve_formula(
            "E x & A (x | ~y)",
            verbose=True,
            emit=lines.append,
        )
        self.assertEqual(result.status, "SAT")
        self.assertTrue(result.model_verified)
        self.assertGreater(result.times.parse, 0.0)
        self.assertGreater(result.times.total, 0.0)
        self.assertTrue(any("Model Checker: VERIFIED" in line for line in lines))


if __name__ == "__main__":
    unittest.main()
