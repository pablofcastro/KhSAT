from abc import ABC, abstractmethod


class FormulaVisitor(ABC):
    @abstractmethod
    def visit_true(self, cons, info):
        pass

    @abstractmethod
    def visit_false(self, cons, info):
        pass

    @abstractmethod
    def visit_var(self, var, info):
        pass

    @abstractmethod
    def visit_or(self, or_exp, info):
        pass

    @abstractmethod
    def visit_and(self, and_exp, info):
        pass

    @abstractmethod
    def visit_not(self, not_exp, info):
        pass

    @abstractmethod
    def visit_box(self, box_exp, info):
        pass

    @abstractmethod
    def visit_diamond(self, diamond_exp, info):
        pass
