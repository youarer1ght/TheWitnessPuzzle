"""Exact polyomino (Tetris) packing and hollow/subtractive cancellation solver."""

from __future__ import annotations

from collections import Counter

from .grid import GridTopology
from .schema import Coord, Polyomino, normalize_shape


def unique_rotations(shape: tuple[Coord, ...], rotatable: bool) -> list[tuple[Coord, ...]]:
    """Return deduplicated normalized orientations for a polyomino shape."""
    base = normalize_shape(shape)
    if not rotatable:
        return [base]
    seen: set[tuple[Coord, ...]] = set()
    result: list[tuple[Coord, ...]] = []
    cur = base
    for _ in range(4):
        if cur not in seen:
            seen.add(cur)
            result.append(cur)
        cur = normalize_shape([(dy, -dx) for dx, dy in cur])
    return result


def validate_polyominoes(
    polyominoes: list[Polyomino],
    region_cells: frozenset[Coord],
    topo: GridTopology,
) -> bool:
    """Return True if ``polyominoes`` can exactly cover ``region_cells``.

    Supports:
    - Positive pieces (rotatable and fixed) via bitmask Exact Cover + FFD ordering.
    - Negative (hollow/subtractive) pieces:
      * Net area == 0: pieces cancel each other completely to 0 everywhere.
      * Net area == len(region_cells): overlay count inside puzzle bounds matches
        1 inside ``region_cells`` and 0 outside.
    """
    if not polyominoes:
        return True

    has_negative = any(p.negative for p in polyominoes)
    net_area = sum(-len(p.shape) if p.negative else len(p.shape) for p in polyominoes)

    if not has_negative:
        if net_area != len(region_cells):
            return False
        return _solve_positive_exact_cover(polyominoes, region_cells, topo)

    if net_area == 0:
        # Authentic Witness Swamp rule: when positive and negative (hollow) polyominoes
        # have net area == 0, the spatial polyomino constraint cancels out completely
        # regardless of the region's shape or whether individual piece shapes match.
        return True

    if net_area != len(region_cells):
        return False

    return _solve_hollow_overlay(polyominoes, region_cells, topo)


def _logical_cells(region_cells: frozenset[Coord], topo: GridTopology) -> set[Coord]:
    return {topo.cell_to_logical(c) for c in region_cells}


def _solve_positive_exact_cover(
    polyominoes: list[Polyomino],
    region_cells: frozenset[Coord],
    topo: GridTopology,
) -> bool:
    logical = sorted(_logical_cells(region_cells, topo))
    cell_to_bit = {c: i for i, c in enumerate(logical)}
    target_mask = (1 << len(logical)) - 1

    # Cache rotations per canonical piece key
    piece_keys = [(p.shape, p.rotatable) for p in polyominoes]
    # Sort largest area first (FFD), then fewest orientations, then canonical shape
    orient_map: dict[tuple[tuple[Coord, ...], bool], list[tuple[Coord, ...]]] = {}
    for key in piece_keys:
        if key not in orient_map:
            orient_map[key] = unique_rotations(key[0], key[1])

    piece_keys.sort(key=lambda k: (-len(k[0]), len(orient_map[k]), k[0]))

    # Compute valid placement bitmasks for each unique piece key
    placements_cache: dict[tuple[tuple[Coord, ...], bool], list[int]] = {}
    for key in orient_map:
        masks_set: set[int] = set()
        for orient in orient_map[key]:
            for cx, cy in logical:
                mask = 0
                ok = True
                for dx, dy in orient:
                    nx = (cx + dx) % topo.width if topo.pillar else cx + dx
                    ny = cy + dy
                    if not topo.pillar and not (0 <= nx < topo.width):
                        ok = False
                        break
                    if not (0 <= ny < topo.height):
                        ok = False
                        break
                    bit = cell_to_bit.get((nx, ny))
                    if bit is None:
                        ok = False
                        break
                    mask |= 1 << bit
                if ok and mask.bit_count() == len(orient):
                    masks_set.add(mask)
        if not masks_set:
            return False
        placements_cache[key] = sorted(masks_set)

    n = len(piece_keys)
    placements_per_piece = [placements_cache[k] for k in piece_keys]
    same_as_prev = [i > 0 and piece_keys[i] == piece_keys[i - 1] for i in range(n)]

    def backtrack(idx: int, used_mask: int, prev_choice: int) -> bool:
        if idx == n:
            return used_mask == target_mask
        masks = placements_per_piece[idx]
        start = prev_choice + 1 if same_as_prev[idx] else 0
        for choice in range(start, len(masks)):
            m = masks[choice]
            if (used_mask & m) == 0:
                if backtrack(idx + 1, used_mask | m, choice):
                    return True
        return False

    return backtrack(0, 0, -1)


