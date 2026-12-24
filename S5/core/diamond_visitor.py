from . import visitor


class DiamondVisitor(visitor.FormulaVisitor):
    def visit_true(self, cons, info=None):
        return 0

    def visit_false(self, cons, info=None):
        return 0

    def visit_var(self, var, info=None):
        return 0

    def visit_not(self, not_form, info=None):
        return not_form.operand.accept(self)

    def visit_or(self, or_exp, info=None):
        return max(or_exp.left.accept(self), or_exp.right.accept(self))

    def visit_and(self, and_exp, info=None):
        return and_exp.left.accept(self) + and_exp.right.accept(self)

    def visit_diamond(self, diamond, info=None):
        return diamond.operand.accept(self) + 1

    def visit_box(self, box, info=None):
        return box.operand.accept(self)
