"""AST classes for S5 formulas."""

from abc import ABC, abstractmethod


class Form(ABC):
    def __eq__(self, other):
        return isinstance(other, Form) and str(self) == str(other)

    def __hash__(self):
        return hash(str(self))

    @abstractmethod
    def __str__(self):
        pass

    @abstractmethod
    def accept(self, visitor, info=None):
        pass


class Var(Form):
    def __init__(self, name):
        self.name = name

    def __str__(self):
        return self.name

    def accept(self, visitor, info=None):
        return visitor.visit_var(self, info)


class Constant(Form):
    def accept(self, visitor, info=None):
        raise NotImplementedError


class Top(Constant):
    def __str__(self):
        return "True"

    def accept(self, visitor, info=None):
        return visitor.visit_true(self, info)


class Bot(Constant):
    def __str__(self):
        return "False"

    def accept(self, visitor, info=None):
        return visitor.visit_false(self, info)


class UnaryOperation(Form):
    def __init__(self, operand):
        self.operand = operand

    def accept(self, visitor, info=None):
        raise NotImplementedError


def _format_form(root):
    if hasattr(root, "_str_cache"):
        return root._str_cache
    stack = [(root, False)]
    while stack:
        node, visited = stack.pop()
        if hasattr(node, "_str_cache"):
            continue
        if isinstance(node, (Not, Box, Diamond)):
            if visited:
                child = getattr(node.operand, "_str_cache", None)
                if child is None:
                    child = str(node.operand)
                if isinstance(node, Not):
                    node._str_cache = f"not {child}"
                elif isinstance(node, Box):
                    node._str_cache = f"A {child}"
                else:
                    node._str_cache = f"E {child}"
            else:
                stack.append((node, True))
                if isinstance(
                    node.operand, (Not, Box, Diamond, And, Or)
                ) and not hasattr(node.operand, "_str_cache"):
                    stack.append((node.operand, False))
        elif isinstance(node, (And, Or)):
            if visited:
                left = getattr(node.left, "_str_cache", None)
                if left is None:
                    left = str(node.left)
                right = getattr(node.right, "_str_cache", None)
                if right is None:
                    right = str(node.right)
                op = "&" if isinstance(node, And) else "|"
                node._str_cache = f"({left} {op} {right})"
            else:
                stack.append((node, True))
                if isinstance(
                    node.right, (Not, Box, Diamond, And, Or)
                ) and not hasattr(node.right, "_str_cache"):
                    stack.append((node.right, False))
                if isinstance(
                    node.left, (Not, Box, Diamond, And, Or)
                ) and not hasattr(node.left, "_str_cache"):
                    stack.append((node.left, False))
    return root._str_cache


class Not(UnaryOperation):
    def __str__(self):
        return _format_form(self)

    def accept(self, visitor, info=None):
        return visitor.visit_not(self, info)


class Box(UnaryOperation):
    def __str__(self):
        return _format_form(self)

    def accept(self, visitor, info=None):
        return visitor.visit_box(self, info)


class Diamond(UnaryOperation):
    def __str__(self):
        return _format_form(self)

    def accept(self, visitor, info=None):
        return visitor.visit_diamond(self, info)


class BinaryOperation(Form):
    def __init__(self, left, right):
        self.left = left
        self.right = right

    def accept(self, visitor, info=None):
        raise NotImplementedError


class And(BinaryOperation):
    def __str__(self):
        return _format_form(self)

    def accept(self, visitor, info=None):
        return visitor.visit_and(self, info)


class Or(BinaryOperation):
    def __str__(self):
        return _format_form(self)

    def accept(self, visitor, info=None):
        return visitor.visit_or(self, info)
