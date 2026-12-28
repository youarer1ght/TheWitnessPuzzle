"""Layer 3: Pure stateless rule validators and negation meta-validator."""

from __future__ import annotations

from collections import Counter
from itertools import combinations

from .grid import GridTopology
from .polyomino import validate_polyominoes
from .regions import Region, extract_regions
from .schema import (
    CellEntity,
    Coord,
    Hexagon,
    LineColor,
    Negation,
    Polyomino,
    Puzzle,
    SolutionPath,
    Square,
    Star,
    Triangle,
)
from .symmetry import trace_path


def is_hexagon_collected(h: Hexagon, line_map: dict[Coord, LineColor]) -> bool:
    """Return True if hexagon ``h`` is satisfied by ``line_map``."""
    actual = line_map.get(h.pos)
    if actual is None:
        return False
    if h.line_color == LineColor.ANY:
        return True
    return actual == h.line_color


def validate_hexagons(
    puzzle: Puzzle,
    line_map: dict[Coord, LineColor],
) -> list[int]:
    """Return indices of uncollected (failing) hexagons in ``puzzle.hexagons``."""
    return [i for i, h in enumerate(puzzle.hexagons) if not is_hexagon_collected(h, line_map)]


def validate_triangles(
    triangles: list[Triangle],
    topo: GridTopology,
    line_map: dict[Coord, LineColor],
) -> list[Triangle]:
    """Return failing triangles whose adjacent drawn edge count != ``count``."""
    failing: list[Triangle] = []
    for t in triangles:
        drawn = sum(1 for e in topo.cell_edges(t.pos) if e in line_map)
        if drawn != t.count:
            failing.append(t)
    return failing


def validate_squares(squares: list[Square]) -> list[Square]:
    """Return failing squares if more than one color is present in the region."""
    if len(squares) <= 1:
        return []
    colors = {s.color for s in squares}
    if len(colors) <= 1:
        return []
    return list(squares)


def validate_stars(
    stars: list[Star],
    all_entities: list[CellEntity],
    extra_colors: list[str] | tuple[str, ...] = (),
) -> list[Star]:
    """Return failing stars whose color does not occur exactly twice among all active symbols.

    ``extra_colors`` includes retained negation symbols (e.g. a white negation that
    cancelled an error still counts as a white symbol for a white star in The Witness).
    """
    if not stars:
        return []
    counts: Counter[str] = Counter(e.color for e in all_entities)
    for col in extra_colors:
        counts[col] += 1
    return [s for s in stars if counts[s.color] != 2]


def region_entities(puzzle: Puzzle, region: Region) -> list[CellEntity]:
    """Collect all non-negation cell entities located inside ``region.cells``."""
    cells = region.cells
    out: list[CellEntity] = []
    for sq in puzzle.squares:
        if sq.pos in cells:
            out.append(sq)
    for st in puzzle.stars:
        if st.pos in cells:
            out.append(st)
    for tr in puzzle.triangles:
        if tr.pos in cells:
            out.append(tr)
    for po in puzzle.polyominoes:
        if po.pos in cells:
            out.append(po)
    return out


def region_negations(puzzle: Puzzle, region: Region) -> list[Negation]:
    """Return negation symbols located inside ``region.cells``."""
    cells = region.cells
    return [ng for ng in puzzle.negations if ng.pos in cells]


def region_negation_count(puzzle: Puzzle, region: Region) -> int:
    """Count negation symbols located inside ``region.cells``."""
    cells = region.cells
    return sum(1 for ng in puzzle.negations if ng.pos in cells)


def validate_region_entities(
    entities: list[CellEntity],
    region_cells: frozenset[Coord],
    topo: GridTopology,
    line_map: dict[Coord, LineColor],
    active_negation_colors: tuple[str, ...] = (),
) -> bool:
    """Validate a concrete subset of cell entities inside a single region."""
    squares: list[Square] = []
    stars: list[Star] = []
    triangles: list[Triangle] = []
    polyominoes: list[Polyomino] = []

    for e in entities:
        if isinstance(e, Square):
            squares.append(e)
        elif isinstance(e, Star):
            stars.append(e)
        elif isinstance(e, Triangle):
            triangles.append(e)
        elif isinstance(e, Polyomino):
            polyominoes.append(e)

    if validate_squares(squares):
        return False
    if validate_stars(stars, entities, extra_colors=active_negation_colors):
        return False
    if validate_triangles(triangles, topo, line_map):
        return False
    if not validate_polyominoes(polyominoes, region_cells, topo):
        return False
    return True


