import unittest

from khsat.s5 import ast
from khsat.s5.model_checker import S5ModelChecker


class ModelCheckerTests(unittest.TestCase):
    def setUp(self):
        self.p = ast.Var("p")

    def test_rejects_missing_root_world(self):
        with self.assertRaises(ValueError):
            S5ModelChecker(worlds=[1, 2], valuation={("p", 1): True}, root_world=99)

    def test_rejects_orphan_valuation_world(self):
        with self.assertRaises(ValueError):
            S5ModelChecker(worlds=[1, 2], valuation={("p", 5): True}, root_world=1)

    def test_detects_corrupted_box_model(self):
        checker = S5ModelChecker(
            worlds=[1, 2],
            valuation={("p", 1): True, ("p", 2): False},
            root_world=1,
        )
        self.assertFalse(checker.verify(ast.Box(self.p)))

    def test_box_and_diamond_semantics(self):
        valuation = {("p", 1): True, ("p", 2): False}
        checker = S5ModelChecker(worlds=[1, 2], valuation=valuation, root_world=1)
        self.assertTrue(checker.verify(ast.Diamond(self.p)))
        self.assertFalse(checker.verify(ast.Box(self.p)))


if __name__ == "__main__":
    unittest.main()
