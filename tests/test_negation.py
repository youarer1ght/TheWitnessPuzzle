"""Tests for the Negation (elimination) meta-validator."""

from witness_solver import (
    Hexagon,
    Negation,
    Polyomino,
    Puzzle,
    Square,
    Star,
    Triangle,
    validate_solution,
)


def _right_top_path() -> tuple[tuple[int, int], ...]:
    # On 2x2 grid: (0,4) -> (2,4) -> (4,4) -> (4,2) -> (4,0) (one single 2x2 region)
    return ((0, 4), (2, 4), (4, 4), (4, 2), (4, 0))


def test_negation_rejects_empty_wasted_mark():
    puzzle = Puzzle(
        width=2,
        height=2,
        starts=frozenset({(0, 4)}),
        exits=frozenset({(4, 0)}),
        negations=(Negation((1, 1)),),
    )
    assert not validate_solution(puzzle, _right_top_path())


def test_negation_rejects_wasted_mark_with_valid_square():
    puzzle = Puzzle(
        width=2,
        height=2,
        starts=frozenset({(0, 4)}),
        exits=frozenset({(4, 0)}),
        squares=(Square((1, 1), "black"),),
        negations=(Negation((3, 1)),),
    )
    assert not validate_solution(puzzle, _right_top_path())


def test_negation_cancels_square_conflict():
    puzzle = Puzzle(
        width=2,
        height=2,
        starts=frozenset({(0, 4)}),
        exits=frozenset({(4, 0)}),
        squares=(Square((1, 1), "black"), Square((3, 1), "white")),
        negations=(Negation((1, 3)),),
    )
    assert validate_solution(puzzle, _right_top_path())


def test_two_negations_cancel_each_other():
    puzzle = Puzzle(
        width=2,
        height=2,
        starts=frozenset({(0, 4)}),
        exits=frozenset({(4, 0)}),
        squares=(Square((1, 1), "black"),),
        negations=(Negation((3, 1)), Negation((1, 3))),
    )
    assert validate_solution(puzzle, _right_top_path())


def test_two_negations_with_single_conflict_is_invalid():
    puzzle = Puzzle(
        width=2,
        height=2,
        starts=frozenset({(0, 4)}),
        exits=frozenset({(4, 0)}),
        squares=(Square((1, 1), "black"), Square((3, 1), "white")),
        negations=(Negation((1, 3)), Negation((3, 3))),
    )
    assert not validate_solution(puzzle, _right_top_path())


def test_negation_cancels_star_mismatch():
    puzzle = Puzzle(
        width=2,
        height=2,
        starts=frozenset({(0, 4)}),
        exits=frozenset({(4, 0)}),
        stars=(Star((1, 1), "purple"),),
        negations=(Negation((3, 3)),),
    )
    assert validate_solution(puzzle, _right_top_path())


def test_negation_cancels_triangle_mismatch():
    # Cell (1,1) has 0 drawn edges along _right_top_path; triangle expects 2.
    puzzle = Puzzle(
        width=2,
        height=2,
        starts=frozenset({(0, 4)}),
        exits=frozenset({(4, 0)}),
        triangles=(Triangle((1, 1), 2),),
        negations=(Negation((3, 3)),),
    )
    assert validate_solution(puzzle, _right_top_path())


def test_negation_cancels_polyomino_mismatch():
    # Region has 4 cells; polyominoes are 2x2 (area 4) + 1x1 (area 1). Cancel 1x1 => valid!
    puzzle = Puzzle(
        width=2,
        height=2,
        starts=frozenset({(0, 4)}),
        exits=frozenset({(4, 0)}),
        polyominoes=(
            Polyomino((1, 1), ((0, 0), (1, 0), (0, 1), (1, 1))),
            Polyomino((3, 3), ((0, 0),)),
        ),
        negations=(Negation((1, 3)),),
    )
    assert validate_solution(puzzle, _right_top_path())