def validate_region_with_negations(
    entities: list[CellEntity],
    k_negations: int,
    assigned_hex_count: int,
    region_cells: frozenset[Coord],
    topo: GridTopology,
    line_map: dict[Coord, LineColor],
    negation_colors: tuple[str, ...] | None = None,
) -> bool:
    """Check if a region is valid when it cancels ``assigned_hex_count`` boundary hexagons.

    Rules enforced:
    - Total eliminated entities ``|S_cells| + assigned_hex_count <= k_negations``.
    - Leftover negations ``k_negations - (|S_cells| + assigned_hex_count)`` must be even
      (mutual cancellation pairs).
    - Retained negations that actively cancelled errors (``|S_cells| + assigned_hex_count``)
      still contribute their color (default ``"white"``) to star-pairing counts.
    - Minimality: every removed cell entity ``e in S_cells`` must genuinely cause a failure
      if re-added to the remaining valid entities (no wasted/empty negation).
    """
    rem_k = k_negations - assigned_hex_count
    if rem_k < 0:
        return False

    all_neg_colors = negation_colors if negation_colors is not None else ("white",) * k_negations

    if rem_k == 0:
        active_cols = all_neg_colors[:assigned_hex_count]
        return validate_region_entities(
            entities, region_cells, topo, line_map, active_negation_colors=active_cols
        )

    n = len(entities)
    # Try every possible number of eliminated cell entities m such that (rem_k - m) is even.
    for m in range(min(rem_k, n) + 1):
        if (rem_k - m) % 2 != 0:
            continue
        active_count = m + assigned_hex_count
        active_cols = all_neg_colors[:active_count]
        if m == 0:
            if validate_region_entities(
                entities, region_cells, topo, line_map, active_negation_colors=active_cols
            ):
                return True
            continue
        for remove_idxs in combinations(range(n), m):
            remove_set = set(remove_idxs)
            kept = [entities[i] for i in range(n) if i not in remove_set]
            if not validate_region_entities(
                kept, region_cells, topo, line_map, active_negation_colors=active_cols
            ):
                continue
            # Minimality check: every removed entity must break validity if put back.
            if all(
                not validate_region_entities(
                    kept + [entities[i]],
                    region_cells,
                    topo,
                    line_map,
                    active_negation_colors=active_cols,
                )
                for i in remove_idxs
            ):
                return True
    return False


def region_boundary_hex_indices(
    puzzle: Puzzle,
    region: Region,
    topo: GridTopology,
    uncollected_hex_idxs: list[int],
) -> list[int]:
    """Return uncollected hexagon indices adjacent to ``region.cells``."""
    out: list[int] = []
    for hi in uncollected_hex_idxs:
        h = puzzle.hexagons[hi]
        if any(c in region.cells for c in topo.adjacent_cells(h.pos)):
            out.append(hi)
    return out


def validate_regions_global(
    puzzle: Puzzle,
    regions: list[Region],
    topo: GridTopology,
    line_map: dict[Coord, LineColor],
) -> bool:
    """Validate all regions and hexagons globally, including cross-region negation assignment."""
    uncollected = validate_hexagons(puzzle, line_map)

    if not puzzle.has_negations:
        if uncollected:
            return False
        for r in regions:
            ents = region_entities(puzzle, r)
            if not validate_region_entities(ents, r.cells, topo, line_map):
                return False
        return True

    # Partition regions by whether they have negations or uncollected boundary hexagons
    uncollected_set = set(uncollected)
    hex_to_regions: dict[int, list[int]] = {hi: [] for hi in uncollected}
    region_valid_counts: list[dict[int, bool]] = []
    region_adj_hexes: list[list[int]] = []
    region_k: list[int] = []
    region_ents: list[list[CellEntity]] = []

    for r_idx, r in enumerate(regions):
        negs = region_negations(puzzle, r)
        k = len(negs)
        neg_cols = tuple(ng.color for ng in negs)
        ents = region_entities(puzzle, r)
        adj_h = region_boundary_hex_indices(puzzle, r, topo, uncollected)
        region_k.append(k)
        region_ents.append(ents)
        region_adj_hexes.append(adj_h)
        for hi in adj_h:
            hex_to_regions[hi].append(r_idx)

        if k == 0:
            # Region cannot cancel any boundary hexagon; must satisfy itself outright.
            if not validate_region_entities(ents, r.cells, topo, line_map):
                return False
            region_valid_counts.append({0: True})
        else:
            # Precompute feasibility by number of assigned boundary hexagons (0 .. min(k, len(adj_h)))
            valid_c: dict[int, bool] = {}
            max_h = min(k, len(adj_h))
            for hc in range(max_h + 1):
                if validate_region_with_negations(
                    ents, k, hc, r.cells, topo, line_map, negation_colors=neg_cols
                ):
                    valid_c[hc] = True
            if not valid_c:
                return False
            region_valid_counts.append(valid_c)

    if not uncollected_set:
        # Every region already verified that hc=0 is valid (or k==0 passed).
        return all(0 in vc for vc in region_valid_counts)

    # Every uncollected hexagon must have at least one adjacent region with negations
    for hi in uncollected:
        if not any(region_k[ri] > 0 for ri in hex_to_regions[hi]):
            return False

    # Assign each uncollected hexagon to exactly one adjacent region with k > 0
    hex_order = sorted(
        uncollected,
        key=lambda hi: sum(1 for ri in hex_to_regions[hi] if region_k[ri] > 0),
    )
    assigned_count = [0] * len(regions)
    hex_remaining_by_region = [0] * len(regions)
    for hi in uncollected:
        for ri in hex_to_regions[hi]:
            if region_k[ri] > 0:
                hex_remaining_by_region[ri] += 1

    # Quick feasibility check: each region must have some valid count in [0, hex_remaining_by_region[ri]]
    for ri in range(len(regions)):
        if region_k[ri] > 0 and not any(
            c <= hex_remaining_by_region[ri] for c in region_valid_counts[ri]
        ):
            return False

    def assign_hex(idx: int) -> bool:
        if idx == len(hex_order):
            return all(assigned_count[ri] in region_valid_counts[ri] for ri in range(len(regions)))
        hi = hex_order[idx]
        candidates = [ri for ri in hex_to_regions[hi] if region_k[ri] > 0]
        # Decrement remaining available hexes for candidate regions
        for ri in candidates:
            hex_remaining_by_region[ri] -= 1

        ok = False
        for ri in candidates:
            new_c = assigned_count[ri] + 1
            if new_c <= region_k[ri]:
                # Check if some valid total count in [new_c, new_c + hex_remaining_by_region[ri]] exists
                max_possible = new_c + hex_remaining_by_region[ri]
                if any(new_c <= vc <= max_possible for vc in region_valid_counts[ri]):
                    assigned_count[ri] = new_c
                    if assign_hex(idx + 1):
                        ok = True
                        break
                    assigned_count[ri] -= 1

        for ri in candidates:
            hex_remaining_by_region[ri] += 1
        return ok

    return assign_hex(0)


