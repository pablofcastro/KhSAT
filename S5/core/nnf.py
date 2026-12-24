from . import ast, visitor


class ToNNF(visitor.FormulaVisitor):
    def __init__(self):
        self.cache = {}

    def visit_var(self, var, info=None):
        return var

    def visit_true(self, cons, info=None):
        return cons

    def visit_false(self, cons, info=None):
        return cons

    def visit_not(self, not_exp, info=None):
        key = str(not_exp)
        if key in self.cache:
            return self.cache[key]

        subform = not_exp.operand
        if isinstance(subform, ast.Var):
            result = not_exp
        elif isinstance(subform, ast.Top):
            result = ast.Bot()
        elif isinstance(subform, ast.Bot):
            result = ast.Top()
        elif isinstance(subform, ast.Not):
            result = subform.operand.accept(self)
        elif isinstance(subform, ast.And):
            result = ast.Or(
                ast.Not(subform.left).accept(self),
                ast.Not(subform.right).accept(self),
            )
        elif isinstance(subform, ast.Or):
            result = ast.And(
                ast.Not(subform.left).accept(self),
                ast.Not(subform.right).accept(self),
            )
        elif isinstance(subform, ast.Box):
            result = ast.Diamond(ast.Not(subform.operand).accept(self))
        elif isinstance(subform, ast.Diamond):
            result = ast.Box(ast.Not(subform.operand).accept(self))
        else:
            raise TypeError(f"Unsupported node in NNF: {type(subform).__name__}")

        self.cache[key] = result
        return result

    def visit_and(self, and_exp, info=None):
        key = str(and_exp)
        if key not in self.cache:
            self.cache[key] = ast.And(
                and_exp.left.accept(self), and_exp.right.accept(self)
            )
        return self.cache[key]

    def visit_or(self, or_exp, info=None):
        key = str(or_exp)
        if key not in self.cache:
            self.cache[key] = ast.Or(
                or_exp.left.accept(self), or_exp.right.accept(self)
            )
        return self.cache[key]

    def visit_box(self, box_exp, info=None):
        key = str(box_exp)
        if key not in self.cache:
            self.cache[key] = ast.Box(box_exp.operand.accept(self))
        return self.cache[key]

    def visit_diamond(self, diamond_exp, info=None):
        key = str(diamond_exp)
        if key not in self.cache:
            self.cache[key] = ast.Diamond(diamond_exp.operand.accept(self))
        return self.cache[key]
