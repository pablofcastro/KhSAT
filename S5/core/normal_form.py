"""
S5 Normal Form (S5-NF) transformations.

- ModalCollapse: 1-pass visitor collapsing adjacent nested modalities in S5:
  Box(Box(p)) -> Box(p), Diamond(Diamond(p)) -> Diamond(p),
  Box(Diamond(p)) -> Diamond(p), Diamond(Box(p)) -> Box(p).
- ModalFlatten: reduces any NNF formula to modal depth <= 1 by replacing
  modal subformulas nested inside another modality with fresh global atoms
  (prefix ``s5_g!``) and adding one-way root definitions ``~g | M psi'``.
"""

from . import ast, visitor

GLOBAL_VAR_PREFIX = "s5_g!"


def is_global_var(name):
    return name.startswith(GLOBAL_VAR_PREFIX)


class ModalCollapse(visitor.FormulaVisitor):

    def visit_var(self, varexp, info=None):
        return varexp

    def visit_true(self, cons, info=None):
        return cons

    def visit_false(self, cons, info=None):
        return cons

    def visit_not(self, notexp, info=None):
        return ast.Not(notexp.operand.accept(self, info))

    def visit_and(self, andexp, info=None):
        operands = []
        curr = andexp
        while isinstance(curr, ast.And):
            operands.append(curr.right.accept(self, info))
            curr = curr.left
        operands.append(curr.accept(self, info))
        operands.reverse()

        res = operands[0]
        for op in operands[1:]:
            res = ast.And(res, op)
        return res

    def visit_or(self, orexp, info=None):
        operands = []
        curr = orexp
        while isinstance(curr, ast.Or):
            operands.append(curr.right.accept(self, info))
            curr = curr.left
        operands.append(curr.accept(self, info))
        operands.reverse()

        res = operands[0]
        for op in operands[1:]:
            res = ast.Or(res, op)
        return res

    def visit_box(self, boxexp, info=None):
        inner = boxexp.operand.accept(self, info)
        if isinstance(inner, (ast.Box, ast.Diamond)):
            return inner
        return ast.Box(inner)

    def visit_diamond(self, diamondexp, info=None):
        inner = diamondexp.operand.accept(self, info)
        if isinstance(inner, (ast.Box, ast.Diamond)):
            return inner
        return ast.Diamond(inner)


class ModalFlatten(visitor.FormulaVisitor):
    """Flatten an NNF formula to modal depth <= 1 using global Tseitin atoms."""

    def __init__(self):
        self.global_vars = {}
        self.definitions = []
        self.memo = {}

    def flatten(self, nnf_node):
        root = nnf_node.accept(self, False)
        if not self.definitions:
            return root
        result = root
        for definition in self.definitions:
            result = ast.And(result, definition)
        return result

    def visit_var(self, varexp, info=False):
        return varexp

    def visit_true(self, cons, info=False):
        return cons

    def visit_false(self, cons, info=False):
        return cons

    def visit_not(self, notexp, info=False):
        key = (id(notexp), bool(info))
        if key not in self.memo:
            self.memo[key] = ast.Not(notexp.operand.accept(self, bool(info)))
        return self.memo[key]

    def _visit_binary(self, node, node_type, inside_modal):
        key = (id(node), inside_modal)
        if key in self.memo:
            return self.memo[key]

        operands = []
        curr = node
        while isinstance(curr, node_type):
            operands.append(curr.right.accept(self, inside_modal))
            curr = curr.left
        operands.append(curr.accept(self, inside_modal))
        operands.reverse()

        res = operands[0]
        for op in operands[1:]:
            res = node_type(res, op)
        self.memo[key] = res
        return res

    def visit_and(self, andexp, info=False):
        return self._visit_binary(andexp, ast.And, bool(info))

    def visit_or(self, orexp, info=False):
        return self._visit_binary(orexp, ast.Or, bool(info))

    def _visit_modal(self, node, node_type, inside_modal):
        key = (id(node), inside_modal)
        if key in self.memo:
            return self.memo[key]

        inner = node.operand.accept(self, True)
        if isinstance(inner, (ast.Box, ast.Diamond)):
            modal_node = inner
        else:
            modal_node = node_type(inner)

        if not inside_modal:
            self.memo[key] = modal_node
            return modal_node

        modal_key = str(modal_node)
        if modal_key not in self.global_vars:
            global_atom = ast.Var(f"{GLOBAL_VAR_PREFIX}{len(self.global_vars)}")
            self.global_vars[modal_key] = global_atom
            self.definitions.append(ast.Or(ast.Not(global_atom), modal_node))
        res = self.global_vars[modal_key]
        self.memo[key] = res
        return res

    def visit_box(self, boxexp, info=False):
        return self._visit_modal(boxexp, ast.Box, bool(info))

    def visit_diamond(self, diamondexp, info=False):
        return self._visit_modal(diamondexp, ast.Diamond, bool(info))
