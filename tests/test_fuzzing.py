import random
import unittest

from khsat.s5 import ast, solver

VARIABLES = ["p", "q", "r", "s"]
ENCODINGS = ("direct", "constraints")


def random_formula(rng, depth=0, max_depth=3):
    if depth >= max_depth or (depth > 0 and rng.random() < 0.35):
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


class FuzzingTests(unittest.TestCase):
    def test_deterministic_random_formulas(self):
        for seed in range(50):
            rng = random.Random(seed)
            formula = random_formula(rng, max_depth=rng.randint(2, 3))
            for encoding in ENCODINGS:
                with self.subTest(seed=seed, encoding=encoding):
                    result = solver.solve_ast(formula, encoding=encoding, emit=lambda _: None)
                    self.assertIn(result.status, ("SAT", "UNSAT"))
                    if result.status == "SAT":
                        self.assertTrue(result.model_verified)


if __name__ == "__main__":
    unittest.main()
