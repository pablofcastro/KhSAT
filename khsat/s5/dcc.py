"""Diamond Conflict Coloring (DCC) world bounds."""

from . import ast


def has_nested_modalities(node, inside_modal=False):
    if node is None:
        return False
    if isinstance(node, (ast.Box, ast.Diamond)):
        if inside_modal:
            return True
        return has_nested_modalities(node.operand, inside_modal=True)
    if isinstance(node, ast.Not):
        return has_nested_modalities(node.operand, inside_modal)
    if isinstance(node, (ast.And, ast.Or)):
        return has_nested_modalities(node.left, inside_modal) or has_nested_modalities(
            node.right, inside_modal
        )
    return False


def count_effective_diamonds(node):
    seen = set()

    def traverse(curr):
        if curr is None:
            return
        if isinstance(curr, ast.Diamond):
            seen.add(str(curr.operand))
            traverse(curr.operand)
        elif isinstance(curr, ast.Box):
            traverse(curr.operand)
        elif isinstance(curr, ast.Not):
            traverse(curr.operand)
        elif isinstance(curr, (ast.And, ast.Or)):
            traverse(curr.left)
            traverse(curr.right)

    traverse(node)
    return len(seen)


def extract_modals(node):
    diamonds = []
    top_level_boxes = []

    def traverse_diamonds(curr):
        if curr is None:
            return
        if isinstance(curr, ast.Diamond):
            diamonds.append(curr)
        elif isinstance(curr, ast.Box):
            traverse_diamonds(curr.operand)
        elif isinstance(curr, ast.Not):
            traverse_diamonds(curr.operand)
        elif isinstance(curr, (ast.And, ast.Or)):
            traverse_diamonds(curr.left)
            traverse_diamonds(curr.right)

    traverse_diamonds(node)

    def traverse_top_boxes(curr):
        if curr is None:
            return
        if isinstance(curr, ast.Box):
            top_level_boxes.append(curr)
        elif isinstance(curr, ast.And):
            traverse_top_boxes(curr.left)
            traverse_top_boxes(curr.right)

    traverse_top_boxes(node)
    return diamonds, top_level_boxes


def get_literals(node):
    if isinstance(node, ast.Var):
        return {node.name: True}
    if isinstance(node, ast.Not) and isinstance(node.operand, ast.Var):
        return {node.operand.name: False}
    if isinstance(node, ast.And):
        result = dict(get_literals(node.left))
        result.update(get_literals(node.right))
        return result
    return {}


def dsatur_coloring(nodes, edges):
    if not nodes:
        return 0

    colors = {}
    degree = {v: len(edges[v]) for v in nodes}
    saturation = {v: set() for v in nodes}
    uncolored = set(nodes)

    while uncolored:
        best_node = max(
            uncolored,
            key=lambda v: (len(saturation[v]), degree[v], -v),
        )
        color = 1
        while color in saturation[best_node]:
            color += 1

        colors[best_node] = color
        uncolored.remove(best_node)

        for neighbor in edges[best_node]:
            if neighbor in uncolored:
                saturation[neighbor].add(color)
                degree[neighbor] -= 1

    return max(colors.values()) if colors else 0


def compute_dcc_worlds(nnf_root):
    if has_nested_modalities(nnf_root):
        return count_effective_diamonds(nnf_root) + 1

    diamonds, top_boxes = extract_modals(nnf_root)
    if not diamonds:
        return 1

    box_constraints = {}
    for box in top_boxes:
        box_constraints.update(get_literals(box.operand))

    diamond_literals = [get_literals(d.operand) for d in diamonds]
    nodes = list(range(len(diamonds)))
    edges = {i: set() for i in nodes}

    box_conflicts = [
        any(
            var in literals and literals[var] != sign
            for var, sign in box_constraints.items()
        )
        for literals in diamond_literals
    ]

    for i in range(len(diamonds)):
        for j in range(i + 1, len(diamonds)):
            lit_i = diamond_literals[i]
            lit_j = diamond_literals[j]
            literals_conflict = any(
                var in lit_i and var in lit_j and lit_i[var] != lit_j[var]
                for var in lit_i
            )
            if box_conflicts[i] or box_conflicts[j] or literals_conflict:
                edges[i].add(j)
                edges[j].add(i)

    chromatic_number = dsatur_coloring(nodes, edges)
    return chromatic_number + 1