def test_negation_cancels_uncollected_boundary_hexagon():
    # Uncollected hex at (1, 0) borders cell (1, 1) which is inside the single region.
    puzzle = Puzzle(
        width=2,
        height=2,
        starts=frozenset({(0, 4)}),
        exits=frozenset({(4, 0)}),
        hexagons=(Hexagon((1, 0)),),
        negations=(Negation((1, 1)),),
    )
    assert validate_solution(puzzle, _right_top_path())

    # If the hexagon is NOT adjacent to the region containing the negation, invalid!
    split_path = ((0, 4), (0, 2), (2, 2), (4, 2), (4, 0))
    # Top region has (1,1) and (3,1); bottom region has (1,3) and (3,3).
    puzzle_far = Puzzle(
        width=2,
        height=2,
        starts=frozenset({(0, 4)}),
        exits=frozenset({(4, 0)}),
        hexagons=(Hexagon((1, 0)),),
        negations=(Negation((3, 3)),),
    )
    assert not validate_solution(puzzle_far, split_path)


def test_single_negation_cannot_cancel_hex_twice_across_regions():
    # Split 2x1 horizontally into two regions: left (1,1), right (3,1).
    # Uncollected hexagon (1,0) only touches left region.
    # Uncollected hexagon (3,0) only touches right region.
    # Shared uncollected vertex hexagon (2,0) touches both.
    puzzle = Puzzle(
        width=2,
        height=1,
        starts=frozenset({(0, 2)}),
        exits=frozenset({(4, 0)}),
        hexagons=(Hexagon((2, 0)), Hexagon((1, 0))),
        negations=(Negation((1, 1)), Negation((3, 1))),
    )
    path = ((0, 2), (2, 2), (2, 0), (4, 0))
    # (2,0) IS collected, (1,0) uncollected -> left uses 1 neg, right has 1 wasted neg -> INVALID!
    assert not validate_solution(puzzle, path)

    # Path avoiding (2,0): (0,2)->(2,2)->(4,2)->(4,0) => ONE region containing both negations
    # cancelling both (1,0) and (2,0) -> VALID!
    path_one_region = ((0, 2), (2, 2), (4, 2), (4, 0))
    assert validate_solution(puzzle, path_one_region)


def test_white_negation_pairs_with_white_star():
    # Iconic Quarry rule: a retained white negation that cancelled a failing symbol
    # still counts as a white symbol and pairs with a white star!
    puzzle_ok = Puzzle(
        width=2,
        height=2,
        starts=frozenset({(0, 4)}),
        exits=frozenset({(4, 0)}),
        stars=(Star((1, 1), "white"),),
        triangles=(Triangle((3, 1), 3),),  # fails along _right_top_path
        negations=(Negation((1, 3), color="white"),),
    )
    assert validate_solution(puzzle_ok, _right_top_path())

    # If there is ALSO a white square alongside white star + retained white negation => 3 white symbols => invalid
    # unless the negation cancels the white square (leaving star + negation = 2 white symbols, valid!)
    puzzle_sq = Puzzle(
        width=2,
        height=2,
        starts=frozenset({(0, 4)}),
        exits=frozenset({(4, 0)}),
        stars=(Star((1, 1), "white"),),
        squares=(Square((3, 1), "white"), Square((3, 3), "black")),
        negations=(Negation((1, 3), color="white"),),
    )
    # Negation cancels white square -> remaining {Star(white), Square(black)} + active Negation(white) = 2 white -> VALID!
    assert validate_solution(puzzle_sq, _right_top_path())

    # With 0 errors, a lone white negation + white star is still INVALID (negation cannot be unused)
    puzzle_unused = Puzzle(
        width=2,
        height=2,
        starts=frozenset({(0, 4)}),
        exits=frozenset({(4, 0)}),
        stars=(Star((1, 1), "white"),),
        negations=(Negation((1, 3), color="white"),),
    )
    assert not validate_solution(puzzle_unused, _right_top_path())
