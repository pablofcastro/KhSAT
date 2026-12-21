"""Explicit Kripke model checker for S5 formulas."""

from . import ast


class S5ModelChecker:
    def __init__(self, worlds, valuation, root_world=None):
        if not worlds:
            raise ValueError("The world set W cannot be empty.")

        self.worlds = sorted(set(worlds))
        self.root_world = self.worlds[0] if root_world is None else root_world
        if self.root_world not in self.worlds:
            raise ValueError(
                f"Root world {self.root_world} is not in W={self.worlds}."
            )

        invalid_worlds = {w for (_, w) in valuation if w not in self.worlds}
        if invalid_worlds:
            raise ValueError(
                f"Valuation contains worlds outside W: {invalid_worlds}."
            )

        self.valuation = valuation
        self.eval_cache = {}

    def evaluate(self, node, world):
        if world not in self.worlds:
            raise ValueError(f"Cannot evaluate at missing world: {world}")

        key = (id(node), world)
        if key in self.eval_cache:
            return self.eval_cache[key]

        if isinstance(node, ast.Var):
            result = self.valuation.get((node.name, world), False)
        elif isinstance(node, ast.Not):
            result = not self.evaluate(node.operand, world)
        elif isinstance(node, ast.And):
            result = self.evaluate(node.left, world) and self.evaluate(
                node.right, world
            )
        elif isinstance(node, ast.Or):
            result = self.evaluate(node.left, world) or self.evaluate(
                node.right, world
            )
        elif isinstance(node, ast.Box):
            result = all(self.evaluate(node.operand, w) for w in self.worlds)
        elif isinstance(node, ast.Diamond):
            result = any(self.evaluate(node.operand, w) for w in self.worlds)
        elif isinstance(node, ast.Top):
            result = True
        elif isinstance(node, ast.Bot):
            result = False
        else:
            raise TypeError(f"Unsupported AST node: {type(node).__name__}")

        self.eval_cache[key] = result
        return result

    def verify(self, formula_ast):
        self.eval_cache.clear()
        return self.evaluate(formula_ast, self.root_world)
