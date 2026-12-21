import unittest

from z3 import sat

import s5_solver
from khsat.s5 import parser


class LegacyApiTests(unittest.TestCase):
    def test_get_model_accepts_s5_ast(self):
        solver = s5_solver.get_model(parser.parse("E p"))
        self.assertEqual(solver.check(), sat)

    def test_kh_ast_import_still_works(self):
        import Kh.AST_kh as kh_ast

        self.assertTrue(hasattr(kh_ast, "Kh"))


if __name__ == "__main__":
    unittest.main()
