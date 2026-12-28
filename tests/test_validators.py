"""Unit tests for hexagons, squares, stars, triangles, and broken edges."""

from witness_solver import (
    Hexagon,
    LineColor,
    Polyomino,
    Puzzle,
    Square,
    Star,
    SymmetryType,
    Triangle,
    validate_solution,
)


def test_colored_hexagon_symmetry():
    puzzle = Puzzle(
        width=2,
        height=2,
        symmetry=SymmetryType.HORIZONTAL,
        starts=frozenset({(0, 4)}),
        exits=frozenset({(0, 0), (4, 0)}),
        hexagons=(
            Hexagon((0, 1), LineColor.LINE_A),
            Hexagon((4, 1), LineColor.LINE_B),
            Hexagon((0, 3), LineColor.ANY),
        ),
    )
    assert validate_solution(puzzle, ((0, 4), (0, 2), (0, 0)))

    # Swapped colors must fail
    wrong = Puzzle(
        width=2,
        height=2,
        symmetry=SymmetryType.HORIZONTAL,
        starts=frozenset({(0, 4)}),
        exits=frozenset({(0, 0), (4, 0)}),
        hexagons=(Hexagon((0, 1), LineColor.LINE_B),),
    )
    assert not validate_solution(wrong, ((0, 4), (0, 2), (0, 0)))


def test_broken_edge_does_not_split_region():
    puzzle = Puzzle(
        width=2,
        height=1,
        starts=frozenset({(0, 2)}),
        exits=frozenset({(4, 0)}),
        broken_edges=frozenset({(2, 1)}),
        squares=(Square((1, 1), "black"), Square((3, 1), "white")),
    )
    # Path stays on bottom & right; broken edge between cells does NOT separate them!
    assert not validate_solution(puzzle, ((0, 2), (2, 2), (4, 2), (4, 0)))


def test_star_pairs_with_other_same_color_entities():
    path = ((0, 4), (2, 4), (4, 4), (4, 2), (4, 0))

    # Star pairs with same-color square -> valid
    p_ok = Puzzle(
        width=2,
        height=2,
        starts=frozenset({(0, 4)}),
        exits=frozenset({(4, 0)}),
        stars=(Star((1, 1), "yellow"),),
        squares=(Square((3, 1), "yellow"),),
    )
    assert validate_solution(p_ok, path)

    # Star with 2 same-color squares (count 3) -> invalid
    p_three = Puzzle(
        width=2,
        height=2,
        starts=frozenset({(0, 4)}),
        exits=frozenset({(4, 0)}),
        stars=(Star((1, 1), "yellow"),),
        squares=(Square((3, 1), "yellow"), Square((1, 3), "yellow")),
    )
    assert not validate_solution(p_three, path)

    # Star pairs with same-color polyomino (2x2 filling region) -> valid
    p_poly = Puzzle(
        width=2,
        height=2,
        starts=frozenset({(0, 4)}),
        exits=frozenset({(4, 0)}),
        stars=(Star((1, 1), "yellow"),),
        polyominoes=(Polyomino((3, 3), ((0, 0), (1, 0), (0, 1), (1, 1)), color="yellow"),),
    )
    assert validate_solution(p_poly, path)

    # Different-color square doesn't affect yellow star
    p_mixed = Puzzle(
        width=2,
        height=2,
        starts=frozenset({(0, 4)}),
        exits=frozenset({(4, 0)}),
        stars=(Star((1, 1), "yellow"), Star((3, 1), "yellow")),
        squares=(Square((1, 3), "black"), Square((3, 3), "black")),
    )
    assert validate_solution(p_mixed, path)


def test_triangles_exact_edge_count():
    puzzle = Puzzle(
        width=2,
        height=2,
        starts=frozenset({(0, 4)}),
        exits=frozenset({(4, 0)}),
        triangles=(
            Triangle((1, 3), 2),  # bottom-left cell touches 2 edges on (0,4)->(2,4)->(4,4)->(4,2)->(4,0)? No, only (1,4).
        ),
    )
    # Path tracing bottom-left L: (0,4)->(0,2)->(2,2)->(2,0)->(4,0) gives cell (1,3) edges: left (0,3) + top (1,2) = 2!
    assert validate_solution(puzzle, ((0, 4), (0, 2), (2, 2), (2, 0), (4, 0)))
    assert not validate_solution(puzzle, ((0, 4), (2, 4), (4, 4), (4, 2), (4, 0)))


def test_missing_cells_excluded_from_region_area():
    # 2x2 grid with top-right cell (3, 1) cut out -> remaining L-shape has area 3!
    # A 3-cell L-tromino must pass on the single unsplit region!
    path = ((0, 4), (2, 4), (4, 4), (4, 2), (4, 0))
    l_tromino = Polyomino((1, 1), ((0, 0), (0, 1), (1, 1)), rotatable=False)
    puzzle = Puzzle(
        width=2,
        height=2,
        starts=frozenset({(0, 4)}),
        exits=frozenset({(4, 0)}),
        missing_cells=frozenset({(3, 1)}),
        polyominoes=(l_tromino,),
    )
    assert validate_solution(puzzle, path)

    # Without missing_cells, the region has 4 cells so the 3-cell L-tromino must fail
    puzzle_full = Puzzle(
        width=2,
        height=2,
        starts=frozenset({(0, 4)}),
        exits=frozenset({(4, 0)}),
        polyominoes=(l_tromino,),
    )
    assert not validate_solution(puzzle_full, path)
