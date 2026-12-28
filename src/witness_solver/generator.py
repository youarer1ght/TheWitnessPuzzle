"""Procedural puzzle generator using reverse path construction and uniqueness pruning."""

from __future__ import annotations

import random
import time
from dataclasses import dataclass

from .grid import DIRECTIONS, GridTopology
from .regions import Region, extract_regions
from .schema import (
    Coord,
    Hexagon,
    LineColor,
    Negation,
    Polyomino,
    Puzzle,
    SolutionPath,
    Square,
    Star,
    SymmetryType,
    Triangle,
    normalize_shape,
)
from .solver import PrunedSolver
from .symmetry import SymmetryMapper, trace_path
from .validators import validate_solution

ALL_ELEMENTS: tuple[str, ...] = (
    "broken",
    "hexagon",
    "square",
    "star",
    "triangle",
    "polyomino",
    "negation",
)


@dataclass(frozen=True)
class GenerateConfig:
    """Configuration for procedural puzzle generation."""

    width: int = 3
    height: int = 3
    pillar: bool = False
    symmetry: SymmetryType = SymmetryType.NONE
    enabled_elements: tuple[str, ...] = ("hexagon", "square", "triangle")
    difficulty: str = "medium"  # "easy" | "medium" | "hard"
    seed: int | None = None


@dataclass(frozen=True)
class GeneratedPuzzle:
    """Result returned by :func:`generate_puzzle`."""

    puzzle: Puzzle
    secret_path: SolutionPath
    solution_count: int
    attempts: int
    elapsed_ms: float


def _default_starts_exits(
    width: int,
    height: int,
    pillar: bool,
    symmetry: SymmetryType,
) -> tuple[frozenset[Coord], frozenset[Coord]]:
    w2 = 2 * width
    h2 = 2 * height
    start = (0, h2)
    if symmetry == SymmetryType.HORIZONTAL:
        exits = frozenset({(0, 0), (w2 if not pillar else 0, 0)})
    elif symmetry == SymmetryType.VERTICAL:
        exits = frozenset({(w2 if not pillar else width, 0), (w2 if not pillar else width, h2)})
    elif symmetry == SymmetryType.ROTATIONAL:
        exits = frozenset({(w2 if not pillar else width, h2), (0, 0)})
    elif symmetry == SymmetryType.PILLAR_PARALLEL:
        exits = frozenset({(0, 0), (width % w2, 0)})
    else:
        exits = frozenset({(0 if pillar else w2, 0)})
    return frozenset({start}), exits


def _random_secret_path(
    topo: GridTopology,
    sym: SymmetryMapper,
    starts: frozenset[Coord],
    exits: frozenset[Coord],
    rng: random.Random,
    min_len: int,
    max_nodes: int = 4000,
) -> tuple[SolutionPath, dict[Coord, LineColor]] | None:
    """Generate a valid winding path respecting topology and symmetry."""
    start = next(iter(sorted(starts)))
    init = sym.initial_state(start)
    if init is None:
        return None
    p1_0, p2_0 = init

    visited_steps = 0
    best_path: SolutionPath | None = None
    best_map: dict[Coord, LineColor] | None = None

    def dfs(
        p1: Coord,
        p2: Coord | None,
        path: list[Coord],
        line_map: dict[Coord, LineColor],
    ) -> bool:
        nonlocal visited_steps, best_path, best_map
        visited_steps += 1
        if visited_steps > max_nodes:
            return True

        at_exit = p1 in exits and (not sym.enabled or (p2 is not None and p2 in exits))
        step_count = (len(path) - 1) // 2
        if at_exit:
            if best_path is None or step_count > (len(best_path) - 1) // 2:
                best_path = tuple(path)
                best_map = dict(line_map)
            if step_count >= min_len and rng.random() < 0.45:
                return True
            return False

        dirs = list(DIRECTIONS)
        rng.shuffle(dirs)
        for d in dirs:
            step = sym.try_step(p1, p2, d, frozenset(), line_map)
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

    lm: dict[Coord, LineColor] = {p1_0: LineColor.LINE_A}
    if p2_0 is not None:
        lm[p2_0] = LineColor.LINE_B
    dfs(p1_0, p2_0, [p1_0], lm)

    if best_path is None or best_map is None:
        return None
    return best_path, best_map