def _solve_zero_net_cancellation(polyominoes: list[Polyomino]) -> bool:
    """Check if positive and negative pieces can completely cancel to 0 on an unbounded grid."""
    pos_counts: Counter[tuple[tuple[Coord, ...], bool]] = Counter()
    neg_counts: Counter[tuple[tuple[Coord, ...], bool]] = Counter()
    orient_map: dict[tuple[tuple[Coord, ...], bool], list[tuple[Coord, ...]]] = {}

    for p in polyominoes:
        key = (p.shape, p.rotatable)
        if key not in orient_map:
            orient_map[key] = unique_rotations(p.shape, p.rotatable)
        if p.negative:
            neg_counts[key] += 1
        else:
            pos_counts[key] += 1

    # Fast exact-pair cancellation (including matching rotatable shapes)
    for key in list(pos_counts.keys()):
        if neg_counts[key] > 0:
            cancel = min(pos_counts[key], neg_counts[key])
            pos_counts[key] -= cancel
            neg_counts[key] -= cancel
            if pos_counts[key] == 0:
                del pos_counts[key]
            if neg_counts[key] == 0:
                del neg_counts[key]

    # Also cancel if one is rotatable and shares an orientation with a fixed opposite piece
    for p_key in list(pos_counts.keys()):
        p_orients = set(orient_map[p_key])
        for n_key in list(neg_counts.keys()):
            if p_orients.intersection(orient_map[n_key]):
                cancel = min(pos_counts[p_key], neg_counts[n_key])
                pos_counts[p_key] -= cancel
                neg_counts[n_key] -= cancel
                if pos_counts[p_key] == 0:
                    del pos_counts[p_key]
                if neg_counts[n_key] == 0:
                    del neg_counts[n_key]
                if p_key not in pos_counts:
                    break

    if not pos_counts and not neg_counts:
        return True

    board: dict[Coord, int] = {}

    def apply_piece(orient: tuple[Coord, ...], ox: int, oy: int, delta: int) -> None:
        for dx, dy in orient:
            pt = (ox + dx, oy + dy)
            new_val = board.get(pt, 0) + delta
            if new_val == 0:
                board.pop(pt, None)
            else:
                board[pt] = new_val

    def backtrack(rem_pos_area: int, rem_neg_area: int) -> bool:
        if not pos_counts and not neg_counts:
            return not board

        pos_sum = 0
        neg_sum = 0
        for v in board.values():
            if v > 0:
                pos_sum += v
            else:
                neg_sum -= v
        if pos_sum > rem_neg_area or neg_sum > rem_pos_area:
            return False

        if not board:
            # Start a new connected component: pin the largest remaining positive piece at (0, 0).
            if not pos_counts:
                return False
            key = max(pos_counts.keys(), key=lambda k: (len(k[0]), -len(orient_map[k])))
            area = len(key[0])
            pos_counts[key] -= 1
            if pos_counts[key] == 0:
                del pos_counts[key]
            for orient in orient_map[key]:
                apply_piece(orient, 0, 0, 1)
                if backtrack(rem_pos_area - area, rem_neg_area):
                    apply_piece(orient, 0, 0, -1)
                    pos_counts[key] += 1
                    return True
                apply_piece(orient, 0, 0, -1)
            pos_counts[key] += 1
            return False

        # Pick an uncancelled cell and cover it with a piece of the opposite sign
        target = min(board.keys())
        val = board[target]
        need_pos = val < 0
        counts = pos_counts if need_pos else neg_counts
        delta = 1 if need_pos else -1

        keys = sorted(counts.keys(), key=lambda k: (-len(k[0]), len(orient_map[k])))
        for key in keys:
            area = len(key[0])
            counts[key] -= 1
            if counts[key] == 0:
                del counts[key]
            next_pos_area = rem_pos_area - area if need_pos else rem_pos_area
            next_neg_area = rem_neg_area if need_pos else rem_neg_area - area
            for orient in orient_map[key]:
                for dx, dy in orient:
                    ox = target[0] - dx
                    oy = target[1] - dy
                    apply_piece(orient, ox, oy, delta)
                    if backtrack(next_pos_area, next_neg_area):
                        apply_piece(orient, ox, oy, -delta)
                        counts[key] += 1
                        return True
                    apply_piece(orient, ox, oy, -delta)
            counts[key] += 1
        return False

    total_pos = sum(len(k[0]) * c for k, c in pos_counts.items())
    total_neg = sum(len(k[0]) * c for k, c in neg_counts.items())
    return backtrack(total_pos, total_neg)


