"""Differential fuzzing: assert PrunedSolver == NaiveSolver on 180+ random puzzles."""

from __future__ import annotations

import random

from witness_solver import (
    Hexagon,
    LineColor,
    NaiveSolver,
    Negation,
    Polyomino,
    PrunedSolver,
    Puzzle,
    Square,
    Star,
    SymmetryType,
    Triangle,
    validate_solution,
)

SHAPES = (
    ((0, 0),),
    ((0, 0), (1, 0)),
    ((0, 0), (0, 1)),
    ((0, 0), (1, 0), (0, 1)),
)


def _random_puzzle(rng: random.Random, idx: int) -> Puzzle:
    # Choose board size: mostly 2x2 and 3x2, plus a few 3x3 with symmetry/broken edges
    mode = idx % 6
    pillar = False
    sym = SymmetryType.NONE

    if mode in (0, 1, 2):
        w, h = 2, 2
    elif mode == 3:
        w, h = 3, 2
    elif mode == 4:
        w, h = 2, 2
        sym = rng.choice([SymmetryType.HORIZONTAL, SymmetryType.VERTICAL, SymmetryType.ROTATIONAL])
    else:
        w, h = 2, 2
        pillar = True
        if rng.random() < 0.5:
            sym = SymmetryType.PILLAR_PARALLEL

    grid_w = 2 * w if pillar else 2 * w + 1
    grid_h = 2 * h + 1

    starts = frozenset({(0, 2 * h)})
    if sym == SymmetryType.HORIZONTAL:
        exits = frozenset({(0, 0), (2 * w, 0)})
    elif sym == SymmetryType.VERTICAL:
        exits = frozenset({(2 * w, 0), (2 * w, 2 * h)})
    elif sym == SymmetryType.ROTATIONAL:
        exits = frozenset({(2 * w, 2 * h), (0, 0)})
    elif sym == SymmetryType.PILLAR_PARALLEL:
        exits = frozenset({(0, 0), ((0 + w) % (2 * w), 0)})
    else:
        exits = frozenset({(0 if pillar else 2 * w, 0)})

    all_edges = [
        (x, y)
        for y in range(grid_h)
        for x in range(grid_w)
        if (x + y) % 2 == 1
    ]
    all_vertices = [
        (x, y)
        for y in range(0, grid_h, 2)
        for x in range(0, grid_w, 2)
        if (x, y) not in starts and (x, y) not in exits
    ]
    all_cells = [
        (x, y)
        for y in range(1, grid_h, 2)
        for x in range(1, grid_w, 2)
    ]

    broken = frozenset(rng.sample(all_edges, k=rng.randint(0, 2)))

    hexagons = []
    if rng.random() < 0.7:
        pool = list(set(all_edges) - set(broken)) + all_vertices
        for pos in rng.sample(pool, k=min(len(pool), rng.randint(1, 2))):
            if sym != SymmetryType.NONE:
                lc = rng.choice([LineColor.ANY, LineColor.LINE_A, LineColor.LINE_B])
            else:
                lc = LineColor.ANY
            hexagons.append(Hexagon(pos, lc))

    rng.shuffle(all_cells)
    cursor = 0

    def take_cell() -> tuple[int, int] | None:
        nonlocal cursor
        if cursor >= len(all_cells):
            return None
        c = all_cells[cursor]
        cursor += 1
        return c

    squares = []
    if rng.random() < 0.65:
        for _ in range(rng.randint(1, 2)):
            c = take_cell()
            if c is not None:
                squares.append(Square(c, rng.choice(["black", "white"])))

    stars = []
    if rng.random() < 0.45:
        for _ in range(rng.randint(1, 2)):
            c = take_cell()
            if c is not None:
                stars.append(Star(c, rng.choice(["yellow", "black", "white"])))

    triangles = []
    if rng.random() < 0.55:
        c = take_cell()
        if c is not None:
            triangles.append(Triangle(c, rng.randint(1, 3)))

    polyominoes = []
    if rng.random() < 0.35:
        c = take_cell()
        if c is not None:
            polyominoes.append(
                Polyomino(
                    c,
                    rng.choice(SHAPES),
                    color="yellow",
                    rotatable=rng.random() < 0.5,
                    negative=rng.random() < 0.25,
                )
            )

    negations = []
    if rng.random() < 0.4:
        for _ in range(rng.randint(1, 2)):
            c = take_cell()
            if c is not None:
                negations.append(Negation(c))

    missing_cells = set()
    if rng.random() < 0.25:
        c = take_cell()
        if c is not None:
            missing_cells.add(c)

    return Puzzle(
        width=w,
        height=h,
        pillar=pillar,
        symmetry=sym,
        starts=starts,
        exits=exits,
        broken_edges=broken,
        missing_cells=frozenset(missing_cells),
        hexagons=tuple(hexagons),
        squares=tuple(squares),
        stars=tuple(stars),
        triangles=tuple(triangles),
        polyominoes=tuple(polyominoes),
        negations=tuple(negations),
    )


def test_differential_fuzz_pruned_equals_naive():
    rng = random.Random(20261228)
    naive = NaiveSolver()
    pruned = PrunedSolver()

    solvable_count = 0
    negation_count = 0

    for i in range(180):
        puzzle = _random_puzzle(rng, i)
        if puzzle.has_negations:
            negation_count += 1

        naive_sols = naive.solve(puzzle, find_all=True)
        pruned_sols = pruned.solve(puzzle, find_all=True)

        assert set(pruned_sols) == set(naive_sols), (
            f"Mismatch on puzzle #{i}:\n{puzzle.to_json()}\n"
            f"naive={len(naive_sols)}, pruned={len(pruned_sols)}\n"
            f"missing={set(naive_sols) - set(pruned_sols)}\n"
            f"extra={set(pruned_sols) - set(naive_sols)}"
        )

        # Every returned solution must also pass standalone validation
        for sol in pruned_sols:
            assert validate_solution(puzzle, sol)

        if pruned_sols:
            solvable_count += 1

    assert solvable_count > 30, f"Expected diverse solvable puzzles, got {solvable_count}"
    assert negation_count > 40, f"Expected many negation puzzles, got {negation_count}"
