"""End-to-end golden puzzles inspired by classic Witness regions + JSON round-trip."""

from witness_solver import (
    Hexagon,
    LineColor,
    Negation,
    Polyomino,
    Puzzle,
    Square,
    Star,
    SymmetryType,
    Triangle,
    solve,
    validate_solution,
)


def test_symmetry_island_colored_dots():
    # 4x4 grid with horizontal symmetry, colored dots, and a segregation requirement
    puzzle = Puzzle(
        width=4,
        height=4,
        symmetry=SymmetryType.HORIZONTAL,
        starts=frozenset({(0, 8)}),
        exits=frozenset({(0, 0), (8, 0)}),
        hexagons=(
            Hexagon((1, 6), LineColor.LINE_A),
            Hexagon((7, 6), LineColor.LINE_B),
            Hexagon((2, 3), LineColor.LINE_A),
            Hexagon((6, 3), LineColor.LINE_B),
            Hexagon((1, 0), LineColor.LINE_A),
        ),
        squares=(
            Square((1, 1), "black"),
            Square((7, 1), "white"),
        ),
    )
    sols = solve(puzzle, find_all=False)
    assert len(sols) == 1
    assert validate_solution(puzzle, sols[0])


def test_swamp_hollow_polyomino():
    # 3x3 grid: carve out a 2x2 hollow-subtracted L-tromino region
    puzzle = Puzzle(
        width=3,
        height=3,
        starts=frozenset({(0, 6)}),
        exits=frozenset({(6, 0)}),
        polyominoes=(
            Polyomino((1, 5), ((0, 0), (1, 0), (0, 1), (1, 1)), rotatable=False, negative=False),
            Polyomino((3, 3), ((0, 0),), rotatable=False, negative=True),
        ),
        squares=(Square((1, 3), "white"), Square((5, 1), "black")),
    )
    sols = solve(puzzle, find_all=False)
    assert len(sols) == 1
    assert validate_solution(puzzle, sols[0])


def test_quarry_negation_with_squares_and_stars():
    # 3x3 puzzle where a negation resolves an unavoidable conflict
    puzzle = Puzzle(
        width=3,
        height=3,
        starts=frozenset({(0, 6)}),
        exits=frozenset({(6, 0)}),
        squares=(
            Square((1, 1), "black"),
            Square((3, 1), "white"),
            Square((5, 1), "black"),
        ),
        stars=(
            Star((1, 5), "purple"),
            Star((3, 5), "purple"),
        ),
        negations=(Negation((3, 3)),),
        hexagons=(Hexagon((0, 3)),),
    )
    sols = solve(puzzle, find_all=False)
    assert len(sols) == 1
    assert validate_solution(puzzle, sols[0])


def test_mountain_mixed_rules():
    # 4x4 puzzle mixing triangles, stars, squares, hexagons, and broken edges
    puzzle = Puzzle(
        width=4,
        height=4,
        starts=frozenset({(0, 8)}),
        exits=frozenset({(8, 0)}),
        broken_edges=frozenset({(1, 4), (5, 2)}),
        hexagons=(Hexagon((2, 5)), Hexagon((6, 3))),
        triangles=(Triangle((3, 5), 2), Triangle((5, 5), 3)),
        squares=(Square((1, 1), "white"), Square((7, 7), "black")),
        stars=(Star((3, 1), "cyan"), Star((5, 1), "cyan")),
    )
    sols = solve(puzzle, find_all=False)
    assert len(sols) == 1
    assert validate_solution(puzzle, sols[0])


def test_pillar_wrap_around_puzzle():
    # 4x3 pillar with PILLAR_PARALLEL symmetry
    puzzle = Puzzle(
        width=4,
        height=3,
        pillar=True,
        symmetry=SymmetryType.PILLAR_PARALLEL,
        starts=frozenset({(0, 6)}),
        exits=frozenset({(0, 0), (4, 0)}),
        hexagons=(
            Hexagon((7, 4), LineColor.LINE_A),
            Hexagon((3, 4), LineColor.LINE_B),
        ),
        squares=(
            Square((1, 1), "black"),
            Square((5, 1), "white"),
        ),
    )
    sols = solve(puzzle, find_all=False)
    assert len(sols) == 1
    assert validate_solution(puzzle, sols[0])


def test_json_round_trip():
    puzzle = Puzzle(
        width=3,
        height=2,
        pillar=False,
        symmetry=SymmetryType.ROTATIONAL,
        starts=frozenset({(0, 4)}),
        exits=frozenset({(0, 0), (6, 4)}),
        broken_edges=frozenset({(2, 1)}),
        hexagons=(Hexagon((1, 2), LineColor.LINE_A),),
        squares=(Square((1, 1), "black"),),
        stars=(Star((3, 1), "yellow"),),
        triangles=(Triangle((5, 1), 2),),
        polyominoes=(
            Polyomino((1, 3), ((0, 0), (1, 0), (0, 1)), color="yellow", rotatable=True, negative=False),
        ),
        negations=(Negation((3, 3)),),
    )
    raw = puzzle.to_json()
    restored = Puzzle.from_json(raw)
    assert restored == puzzle
