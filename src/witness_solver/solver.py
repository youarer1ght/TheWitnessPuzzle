"""Layer 4: Solvers — NaiveSolver (reference oracle) and PrunedSolver (branch-and-bound)."""

from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any

from .grid import DIRECTIONS, GridTopology
from .regions import extract_regions
from .schema import Coord, LineColor, Puzzle, SolutionPath
from .symmetry import SymmetryMapper
from .validators import (
    is_hexagon_collected,
    region_boundary_hex_indices,
    region_entities,
    region_negation_count,
    region_negations,
    validate_hexagons,
    validate_region_entities,
    validate_region_with_negations,
    validate_regions_global,
)

PRUNE_REASON_KEYS: tuple[str, ...] = (
    "exit_unreachable",
    "hexagon",
    "triangle",
    "region",
)


@dataclass
class SolveReport:
    """Detailed metrics and optional step trace returned by ``solve_with_report``."""

    solutions: list[SolutionPath]
    elapsed_ms: float
    nodes_visited: int
    pruned_count: int
    prune_reasons: dict[str, int] = field(
        default_factory=lambda: {k: 0 for k in PRUNE_REASON_KEYS}
    )
    trace: list[dict[str, Any]] = field(default_factory=list)


def _split_line_map(line_map: dict[Coord, LineColor]) -> tuple[list[list[int]], list[list[int]]]:
    line_a: list[list[int]] = []
    line_b: list[list[int]] = []
    for (x, y), color in line_map.items():
        if color == LineColor.LINE_A:
            line_a.append([x, y])
        else:
            line_b.append([x, y])
    return line_a, line_b


def _make_trace_event(
    event: str,
    reason: str,
    path: list[Coord],
    line_map: dict[Coord, LineColor],
) -> dict[str, Any]:
    line_a, line_b = _split_line_map(line_map)
    return {
        "event": event,
        "reason": reason,
        "path": [[x, y] for x, y in path],
        "line_a": line_a,
        "line_b": line_b,
    }


def _build_vertex_adj(
    topo: GridTopology,
    broken_edges: frozenset[Coord],
) -> dict[Coord, tuple[tuple[Coord, Coord], ...]]:
    """Precompute unbroken ``(edge, neighbor_vertex)`` adjacency for every vertex."""
    adj: dict[Coord, tuple[tuple[Coord, Coord], ...]] = {}
    for y in range(0, topo.grid_h, 2):
        for x in range(0, topo.grid_w, 2):
            v = (x, y)
            nbrs: list[tuple[Coord, Coord]] = []
            for d in DIRECTIONS:
                res = topo.step_vertex(v, d)
                if res is not None and res[0] not in broken_edges:
                    nbrs.append(res)
            adj[v] = tuple(nbrs)
    return adj


def _reachable_vertices_fast(
    start: Coord,
    vertex_adj: dict[Coord, tuple[tuple[Coord, Coord], ...]],
    line_map: dict[Coord, LineColor],
) -> set[Coord]:
    """Return vertices reachable from ``start`` without entering any other visited vertex."""
    visited: set[Coord] = {start}
    stack: list[Coord] = [start]
    while stack:
        v = stack.pop()
        for e, nv in vertex_adj[v]:
            if nv not in visited and nv not in line_map and e not in line_map:
                visited.add(nv)
                stack.append(nv)
    return visited


def _edge_is_reachable(
    topo: GridTopology,
    edge: Coord,
    line_map: dict[Coord, LineColor],
    reach: set[Coord],
    broken_edges: frozenset[Coord],
) -> bool:
    if edge in broken_edges or edge in line_map:
        return False
    u, v = topo.edge_endpoints(edge)
    return u in reach and v in reach


