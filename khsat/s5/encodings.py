"""S5 to propositional encodings over an explicit world bound."""

from z3 import Bool, BoolRef, BoolVal, FreshBool, main_ctx, z3core

from . import ast, visitor


def _ctx(ctx):
    return main_ctx() if ctx is None else ctx


def fast_and(args, ctx=None):
    if not args:
        return BoolVal(True, ctx=_ctx(ctx))
    if len(args) == 1:
        return args[0]
    ctx = _ctx(ctx)
    native_args = (z3core.Ast * len(args))()
    for i, arg in enumerate(args):
        native_args[i] = arg.as_ast()
    return BoolRef(z3core.Z3_mk_and(ctx.ref(), len(args), native_args), ctx)


def fast_or(args, ctx=None):
    if not args:
        return BoolVal(False, ctx=_ctx(ctx))
    if len(args) == 1:
        return args[0]
    ctx = _ctx(ctx)
    native_args = (z3core.Ast * len(args))()
    for i, arg in enumerate(args):
        native_args[i] = arg.as_ast()
    return BoolRef(z3core.Z3_mk_or(ctx.ref(), len(args), native_args), ctx)


def fast_not(arg, ctx=None):
    ctx = _ctx(ctx)
    return BoolRef(z3core.Z3_mk_not(ctx.ref(), arg.as_ast()), ctx)


class ToSAT(visitor.FormulaVisitor):
    def __init__(self, size, ctx=None):
        self.size = size
        self.var_cache = {}
        self.modal_cache = {}
        self.ctx = _ctx(ctx)

    def visit_var(self, var_exp, info=None):
        key = (var_exp.name, info)
        if key not in self.var_cache:
            name = f"{var_exp.name}@{info}" if info is not None else var_exp.name
            self.var_cache[key] = Bool(name, self.ctx)
        return self.var_cache[key]

    def visit_true(self, cons, info=None):
        return BoolVal(True, ctx=self.ctx)

    def visit_false(self, cons, info=None):
        return BoolVal(False, ctx=self.ctx)

    def visit_not(self, not_exp, info=None):
        return fast_not(not_exp.operand.accept(self, info), self.ctx)

    def visit_and(self, and_exp, info=None):
        return fast_and(self._binary_operands(and_exp, ast.And, info), self.ctx)

    def visit_or(self, or_exp, info=None):
        return fast_or(self._binary_operands(or_exp, ast.Or, info), self.ctx)

    def _binary_operands(self, node, node_type, info):
        operands = []
        current = node
        while isinstance(current, node_type):
            operands.append(current.right.accept(self, info))
            current = current.left
        operands.append(current.accept(self, info))
        operands.reverse()
        return operands

    def visit_box(self, box_exp, info=None):
        key = id(box_exp)
        if key not in self.modal_cache:
            subforms = [
                box_exp.operand.accept(self, world)
                for world in range(1, self.size + 1)
            ]
            self.modal_cache[key] = fast_and(subforms, self.ctx)
        return self.modal_cache[key]

    def visit_diamond(self, diamond_exp, info=None):
        key = id(diamond_exp)
        if key not in self.modal_cache:
            subforms = [
                diamond_exp.operand.accept(self, world)
                for world in range(1, self.size + 1)
            ]
            self.modal_cache[key] = fast_or(subforms, self.ctx)
        return self.modal_cache[key]


class ToSATConstraint(ToSAT):
    def __init__(self, size, ctx=None):
        super().__init__(size, ctx=ctx)
        self.modal_aux_vars = {}
        self.aux_constraints = []

    def _introduce_aux(self, node, constructor):
        key = id(node)
        if key not in self.modal_aux_vars:
            aux = FreshBool(f"khsat_{constructor.__name__.lower()}", ctx=self.ctx)
            self.modal_aux_vars[key] = aux
            subforms = [
                node.operand.accept(self, world)
                for world in range(1, self.size + 1)
            ]
            self.aux_constraints.append(aux == constructor(subforms, self.ctx))
        return self.modal_aux_vars[key]

    def visit_box(self, box_exp, info=None):
        return self._introduce_aux(box_exp, fast_and)

    def visit_diamond(self, diamond_exp, info=None):
        return self._introduce_aux(diamond_exp, fast_or)