def _partition_region_into_polyominoes(
    region: Region,
    topo: GridTopology,
    rng: random.Random,
    max_pieces: int = 2,
) -> list[tuple[Coord, ...]] | None:
    """Partition ``region.cells`` into 1..``max_pieces`` connected logical polyomino shapes."""
    logical = [topo.cell_to_logical(c) for c in region.cells]
    if not (2 <= len(logical) <= 6):
        return None
    # On pillars avoid wrapping ambiguity during simple generation
    if topo.pillar:
        xs = {x for x, _ in logical}
        if 0 in xs and (topo.width - 1) in xs:
            return None

    cell_set = set(logical)
    if max_pieces == 1 or len(logical) <= 3 or rng.random() < 0.45:
        return [normalize_shape(logical)]

    # Split into 2 connected pieces by growing one seed of size floor..ceil
    target_size = rng.randint(1, len(logical) - 1)
    for _ in range(12):
        seed = rng.choice(logical)
        part_a = {seed}
        frontier = [seed]
        while len(part_a) < target_size and frontier:
            cur = rng.choice(frontier)
            nbrs = [
                (cur[0] + dx, cur[1] + dy)
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))
                if (cur[0] + dx, cur[1] + dy) in cell_set and (cur[0] + dx, cur[1] + dy) not in part_a
            ]
            if not nbrs:
                frontier.remove(cur)
                continue
            nxt = rng.choice(nbrs)
            part_a.add(nxt)
            frontier.append(nxt)
        if len(part_a) != target_size:
            continue
        part_b = cell_set - part_a
        if _is_connected_logical(part_b):
            return [normalize_shape(list(part_a)), normalize_shape(list(part_b))]
    return [normalize_shape(logical)]


def _is_connected_logical(cells: set[Coord]) -> bool:
    if not cells:
        return False
    start = next(iter(cells))
    seen = {start}
    stack = [start]
    while stack:
        x, y = stack.pop()
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            n = (x + dx, y + dy)
            if n in cells and n not in seen:
                seen.add(n)
                stack.append(n)
    return len(seen) == len(cells)


def _count_solutions(puzzle: Puzzle, cap: int = 8, max_nodes: int = 2500) -> int:
    return len(PrunedSolver().solve(puzzle, find_all=True, max_solutions=cap, max_nodes=max_nodes))


def _prune_redundant(
    puzzle: Puzzle,
    secret_path: SolutionPath,
    target_max: int,
    rng: random.Random,
    deadline: float,
    node_budget: int,
) -> tuple[Puzzle, int]:
    """Randomly remove redundant clues while keeping solution_count <= ``target_max``."""
    cur = puzzle
    cur_count = _count_solutions(cur, cap=target_max + 2, max_nodes=node_budget)
    if cur_count == 0:
        return puzzle, 1

    max_passes = 6 if (cur.width * cur.height) <= 12 else 4
    consecutive_misses = 0
    for _ in range(max_passes):
        if time.perf_counter() >= deadline or consecutive_misses >= 2:
            break
        candidates: list[Puzzle] = []
        # Try removing individual hexagons, squares, triangles, or broken edges
        if len(cur.hexagons) > 1:
            idx = rng.randrange(len(cur.hexagons))
            h = cur.hexagons[:idx] + cur.hexagons[idx + 1 :]
            candidates.append(
                Puzzle(
                    width=cur.width, height=cur.height, pillar=cur.pillar, symmetry=cur.symmetry,
                    starts=cur.starts, exits=cur.exits, broken_edges=cur.broken_edges,
                    missing_cells=cur.missing_cells,
                    hexagons=h, squares=cur.squares, stars=cur.stars, triangles=cur.triangles,
                    polyominoes=cur.polyominoes, negations=cur.negations,
                )
            )
        if len(cur.squares) > 2:
            idx = rng.randrange(len(cur.squares))
            sq = cur.squares[:idx] + cur.squares[idx + 1 :]
            candidates.append(
                Puzzle(
                    width=cur.width, height=cur.height, pillar=cur.pillar, symmetry=cur.symmetry,
                    starts=cur.starts, exits=cur.exits, broken_edges=cur.broken_edges,
                    missing_cells=cur.missing_cells,
                    hexagons=cur.hexagons, squares=sq, stars=cur.stars, triangles=cur.triangles,
                    polyominoes=cur.polyominoes, negations=cur.negations,
                )
            )
        if len(cur.triangles) > 1:
            idx = rng.randrange(len(cur.triangles))
            tr = cur.triangles[:idx] + cur.triangles[idx + 1 :]
            candidates.append(
                Puzzle(
                    width=cur.width, height=cur.height, pillar=cur.pillar, symmetry=cur.symmetry,
                    starts=cur.starts, exits=cur.exits, broken_edges=cur.broken_edges,
                    missing_cells=cur.missing_cells,
                    hexagons=cur.hexagons, squares=cur.squares, stars=cur.stars, triangles=tr,
                    polyominoes=cur.polyominoes, negations=cur.negations,
                )
            )
        if cur.broken_edges:
            edge = rng.choice(sorted(cur.broken_edges))
            br = cur.broken_edges - {edge}
            candidates.append(
                Puzzle(
                    width=cur.width, height=cur.height, pillar=cur.pillar, symmetry=cur.symmetry,
                    starts=cur.starts, exits=cur.exits, broken_edges=br,
                    missing_cells=cur.missing_cells,
                    hexagons=cur.hexagons, squares=cur.squares, stars=cur.stars, triangles=cur.triangles,
                    polyominoes=cur.polyominoes, negations=cur.negations,
                )
            )
        if not candidates:
            break
        rng.shuffle(candidates)
        removed_one = False
        for cand in candidates[:2]:
            if time.perf_counter() >= deadline:
                break
            if not validate_solution(cand, secret_path):
                continue
            cnt = _count_solutions(cand, cap=target_max + 1, max_nodes=node_budget)
            if 1 <= cnt <= target_max:
                cur = cand
                cur_count = cnt
                removed_one = True
                break
        if removed_one:
            consecutive_misses = 0
        else:
            consecutive_misses += 1
    return cur, cur_count