def _solve_hollow_overlay(
    polyominoes: list[Polyomino],
    region_cells: frozenset[Coord],
    topo: GridTopology,
) -> bool:
    """Solve general positive + negative polyomino overlay inside puzzle bounds."""
    w, h = topo.width, topo.height
    num_cells = w * h
    region_logical = _logical_cells(region_cells, topo)

    target = [0] * num_cells
    for cx, cy in region_logical:
        target[cy * w + cx] = 1

    piece_specs: list[tuple[tuple[Coord, ...], bool, bool]] = [
        (p.shape, p.rotatable, p.negative) for p in polyominoes
    ]
    # Place negative pieces last? Actually largest area first, then positive before negative
    # helps prune impossible overlaps quickly.
    orient_map: dict[tuple[tuple[Coord, ...], bool], list[tuple[Coord, ...]]] = {}
    for shape, rot, _ in piece_specs:
        k = (shape, rot)
        if k not in orient_map:
            orient_map[k] = unique_rotations(shape, rot)

    piece_specs.sort(key=lambda s: (-len(s[0]), s[2], len(orient_map[(s[0], s[1])]), s[0]))

    placements_cache: dict[tuple[tuple[Coord, ...], bool], list[tuple[int, ...]]] = {}
    for k, orients in orient_map.items():
        unique_pls: set[tuple[int, ...]] = set()
        for orient in orients:
            for cy in range(h):
                for cx in range(w):
                    idxs: list[int] = []
                    ok = True
                    for dx, dy in orient:
                        nx = (cx + dx) % w if topo.pillar else cx + dx
                        ny = cy + dy
                        if not topo.pillar and not (0 <= nx < w):
                            ok = False
                            break
                        if not (0 <= ny < h):
                            ok = False
                            break
                        idxs.append(ny * w + nx)
                    if ok and len(set(idxs)) == len(orient):
                        unique_pls.add(tuple(sorted(idxs)))
        if not unique_pls:
            return False
        placements_cache[k] = sorted(unique_pls)

    n = len(piece_specs)
    placements_per_piece = [placements_cache[(s[0], s[1])] for s in piece_specs]
    is_neg = [s[2] for s in piece_specs]
    areas = [len(s[0]) for s in piece_specs]
    same_as_prev = [i > 0 and piece_specs[i] == piece_specs[i - 1] for i in range(n)]

    rem_pos_count = [0] * (n + 1)
    rem_neg_count = [0] * (n + 1)
    rem_pos_area = [0] * (n + 1)
    rem_neg_area = [0] * (n + 1)
    for i in range(n - 1, -1, -1):
        rem_pos_count[i] = rem_pos_count[i + 1] + (0 if is_neg[i] else 1)
        rem_neg_count[i] = rem_neg_count[i + 1] + (1 if is_neg[i] else 0)
        rem_pos_area[i] = rem_pos_area[i + 1] + (0 if is_neg[i] else areas[i])
        rem_neg_area[i] = rem_neg_area[i + 1] + (areas[i] if is_neg[i] else 0)

    counts = [0] * num_cells

    def backtrack(idx: int, prev_choice: int) -> bool:
        if idx == n:
            return counts == target

        rp = rem_pos_count[idx]
        rn = rem_neg_count[idx]
        need_pos_total = 0
        need_neg_total = 0
        for c in range(num_cells):
            diff = target[c] - counts[c]
            if diff > 0:
                if diff > rp:
                    return False
                need_pos_total += diff
            elif diff < 0:
                if -diff > rn:
                    return False
                need_neg_total += -diff

        if need_pos_total > rem_pos_area[idx] or need_neg_total > rem_neg_area[idx]:
            return False

        pls = placements_per_piece[idx]
        delta = -1 if is_neg[idx] else 1
        start = prev_choice if same_as_prev[idx] else 0
        for choice in range(start, len(pls)):
            idxs = pls[choice]
            for c in idxs:
                counts[c] += delta
            if backtrack(idx + 1, choice):
                for c in idxs:
                    counts[c] -= delta
                return True
            for c in idxs:
                counts[c] -= delta
        return False

    return backtrack(0, 0)
