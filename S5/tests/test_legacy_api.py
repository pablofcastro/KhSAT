import io
import unittest
from contextlib import redirect_stdout

from z3 import sat

import s5_solver
from core import parser


class LegacyApiTests(unittest.TestCase):
    def test_get_model_accepts_s5_ast(self):
        solver = s5_solver.get_model(parser.parse("E p"))
        self.assertEqual(solver.check(), sat)

    def test_cli_legacy_flag_runs_legacy_solver(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = s5_solver.main(["--legacy", "-i", "E p"])
        self.assertEqual(rc, 0)
        self.assertIn("The formula is SAT.", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
