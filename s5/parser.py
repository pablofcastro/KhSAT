import logging

from lark import Lark, Transformer, v_args

from . import ast

logging.getLogger("lark").setLevel(logging.WARNING)

PLAIN_GRAMMAR = """
    ?start: form
    ?form: conj
    ?conj: disj
         | disj ("&" disj)+ -> boolean_and

    ?disj: elem
         | elem ("|" elem)+ -> boolean_or

    ?elem: "~" elem -> boolean_not
         | "E" elem -> diamond
         | "A" elem -> box
         | var
         | "true" -> true
         | "false" -> false
         | "(" form ")"

    var: /[a-z_][a-z0-9_]*/
    %import common.WS
    %ignore WS
"""

INTOHYLO_GRAMMAR = """
    ?start: "begin" form "end"

    ?form: implication

    ?implication: conjunction
                | conjunction "->" implication -> implication
                | conjunction "<->" implication -> dimplication

    // Preserve the original precedence: | binds tighter than &.
    ?conjunction: disjunction
                | disjunction ("&" disjunction)+ -> intohylo_conjunction

    ?disjunction: unary
                | unary ("|" unary)+ -> intohylo_disjunction

    ?unary: "~" unary -> boolean_not
          | "<" RELATION ">" unary -> intohylo_diamond
          | "[" RELATION "]" unary -> intohylo_box
          | var
          | "true" -> true
          | "false" -> false
          | "(" form ")"

    var: /p\\d+/
    RELATION: /r\\d+/

    %import common.WS
    %ignore WS
"""


def _balanced_tree(operands, constructor):
    if len(operands) == 1:
        return operands[0]
    middle = len(operands) // 2
    return constructor(
        _balanced_tree(operands[:middle], constructor),
        _balanced_tree(operands[middle:], constructor),
    )


@v_args(inline=True)
class ASTTransformer(Transformer):
    boolean_not = ast.Not
    box = ast.Box
    diamond = ast.Diamond
    var = ast.Var
    true = ast.Top
    false = ast.Bot

    def boolean_and(self, first, *rest):
        return _balanced_tree([first, *rest], ast.And)

    def boolean_or(self, first, *rest):
        return _balanced_tree([first, *rest], ast.Or)


@v_args(inline=True)
class IntoHyloASTTransformer(Transformer):
    boolean_not = ast.Not
    var = ast.Var
    true = ast.Top
    false = ast.Bot

    def intohylo_conjunction(self, first, *rest):
        return _balanced_tree([first, *rest], ast.And)

    def intohylo_disjunction(self, first, *rest):
        return _balanced_tree([first, *rest], ast.Or)

    def intohylo_diamond(self, _relation, formula):
        return ast.Diamond(formula)

    def intohylo_box(self, _relation, formula):
        return ast.Box(formula)

    def implication(self, left, right):
        return ast.Or(ast.Not(left), right)

    def dimplication(self, left, right):
        left_to_right = ast.Or(ast.Not(left), right)
        right_to_left = ast.Or(ast.Not(right), left)
        return ast.And(left_to_right, right_to_left)


PLAIN_PARSER = Lark(PLAIN_GRAMMAR, start="start", parser="lalr")
INTOHYLO_PARSER = Lark(INTOHYLO_GRAMMAR, start="start", parser="lalr")


def parse(formula, intohylo=False):
    if intohylo:
        tree = INTOHYLO_PARSER.parse(formula)
        return IntoHyloASTTransformer().transform(tree)
    tree = PLAIN_PARSER.parse(formula)
    return ASTTransformer().transform(tree)