def validate_solution(puzzle: Puzzle, path: SolutionPath) -> bool:
    """Return True if ``path`` is a complete, fully valid solution to ``puzzle``."""
    traced = trace_path(puzzle, path)
    if traced is None:
        return False
    line_map, topo, _ = traced
    regions = extract_regions(topo, line_map, puzzle.missing_cells)
    return validate_regions_global(puzzle, regions, topo, line_map)


def diagnose_solution(puzzle: Puzzle, path: SolutionPath) -> dict[str, object]:
    """Diagnose ``path`` against ``puzzle`` and list every violated symbol position.

    Returns ``{"valid", "trace_ok", "failing_positions", "region_count", "uncollected_hexagons"}``.
    """
    traced = trace_path(puzzle, path)
    if traced is None:
        return {
            "valid": False,
            "trace_ok": False,
            "failing_positions": [h.pos for h in puzzle.hexagons],
            "region_count": 0,
            "uncollected_hexagons": [h.pos for h in puzzle.hexagons],
        }

    line_map, topo, _ = traced
    regions = extract_regions(topo, line_map, puzzle.missing_cells)
    uncollected_idxs = validate_hexagons(puzzle, line_map)
    uncollected_hex_pos = [puzzle.hexagons[i].pos for i in uncollected_idxs]

    valid = validate_regions_global(puzzle, regions, topo, line_map)
    if valid:
        return {
            "valid": True,
            "trace_ok": True,
            "failing_positions": [],
            "region_count": len(regions),
            "uncollected_hexagons": uncollected_hex_pos,
        }

    failing: list[Coord] = []
    failing_set: set[Coord] = set()

    def add_fail(pos: Coord) -> None:
        if pos not in failing_set:
            failing_set.add(pos)
            failing.append(pos)

    for hp in uncollected_hex_pos:
        add_fail(hp)

    for r in regions:
        negs = region_negations(puzzle, r)
        k = len(negs)
        neg_cols = tuple(ng.color for ng in negs)
        ents = region_entities(puzzle, r)
        adj_h = region_boundary_hex_indices(puzzle, r, topo, uncollected_idxs)

        if k > 0:
            # If this region cannot satisfy itself even with any subset of boundary hexagons,
            # highlight its failing symbols and its negation marks.
            max_h = min(k, len(adj_h))
            region_ok = any(
                validate_region_with_negations(
                    ents, k, hc, r.cells, topo, line_map, negation_colors=neg_cols
                )
                for hc in range(max_h + 1)
            )
            if not region_ok:
                for ng in puzzle.negations:
                    if ng.pos in r.cells:
                        add_fail(ng.pos)
            else:
                continue

        squares = [e for e in ents if isinstance(e, Square)]
        stars = [e for e in ents if isinstance(e, Star)]
        triangles = [e for e in ents if isinstance(e, Triangle)]
        polys = [e for e in ents if isinstance(e, Polyomino)]

        for sq in validate_squares(squares):
            add_fail(sq.pos)
        for st in validate_stars(stars, ents):
            add_fail(st.pos)
        for tr in validate_triangles(triangles, topo, line_map):
            add_fail(tr.pos)
        if polys and not validate_polyominoes(polys, r.cells, topo):
            for po in polys:
                add_fail(po.pos)

    return {
        "valid": False,
        "trace_ok": True,
        "failing_positions": failing,
        "region_count": len(regions),
        "uncollected_hexagons": uncollected_hex_pos,
    }
