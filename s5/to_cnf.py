"""Integer CNF (Plaisted-Greenbaum or Tseitin + structural hashing) S5-to-DIMACS encoder."""

from z3 import is_true

from . import ast
from .normal_form import is_global_var

_TRUE = object()
_FALSE = object()


def _flatten(node, node_type):
    operands = []
    stack = [node]
    while stack:
        curr = stack.pop()
        if isinstance(curr, node_type):
            stack.append(curr.right)
            stack.append(curr.left)
        else:
            operands.append(curr)
    return operands


def _simplify_and(lits):
    seen = set()
    for lit in lits:
        if lit is _FALSE:
            return _FALSE
        if lit is _TRUE:
            continue
        if -lit in seen:
            return _FALSE
        seen.add(lit)
    if not seen:
        return _TRUE
    if len(seen) == 1:
        return next(iter(seen))
    return tuple(sorted(seen))


def _simplify_or(lits):
    seen = set()
    for lit in lits:
        if lit is _TRUE:
            return _TRUE
        if lit is _FALSE:
            continue
        if -lit in seen:
            return _TRUE
        seen.add(lit)
    if not seen:
        return _FALSE
    if len(seen) == 1:
        return next(iter(seen))
    return tuple(sorted(seen))


class ToCNF:
    """Translate an NNF S5 formula directly into integer CNF clauses (DIMACS).

    With ``bidirectional=False`` (default), emits Plaisted-Greenbaum one-way
    definitions (``t -> op``), preserving equisatisfiability for positive-polarity
    NNF formulas while reducing clause count. With ``bidirectional=True``, emits
    full bidirectional Tseitin definitions (``t <-> op``). Identical And/Or/Box/
    Diamond literal sets share a single auxiliary variable via structural hashing.
    """

    def __init__(self, size, diamond_world_map=None, bidirectional=False):
        self.size = size
        self.diamond_world_map = diamond_world_map
        self.bidirectional = bidirectional
        self.next_var = 1
        self.var_ids = {}
        self.clauses = []
        self.unsat = False
        self.node_cache = {}
        self.modal_cache = {}
        self.struct_cache = {}

    def _new_var(self):
        vid = self.next_var
        self.next_var += 1
        return vid

    def _var_id(self, name, world):
        key = (name, None) if is_global_var(name) else (name, world)
        vid = self.var_ids.get(key)
        if vid is None:
            vid = self._new_var()
            self.var_ids[key] = vid
        return vid

    def _mk_and(self, lits):
        simplified = _simplify_and(lits)
        if not isinstance(simplified, tuple):
            return simplified
        key = ("&", simplified)
        t = self.struct_cache.get(key)
        if t is None:
            t = self._new_var()
            self.struct_cache[key] = t
            neg_t = -t
            self.clauses.extend((neg_t, lit) for lit in simplified)
            if self.bidirectional:
                self.clauses.append((t, *(-lit for lit in simplified)))
        return t

    def _mk_or(self, lits):
        simplified = _simplify_or(lits)
        if not isinstance(simplified, tuple):
            return simplified
        key = ("|", simplified)
        t = self.struct_cache.get(key)
        if t is None:
            t = self._new_var()
            self.struct_cache[key] = t
            self.clauses.append((-t, *simplified))
            if self.bidirectional:
                self.clauses.extend((t, -lit) for lit in simplified)
        return t

    def encode(self, node, world):
        if isinstance(node, ast.Var):
            return self._var_id(node.name, world)
        if isinstance(node, ast.Top):
            return _TRUE
        if isinstance(node, ast.Bot):
            return _FALSE
        if isinstance(node, ast.Not):
            operand = node.operand
            if isinstance(operand, ast.Var):
                return -self._var_id(operand.name, world)
            if isinstance(operand, ast.Top):
                return _FALSE
            if isinstance(operand, ast.Bot):
                return _TRUE
            raise ValueError(
                f"ToCNF expects NNF; unexpected Not({type(operand).__name__})"
            )
        if isinstance(node, ast.And):
            ckey = (id(node), world)
            cached = self.node_cache.get(ckey)
            if cached is not None:
                return cached
            lits = [self.encode(child, world) for child in _flatten(node, ast.And)]
            res = self._mk_and(lits)
            self.node_cache[ckey] = res
            return res
        if isinstance(node, ast.Or):
            ckey = (id(node), world)
            cached = self.node_cache.get(ckey)
            if cached is not None:
                return cached
            lits = [self.encode(child, world) for child in _flatten(node, ast.Or)]
            res = self._mk_or(lits)
            self.node_cache[ckey] = res
            return res
        if isinstance(node, ast.Box):
            mkey = id(node)
            cached = self.modal_cache.get(mkey)
            if cached is not None:
                return cached
            lits = [self.encode(node.operand, w) for w in range(1, self.size + 1)]
            res = self._mk_and(lits)
            self.modal_cache[mkey] = res
            return res
        if isinstance(node, ast.Diamond):
            mkey = id(node)
            cached = self.modal_cache.get(mkey)
            if cached is not None:
                return cached
            if self.diamond_world_map is not None:
                witness_world = self.diamond_world_map[str(node.operand)]
                res = self.encode(node.operand, witness_world)
            else:
                lits = [
                    self.encode(node.operand, w) for w in range(1, self.size + 1)
                ]
                res = self._mk_or(lits)
            self.modal_cache[mkey] = res
            return res
        raise TypeError(f"Unsupported AST node in ToCNF: {type(node).__name__}")

    def assert_root(self, node, world=1):
        if self.unsat or isinstance(node, ast.Top):
            return
        if isinstance(node, ast.Bot):
            self.unsat = True
            return
        if isinstance(node, ast.And):
            for child in _flatten(node, ast.And):
                self.assert_root(child, world)
                if self.unsat:
                    return
            return
        if isinstance(node, ast.Box):
            for w in range(1, self.size + 1):
                self.assert_root(node.operand, w)
                if self.unsat:
                    return
            return
        if isinstance(node, ast.Diamond):
            if self.diamond_world_map is not None:
                witness_world = self.diamond_world_map[str(node.operand)]
                self.assert_root(node.operand, witness_world)
                return
            lits = [self.encode(node.operand, w) for w in range(1, self.size + 1)]
            simplified = _simplify_or(lits)
            if simplified is _FALSE:
                self.unsat = True
            elif simplified is _TRUE:
                return
            elif isinstance(simplified, int):
                self.clauses.append((simplified,))
            else:
                self.clauses.append(simplified)
            return
        if isinstance(node, ast.Or):
            lits = [self.encode(child, world) for child in _flatten(node, ast.Or)]
            simplified = _simplify_or(lits)
            if simplified is _FALSE:
                self.unsat = True
            elif simplified is _TRUE:
                return
            elif isinstance(simplified, int):
                self.clauses.append((simplified,))
            else:
                self.clauses.append(simplified)
            return

        lit = self.encode(node, world)
        if lit is _FALSE:
            self.unsat = True
        elif isinstance(lit, int):
            self.clauses.append((lit,))

    def to_dimacs(self):
        if self.unsat:
            return "p cnf 1 2\n1 0\n-1 0\n"
        num_vars = self.next_var - 1
        num_clauses = len(self.clauses)
        lines = [f"p cnf {num_vars} {num_clauses}"]
        lines.extend(" ".join(map(str, clause)) + " 0" for clause in self.clauses)
        return "\n".join(lines) + "\n"

    def extract_valuation(self, model, all_vars, worlds_list):
        valuation = {(name, w): False for w in worlds_list for name in all_vars}
        id_to_atom = {
            vid: key
            for key, vid in self.var_ids.items()
            if key[1] is not None and key[0] in all_vars
        }
        for decl in model.decls():
            dname = decl.name()
            if dname.startswith("k!"):
                vid = int(dname[2:])
                atom = id_to_atom.get(vid)
                if atom is not None:
                    valuation[atom] = is_true(model[decl])
        return valuation
