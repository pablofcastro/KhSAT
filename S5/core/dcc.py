"""Diamond Conflict Coloring (DCC) world bounds and witness world assignment."""

import heapq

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


def collect_unique_diamonds(node):
    """Return ordered list of (str(operand), diamond_node) across the entire AST."""
    seen = {}

    def traverse(curr):
        if curr is None:
            return
        if isinstance(curr, ast.Diamond):
            key = str(curr.operand)
            if key not in seen:
                seen[key] = curr
            traverse(curr.operand)
        elif isinstance(curr, (ast.Box, ast.Not)):
            traverse(curr.operand)
        elif isinstance(curr, (ast.And, ast.Or)):
            traverse(curr.left)
            traverse(curr.right)

    traverse(node)
    return list(seen.items())


def count_effective_diamonds(node):
    return len(collect_unique_diamonds(node))


def extract_modals(node):
    diamonds = []
    top_level_boxes = []

    def traverse_diamonds(curr):
        if curr is None:
            return
        if isinstance(curr, ast.Diamond):
            diamonds.append(curr)
        elif isinstance(curr, (ast.Box, ast.Not)):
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


def _dsatur_coloring_map(nodes, edges):
    if not nodes:
        return 0, {}

    colors = {}
    degree = {}
    saturation = {}
    heap = []

    for v in nodes:
        deg = len(edges[v])
        if deg == 0:
            colors[v] = 1
        else:
            degree[v] = deg
            saturation[v] = set()
            heap.append((0, -deg, v))

    heapq.heapify(heap)

    while heap:
        neg_sat, neg_deg, best_node = heapq.heappop(heap)
        if best_node in colors:
            continue
        if -neg_sat != len(saturation[best_node]) or -neg_deg != degree[best_node]:
            continue

        used = saturation[best_node]
        color = 1
        while color in used:
            color += 1

        colors[best_node] = color

        for neighbor in edges[best_node]:
            if neighbor not in colors:
                saturation[neighbor].add(color)
                degree[neighbor] -= 1
                heapq.heappush(
                    heap, (-len(saturation[neighbor]), -degree[neighbor], neighbor)
                )

    return (max(colors.values()) if colors else 0), colors


def dsatur_coloring(nodes, edges):
    chromatic_number, _ = _dsatur_coloring_map(nodes, edges)
    return chromatic_number


def compute_dcc_coloring(nnf_root):
    """Return (world_bound, diamond_operand_to_color) using DSATUR when flat."""
    if has_nested_modalities(nnf_root):
        return count_effective_diamonds(nnf_root) + 1, {}

    diamonds, top_boxes = extract_modals(nnf_root)
    if not diamonds:
        return 1, {}

    unique_diamonds = []
    seen_keys = set()
    for diamond in diamonds:
        key = str(diamond.operand)
        if key not in seen_keys:
            seen_keys.add(key)
            unique_diamonds.append((key, diamond))

    box_constraints = {}
    for box in top_boxes:
        box_constraints.update(get_literals(box.operand))

    diamond_literals = [get_literals(d.operand) for _, d in unique_diamonds]
    nodes = list(range(len(unique_diamonds)))
    edges = {i: set() for i in nodes}

    box_conflicts = [
        any(
            var in literals and literals[var] != sign
            for var, sign in box_constraints.items()
        )
        for literals in diamond_literals
    ]

    box_conflict_nodes = [i for i, has_conflict in enumerate(box_conflicts) if has_conflict]
    if box_conflict_nodes:
        all_nodes = set(nodes)
        for i in box_conflict_nodes:
            edges[i].update(all_nodes)
            edges[i].discard(i)
        conflict_set = set(box_conflict_nodes)
        for j in nodes:
            if not box_conflicts[j]:
                edges[j].update(conflict_set)

    pos_by_var = {}
    neg_by_var = {}
    for i, literals in enumerate(diamond_literals):
        for var, sign in literals.items():
            if sign:
                pos_by_var.setdefault(var, []).append(i)
            else:
                neg_by_var.setdefault(var, []).append(i)

    for var, pos_nodes in pos_by_var.items():
        neg_nodes = neg_by_var.get(var)
        if not neg_nodes:
            continue
        for i in pos_nodes:
            edges[i].update(neg_nodes)
        for j in neg_nodes:
            edges[j].update(pos_nodes)

    chromatic_number, node_colors = _dsatur_coloring_map(nodes, edges)
    diamond_colors = {
        unique_diamonds[i][0]: node_colors[i] for i in nodes
    }
    return chromatic_number + 1, diamond_colors


def compute_dcc_worlds(nnf_root):
    worlds, _ = compute_dcc_coloring(nnf_root)
    return worlds


def assign_diamond_worlds(nnf_root):
    """Return ((shared_worlds, shared_map), (unshared_worlds, unshared_map)).

    Each map assigns every distinct diamond operand string to a witness world >= 2.
    ``shared`` reuses DCC color classes (optimistic); ``unshared`` gives each
    distinct diamond requirement its own witness world (complete).
    """
    unique_diamonds = collect_unique_diamonds(nnf_root)
    if not unique_diamonds:
        return (1, {}), (1, {})

    unshared_map = {
        op_key: idx + 2 for idx, (op_key, _) in enumerate(unique_diamonds)
    }
    unshared_worlds = len(unique_diamonds) + 1

    _, diamond_colors = compute_dcc_coloring(nnf_root)
    if not diamond_colors:
        return (unshared_worlds, unshared_map), (unshared_worlds, unshared_map)

    shared_map = {}
    next_world = max(diamond_colors.values(), default=0) + 2
    for op_key, _ in unique_diamonds:
        if op_key in diamond_colors:
            shared_map[op_key] = diamond_colors[op_key] + 1
        else:
            shared_map[op_key] = next_world
            next_world += 1
    shared_worlds = max(shared_map.values(), default=1)
    return (shared_worlds, shared_map), (unshared_worlds, unshared_map)
