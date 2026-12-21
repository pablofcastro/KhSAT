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
        if not hasattr(self, "_str_cache"):
            self._str_cache = self.name
        return self._str_cache

    def accept(self, visitor, info=None):
        return visitor.visit_var(self, info)


class Constant(Form):
    def __init__(self, value=None):
        self.value = value

    def __str__(self):
        if not hasattr(self, "_str_cache"):
            self._str_cache = self.value
        return self._str_cache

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


class Not(UnaryOperation):
    def __str__(self):
        if not hasattr(self, "_str_cache"):
            self._str_cache = f"not {self.operand}"
        return self._str_cache

    def accept(self, visitor, info=None):
        return visitor.visit_not(self, info)


class Box(UnaryOperation):
    def __str__(self):
        if not hasattr(self, "_str_cache"):
            self._str_cache = f"A {self.operand}"
        return self._str_cache

    def accept(self, visitor, info=None):
        return visitor.visit_box(self, info)


class Diamond(UnaryOperation):
    def __str__(self):
        if not hasattr(self, "_str_cache"):
            self._str_cache = f"E {self.operand}"
        return self._str_cache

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
        if not hasattr(self, "_str_cache"):
            self._str_cache = f"({self.left} & {self.right})"
        return self._str_cache

    def accept(self, visitor, info=None):
        return visitor.visit_and(self, info)


class Or(BinaryOperation):
    def __str__(self):
        if not hasattr(self, "_str_cache"):
            self._str_cache = f"({self.left} | {self.right})"
        return self._str_cache

    def accept(self, visitor, info=None):
        return visitor.visit_or(self, info)
