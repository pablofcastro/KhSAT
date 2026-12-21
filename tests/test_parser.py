import unittest

from khsat.s5 import ast, parser


class ParserTests(unittest.TestCase):
    def test_plain_precedence(self):
        parsed = parser.parse("x | y & z")
        self.assertEqual(str(parsed), "((x | y) & z)")

    def test_plain_modalities_and_constants(self):
        parsed = parser.parse("~A (true | E false)")
        self.assertEqual(
            str(parsed),
            "not A (True | E False)",
        )

    def test_intohylo_implication(self):
        parsed = parser.parse("begin p1 -> <r1> p2 end", intohylo=True)
        self.assertEqual(
            str(parsed),
            "(not p1 | E p2)",
        )

    def test_intohylo_equivalence(self):
        parsed = parser.parse("begin p1 <-> [r2] p2 end", intohylo=True)
        self.assertIsInstance(parsed, ast.And)

    def test_intohylo_precedence_preserved(self):
        parsed = parser.parse("begin p1 | p2 & p3 end", intohylo=True)
        self.assertEqual(str(parsed), "((p1 | p2) & p3)")


if __name__ == "__main__":
    unittest.main()