class NaiveSolver:
    """Zero-pruning DFS solver used as the exact ground-truth oracle for fuzz testing."""

    def solve(
        self,
        puzzle: Puzzle,
        find_all: bool = False,
        max_solutions: int | None = None,
        max_nodes: int | None = None,
    ) -> list[SolutionPath]:
        return self.solve_with_report(
            puzzle,
            find_all=find_all,
            max_solutions=max_solutions,
            record_trace=False,
            max_nodes=max_nodes,
        ).solutions

    def solve_with_report(
        self,
        puzzle: Puzzle,
        find_all: bool = False,
        max_solutions: int | None = None,
        record_trace: bool = False,
        max_trace: int = 400,
        max_nodes: int | None = None,
    ) -> SolveReport:
        t0 = time.perf_counter()
        topo = GridTopology.from_puzzle(puzzle)
        sym = SymmetryMapper(topo, puzzle.symmetry)
        solutions: list[SolutionPath] = []
        nodes_visited = 0
        trace: list[dict[str, Any]] = []

        def dfs(p1: Coord, p2: Coord | None, path: list[Coord], line_map: dict[Coord, LineColor]) -> bool:
            nonlocal nodes_visited
            nodes_visited += 1
            if record_trace and len(trace) < max_trace:
                trace.append(_make_trace_event("visit", "", path, line_map))

            at_exit = p1 in puzzle.exits and (not sym.enabled or (p2 is not None and p2 in puzzle.exits))
            if at_exit:
                regions = extract_regions(topo, line_map, puzzle.missing_cells)
                if validate_regions_global(puzzle, regions, topo, line_map):
                    solutions.append(tuple(path))
                    if record_trace and len(trace) < max_trace:
                        trace.append(_make_trace_event("solution", "", path, line_map))
                    if not find_all:
                        return True
                    if max_solutions is not None and len(solutions) >= max_solutions:
                        return True

            for d in DIRECTIONS:
                step = sym.try_step(p1, p2, d, puzzle.broken_edges, line_map)
                if step is None:
                    continue
                line_map[step.edge_1] = LineColor.LINE_A
                line_map[step.next_p1] = LineColor.LINE_A
                if sym.enabled:
                    assert step.edge_2 is not None and step.next_p2 is not None
                    line_map[step.edge_2] = LineColor.LINE_B
                    line_map[step.next_p2] = LineColor.LINE_B
                path.append(step.edge_1)
                path.append(step.next_p1)

                stop = dfs(step.next_p1, step.next_p2, path, line_map)

                path.pop()
                path.pop()
                del line_map[step.edge_1]
                del line_map[step.next_p1]
                if sym.enabled:
                    assert step.edge_2 is not None and step.next_p2 is not None
                    del line_map[step.edge_2]
                    del line_map[step.next_p2]

                if stop:
                    return True
            return False

        for start in sorted(puzzle.starts):
            init = sym.initial_state(start)
            if init is None:
                continue
            p1, p2 = init
            line_map: dict[Coord, LineColor] = {p1: LineColor.LINE_A}
            if p2 is not None:
                line_map[p2] = LineColor.LINE_B
            if dfs(p1, p2, [p1], line_map):
                break

        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        return SolveReport(
            solutions=solutions,
            elapsed_ms=elapsed_ms,
            nodes_visited=nodes_visited,
            pruned_count=0,
            prune_reasons={k: 0 for k in PRUNE_REASON_KEYS},
            trace=trace,
        )