def generate_puzzle(config: GenerateConfig) -> GeneratedPuzzle:
    """Generate a guaranteed-solvable Witness puzzle with optional difficulty filtering."""
    t0 = time.perf_counter()
    rng = random.Random(config.seed)
    enabled = set(e.lower() for e in config.enabled_elements)
    if not enabled:
        enabled = {"hexagon", "square"}

    # Validate pillar_parallel width constraint automatically
    sym_type = config.symmetry
    pillar = config.pillar
    if sym_type == SymmetryType.PILLAR_PARALLEL:
        pillar = True
        if config.width % 2 != 0:
            raise ValueError("PILLAR_PARALLEL symmetry requires an even board width.")

    topo = GridTopology(width=config.width, height=config.height, pillar=pillar)
    sym = SymmetryMapper(topo, sym_type)
    starts, exits = _default_starts_exits(config.width, config.height, pillar, sym_type)

    target_max = {"easy": 8, "medium": 4, "hard": 2}.get(config.difficulty.lower(), 4)
    area = config.width * config.height
    min_path_len = max(config.width + config.height, int(area * 0.65))
    if sym.enabled:
        min_path_len = max(config.height + 1, min_path_len // 2)

    node_budget = 1600 if area <= 12 else (900 if area <= 20 else 500)
    max_attempts = 16 if area <= 12 else 8
    deadline = t0 + 0.6  # Target sub-second generation even on 4x4..6x6 boards
    best_result: GeneratedPuzzle | None = None

    for attempt in range(1, max_attempts + 1):
        if best_result is not None and time.perf_counter() >= deadline:
            break
        res = _random_secret_path(topo, sym, starts, exits, rng, min_len=min_path_len)
        if res is None:
            continue
        secret_path, line_map = res
        regions = extract_regions(topo, line_map)

        used_cells: set[Coord] = set()
        broken_edges: set[Coord] = set()
        hexagons: list[Hexagon] = []
        squares: list[Square] = []
        stars: list[Star] = []
        triangles: list[Triangle] = []
        polyominoes: list[Polyomino] = []
        negations: list[Negation] = []

        # 1. Broken edges (unused edges not in line_map)
        if "broken" in enabled:
            all_edges = [
                (x, y)
                for y in range(topo.grid_h)
                for x in range(topo.grid_w)
                if (x + y) % 2 == 1 and (x, y) not in line_map
            ]
            if all_edges:
                max_br = max(3, area // 4)
                k = rng.randint(1, min(max_br, len(all_edges)))
                broken_edges.update(rng.sample(all_edges, k=k))

        # 2. Hexagons (along drawn line; scale count with board size)
        if "hexagon" in enabled:
            drawn_edges = [
                pos for pos in line_map
                if topo.is_edge(pos)
            ]
            if drawn_edges:
                max_hx = max(2, (config.width + config.height) // 2 + (1 if config.difficulty != "easy" else 0))
                k = rng.randint(min(2, len(drawn_edges)), min(max_hx, len(drawn_edges)))
                for pos in rng.sample(drawn_edges, k=k):
                    lc = LineColor.ANY
                    if sym.enabled and rng.random() < 0.7:
                        lc = line_map[pos]
                    hexagons.append(Hexagon(pos, lc))

        # 3. Polyominoes (pick 1 region of size 2..5)
        if "polyomino" in enabled:
            poly_regs = [r for r in regions if 2 <= len(r.cells) <= 5]
            rng.shuffle(poly_regs)
            for r in poly_regs[:1]:
                shapes = _partition_region_into_polyominoes(r, topo, rng, max_pieces=2)
                if not shapes:
                    continue
                avail = [c for c in r.cells if c not in used_cells]
                if len(avail) < len(shapes):
                    continue
                rng.shuffle(avail)
                for sh, pos in zip(shapes, avail):
                    polyominoes.append(
                        Polyomino(pos, sh, color="yellow", rotatable=rng.random() < 0.35, negative=False)
                    )
                    used_cells.add(pos)

        # 4. Squares (distinct colors across distinct regions)
        if "square" in enabled:
            palette = ["black", "white", "green"] if len(regions) >= 3 else ["black", "white"]
            shuffled_regs = list(regions)
            rng.shuffle(shuffled_regs)
            for idx, r in enumerate(shuffled_regs):
                avail = [c for c in r.cells if c not in used_cells]
                if not avail:
                    continue
                color = palette[idx % len(palette)]
                take = 1 if len(avail) == 1 else rng.randint(1, min(2, len(avail)))
                for pos in rng.sample(avail, k=take):
                    squares.append(Square(pos, color))
                    used_cells.add(pos)

        # 5. Stars (pairs of same color inside a region)
        if "star" in enabled:
            star_colors = ["purple", "cyan", "red"]
            shuffled_regs = list(regions)
            rng.shuffle(shuffled_regs)
            placed_star = False
            for r in shuffled_regs:
                avail = [c for c in r.cells if c not in used_cells]
                if len(avail) >= 2:
                    col = rng.choice(star_colors)
                    for pos in rng.sample(avail, k=2):
                        stars.append(Star(pos, col))
                        used_cells.add(pos)
                    placed_star = True
                    break
            if not placed_star and squares:
                # Fallback: pair with a free cell using an existing square's color in the same region
                for r in shuffled_regs:
                    avail = [c for c in r.cells if c not in used_cells]
                    same_reg_sq = [sq for sq in squares if sq.pos in r.cells]
                    if avail and len(same_reg_sq) == 1:
                        pos = rng.choice(avail)
                        stars.append(Star(pos, same_reg_sq[0].color))
                        used_cells.add(pos)
                        break

        # 6. Triangles (cells touching 1..3 drawn edges)
        if "triangle" in enabled:
            tri_candidates: list[tuple[Coord, int]] = []
            for cell in topo.all_cells():
                if cell in used_cells:
                    continue
                cnt = sum(1 for e in topo.cell_edges(cell) if e in line_map)
                if 1 <= cnt <= 3:
                    tri_candidates.append((cell, cnt))
            if tri_candidates:
                max_tr = max(2, area // 4 + (1 if config.difficulty != "easy" else 0))
                k = rng.randint(1, min(max_tr, len(tri_candidates)))
                for pos, cnt in rng.sample(tri_candidates, k=k):
                    triangles.append(Triangle(pos, cnt))
                    used_cells.add(pos)

        # 7. Negation (inject 1 controlled conflict + 1 negation in a region with >= 2 free cells)
        if "negation" in enabled:
            for r in regions:
                avail = [c for c in r.cells if c not in used_cells]
                if len(avail) < 2:
                    continue
                neg_pos, conflict_pos = rng.sample(avail, k=2)
                # Inject a deliberately wrong triangle so negation cancels it cleanly
                drawn = sum(1 for e in topo.cell_edges(conflict_pos) if e in line_map)
                wrong_cnt = 1 if drawn != 1 else 2
                triangles.append(Triangle(conflict_pos, wrong_cnt))
                negations.append(Negation(neg_pos))
                used_cells.add(neg_pos)
                used_cells.add(conflict_pos)
                break

        puzzle = Puzzle(
            width=config.width,
            height=config.height,
            pillar=pillar,
            symmetry=sym_type,
            starts=starts,
            exits=exits,
            broken_edges=frozenset(broken_edges),
            hexagons=tuple(hexagons),
            squares=tuple(squares),
            stars=tuple(stars),
            triangles=tuple(triangles),
            polyominoes=tuple(polyominoes),
            negations=tuple(negations),
        )

        if not validate_solution(puzzle, secret_path):
            continue

        # Secret path guarantees >= 1 valid solution; bounded count estimates solution space quickly.
        sol_count = max(1, _count_solutions(puzzle, cap=target_max + 2, max_nodes=node_budget))

        if config.difficulty in ("medium", "hard") and time.perf_counter() < deadline:
            puzzle, sol_count = _prune_redundant(
                puzzle, secret_path, target_max, rng, deadline=deadline, node_budget=node_budget
            )
            sol_count = max(1, sol_count)

        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        candidate = GeneratedPuzzle(
            puzzle=puzzle,
            secret_path=secret_path,
            solution_count=sol_count,
            attempts=attempt,
            elapsed_ms=elapsed_ms,
        )

        if best_result is None or sol_count < best_result.solution_count:
            best_result = candidate

        if 1 <= sol_count <= target_max:
            return candidate

    if best_result is None:
        raise RuntimeError("Could not generate a valid puzzle for the requested configuration.")
    return GeneratedPuzzle(
        puzzle=best_result.puzzle,
        secret_path=best_result.secret_path,
        solution_count=best_result.solution_count,
        attempts=max_attempts,
        elapsed_ms=(time.perf_counter() - t0) * 1000.0,
    )
