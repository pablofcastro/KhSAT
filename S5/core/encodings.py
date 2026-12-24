"""S5 to Z3 direct propositional encoding over an explicit world bound."""

from z3 import Bool, BoolRef, BoolVal, FreshBool, main_ctx, z3core

from . import ast, visitor
from .normal_form import is_global_var


def fast_and(args):
    ctx = main_ctx()
    if not args:
        return BoolVal(True, ctx=ctx)
    if len(args) == 1:
        return args[0]
    native_args = (z3core.Ast * len(args))()
    for i, arg in enumerate(args):
        native_args[i] = arg.as_ast()
    return BoolRef(z3core.Z3_mk_and(ctx.ref(), len(args), native_args), ctx)


def fast_or(args):
    ctx = main_ctx()
    if not args:
        return BoolVal(False, ctx=ctx)
    if len(args) == 1:
        return args[0]
    native_args = (z3core.Ast * len(args))()
    for i, arg in enumerate(args):
        native_args[i] = arg.as_ast()
    return BoolRef(z3core.Z3_mk_or(ctx.ref(), len(args), native_args), ctx)


def fast_not(arg):
    ctx = main_ctx()
    return BoolRef(z3core.Z3_mk_not(ctx.ref(), arg.as_ast()), ctx)


class ToSAT(visitor.FormulaVisitor):
    def __init__(self, size, diamond_world_map=None):
        self.size = size
        self.diamond_world_map = diamond_world_map
        self.var_cache = {}
        self.modal_cache = {}
        self.ctx = main_ctx()

    def visit_var(self, var_exp, info=None):
        if is_global_var(var_exp.name):
            key = (var_exp.name, None)
            if key not in self.var_cache:
                self.var_cache[key] = Bool(var_exp.name, self.ctx)
            return self.var_cache[key]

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
        return fast_not(not_exp.operand.accept(self, info))

    def visit_and(self, and_exp, info=None):
        return fast_and(self._binary_operands(and_exp, ast.And, info))

    def visit_or(self, or_exp, info=None):
        return fast_or(self._binary_operands(or_exp, ast.Or, info))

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
            self.modal_cache[key] = fast_and(subforms)
        return self.modal_cache[key]

    def visit_diamond(self, diamond_exp, info=None):
        key = id(diamond_exp)
        if key not in self.modal_cache:
            if self.diamond_world_map is not None:
                witness_world = self.diamond_world_map[str(diamond_exp.operand)]
                self.modal_cache[key] = diamond_exp.operand.accept(self, witness_world)
            else:
                subforms = [
                    diamond_exp.operand.accept(self, world)
                    for world in range(1, self.size + 1)
                ]
                self.modal_cache[key] = fast_or(subforms)
        return self.modal_cache[key]


class ToSATConstraint(ToSAT):
    """Z3 AST encoder adding bidirectional auxiliary variables for modal nodes."""

    def __init__(self, size, diamond_world_map=None):
        super().__init__(size=size, diamond_world_map=diamond_world_map)
        self.modal_aux_vars = {}
        self.aux_constraints = []

    def visit_box(self, box_exp, info=None):
        key = id(box_exp)
        if key not in self.modal_aux_vars:
            aux_var = FreshBool("s5_box", ctx=self.ctx)
            self.modal_aux_vars[key] = aux_var
            subforms = [
                box_exp.operand.accept(self, world)
                for world in range(1, self.size + 1)
            ]
            self.aux_constraints.append(aux_var == fast_and(subforms))
        return self.modal_aux_vars[key]

    def visit_diamond(self, diamond_exp, info=None):
        key = id(diamond_exp)
        if key not in self.modal_aux_vars:
            aux_var = FreshBool("s5_diamond", ctx=self.ctx)
            self.modal_aux_vars[key] = aux_var
            if self.diamond_world_map is not None:
                witness_world = self.diamond_world_map[str(diamond_exp.operand)]
                body = diamond_exp.operand.accept(self, witness_world)
            else:
                subforms = [
                    diamond_exp.operand.accept(self, world)
                    for world in range(1, self.size + 1)
                ]
                body = fast_or(subforms)
            self.aux_constraints.append(aux_var == body)
        return self.modal_aux_vars[key]