class PrunedSolver:
    """Branch-and-bound DFS solver with sound reachability and finalized-region pruning."""

    def solve(
        self,
        puzzle: Puzzle,
        find_all: bool = False,
        max_solutions: int | None = None,
        max_nodes: int | None = None,
    ) -> list[SolutionPath]:
        return self.solve_with_report(
            puzzle,
            find_all=find_all,
            max_solutions=max_solutions,
            record_trace=False,
            max_nodes=max_nodes,
        ).solutions

    def solve_with_report(
        self,
        puzzle: Puzzle,
        find_all: bool = False,
        max_solutions: int | None = None,
        record_trace: bool = False,
        max_trace: int = 400,
        max_nodes: int | None = None,
    ) -> SolveReport:
        t0 = time.perf_counter()
        topo = GridTopology.from_puzzle(puzzle)
        sym = SymmetryMapper(topo, puzzle.symmetry)
        solutions: list[SolutionPath] = []
        nodes_visited = 0
        pruned_count = 0
        prune_reasons: dict[str, int] = {k: 0 for k in PRUNE_REASON_KEYS}
        trace: list[dict[str, Any]] = []

        has_neg = puzzle.has_negations
        has_hex = bool(puzzle.hexagons)
        has_tri = bool(puzzle.triangles)
        has_cell_rules = bool(
            puzzle.squares or puzzle.stars or puzzle.triangles or puzzle.polyominoes or puzzle.negations
        )
        exits = puzzle.exits
        vertex_adj = _build_vertex_adj(topo, puzzle.broken_edges)
        active_cell_corners: tuple[tuple[Coord, Coord, Coord, Coord], ...] = tuple(
            topo.cell_vertices(c)
            for c in topo.all_cells()
            if c not in puzzle.missing_cells
        )
        tri_specs: tuple[tuple[int, tuple[tuple[Coord, Coord, Coord], ...]], ...] = tuple(
            (
                tr.count,
                tuple((e, *topo.edge_endpoints(e)) for e in topo.cell_edges(tr.pos)),
            )
            for tr in puzzle.triangles
        )
        hex_specs: tuple[tuple[Hexagon, bool, Coord | None, Coord | None], ...] = tuple(
            (
                h,
                topo.is_vertex(h.pos),
                None if topo.is_vertex(h.pos) else topo.edge_endpoints(h.pos)[0],
                None if topo.is_vertex(h.pos) else topo.edge_endpoints(h.pos)[1],
            )
            for h in puzzle.hexagons
        )

        # Precompute mandatory separation edges between adjacent differently-colored squares
        # (100% sound when puzzle has no negation symbols; dramatically speeds up 6x6+ boards).
        mandatory_sep_specs: tuple[tuple[Coord, Coord, Coord], ...] = ()
        if not has_neg and len(puzzle.squares) >= 2:
            sq_by_pos = {sq.pos: sq.color for sq in puzzle.squares if sq.pos not in puzzle.missing_cells}
            sep_set: set[Coord] = set()
            for pos, col in sq_by_pos.items():
                for shared_edge, nbr in topo.cell_neighbors(pos):
                    nbr_col = sq_by_pos.get(nbr)
                    if nbr_col is not None and nbr_col != col:
                        sep_set.add(shared_edge)
            mandatory_sep_specs = tuple((e, *topo.edge_endpoints(e)) for e in sorted(sep_set))

        broken_edges = puzzle.broken_edges

        def prune_reason(p1: Coord, p2: Coord | None, line_map: dict[Coord, LineColor]) -> str | None:
            reach_p1 = _reachable_vertices_fast(p1, vertex_adj, line_map)
            if reach_p1.isdisjoint(exits):
                return "exit_unreachable"

            if sym.enabled:
                assert p2 is not None
                reach_p2 = _reachable_vertices_fast(p2, vertex_adj, line_map)
                if reach_p2.isdisjoint(exits):
                    return "exit_unreachable"
                reach_any = reach_p1 | reach_p2
            else:
                reach_p2 = None
                reach_any = reach_p1

            if not has_neg:
                # 1. Hexagon reachability pruning (exact when no negations exist).
                if has_hex:
                    for h, is_v, u, v in hex_specs:
                        if is_hexagon_collected(h, line_map):
                            continue
                        if h.pos in line_map:
                            return "hexagon"
                        if h.line_color == LineColor.LINE_A:
                            target_reach = reach_p1
                        elif h.line_color == LineColor.LINE_B:
                            target_reach = reach_p2 if reach_p2 is not None else set()
                        else:
                            target_reach = reach_any

                        if is_v:
                            if h.pos not in target_reach:
                                return "hexagon"
                        else:
                            if h.pos in broken_edges or u not in target_reach or v not in target_reach:
                                return "hexagon"

                # 2. Local triangle edge-count bound pruning.
                if has_tri:
                    for target_cnt, edges_info in tri_specs:
                        drawn = 0
                        potential = 0
                        for e, u, v in edges_info:
                            if e in line_map:
                                drawn += 1
                            elif e not in broken_edges and u in reach_any and v in reach_any:
                                potential += 1
                        if drawn > target_cnt or drawn + potential < target_cnt:
                            return "triangle"

                # 2b. Mandatory separation edge pruning (adjacent differently-colored squares).
                if mandatory_sep_specs:
                    for sep_e, u, v in mandatory_sep_specs:
                        if sep_e in line_map:
                            continue
                        if sep_e in broken_edges or u not in reach_any or v not in reach_any:
                            return "region"

            # 3. Incremental finalized-region validation (fast O(cells) guard skips ~85% of flood-fills).
            if has_cell_rules and any(
                c0 not in reach_any and c1 not in reach_any and c2 not in reach_any and c3 not in reach_any
                for c0, c1, c2, c3 in active_cell_corners
            ):
                regions = extract_regions(topo, line_map, puzzle.missing_cells)
                finalized_flags = [r.boundary_vertices.isdisjoint(reach_any) for r in regions]
                if any(finalized_flags):
                    if not has_neg:
                        for r, is_fin in zip(regions, finalized_flags):
                            if is_fin:
                                ents = region_entities(puzzle, r)
                                if not validate_region_entities(ents, r.cells, topo, line_map):
                                    return "region"
                    else:
                        uncollected = validate_hexagons(puzzle, line_map)
                        hex_touches_unfinalized: set[int] = set()
                        for r, is_fin in zip(regions, finalized_flags):
                            if not is_fin:
                                for hi in region_boundary_hex_indices(puzzle, r, topo, uncollected):
                                    hex_touches_unfinalized.add(hi)
                        for r, is_fin in zip(regions, finalized_flags):
                            if not is_fin:
                                continue
                            negs = region_negations(puzzle, r)
                            k = len(negs)
                            neg_cols = tuple(ng.color for ng in negs)
                            ents = region_entities(puzzle, r)
                            if k == 0:
                                if not validate_region_entities(ents, r.cells, topo, line_map):
                                    return "region"
                                continue
                            adj_h = region_boundary_hex_indices(puzzle, r, topo, uncollected)
                            if any(hi in hex_touches_unfinalized for hi in adj_h):
                                continue
                            other_neg_shares = False
                            for r2, is_fin2 in zip(regions, finalized_flags):
                                if r2 is r or not is_fin2:
                                    continue
                                if region_negation_count(puzzle, r2) == 0:
                                    continue
                                if set(adj_h).intersection(
                                    region_boundary_hex_indices(puzzle, r2, topo, uncollected)
                                ):
                                    other_neg_shares = True
                                    break
                            if other_neg_shares:
                                continue
                            max_h = min(k, len(adj_h))
                            if not any(
                                validate_region_with_negations(
                                    ents, k, hc, r.cells, topo, line_map, negation_colors=neg_cols
                                )
                                for hc in range(max_h + 1)
                            ):
                                return "region"

            return None

        def dfs(p1: Coord, p2: Coord | None, path: list[Coord], line_map: dict[Coord, LineColor]) -> bool:
            nonlocal nodes_visited, pruned_count
            if max_nodes is not None and nodes_visited >= max_nodes:
                return True
            nodes_visited += 1
            if record_trace and len(trace) < max_trace:
                trace.append(_make_trace_event("visit", "", path, line_map))

            at_exit = p1 in exits and (not sym.enabled or (p2 is not None and p2 in exits))
            if at_exit:
                regions = extract_regions(topo, line_map, puzzle.missing_cells)
                if validate_regions_global(puzzle, regions, topo, line_map):
                    solutions.append(tuple(path))
                    if record_trace and len(trace) < max_trace:
                        trace.append(_make_trace_event("solution", "", path, line_map))
                    if not find_all:
                        return True
                    if max_solutions is not None and len(solutions) >= max_solutions:
                        return True

            reason = prune_reason(p1, p2, line_map)
            if reason is not None:
                pruned_count += 1
                prune_reasons[reason] = prune_reasons.get(reason, 0) + 1
                if record_trace and len(trace) < max_trace:
                    trace.append(_make_trace_event("prune", reason, path, line_map))
                return False

            for d in DIRECTIONS:
                step = sym.try_step(p1, p2, d, puzzle.broken_edges, line_map)
                if step is None:
                    continue
                line_map[step.edge_1] = LineColor.LINE_A
                line_map[step.next_p1] = LineColor.LINE_A
                if sym.enabled:
                    assert step.edge_2 is not None and step.next_p2 is not None
                    line_map[step.edge_2] = LineColor.LINE_B
                    line_map[step.next_p2] = LineColor.LINE_B
                path.append(step.edge_1)
                path.append(step.next_p1)

                stop = dfs(step.next_p1, step.next_p2, path, line_map)

                path.pop()
                path.pop()
                del line_map[step.edge_1]
                del line_map[step.next_p1]
                if sym.enabled:
                    assert step.edge_2 is not None and step.next_p2 is not None
                    del line_map[step.edge_2]
                    del line_map[step.next_p2]

                if stop:
                    return True
            return False

        for start in sorted(puzzle.starts):
            init = sym.initial_state(start)
            if init is None:
                continue
            p1, p2 = init
            line_map: dict[Coord, LineColor] = {p1: LineColor.LINE_A}
            if p2 is not None:
                line_map[p2] = LineColor.LINE_B
            if dfs(p1, p2, [p1], line_map):
                break

        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        return SolveReport(
            solutions=solutions,
            elapsed_ms=elapsed_ms,
            nodes_visited=nodes_visited,
            pruned_count=pruned_count,
            prune_reasons=prune_reasons,
            trace=trace,
        )


def solve(
    puzzle: Puzzle,
    find_all: bool = False,
    max_solutions: int | None = None,
) -> list[SolutionPath]:
    """Convenience entry point using :class:`PrunedSolver`."""
    return PrunedSolver().solve(puzzle, find_all=find_all, max_solutions=max_solutions)
