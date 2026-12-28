"""Tests for Layer 1 (unified half-integer grid & pillar topology) and Layer 2 (symmetry)."""

import pytest

from witness_solver import (
    GridTopology,
    Hexagon,
    LineColor,
    Puzzle,
    SymmetryMapper,
    SymmetryType,
    solve,
    trace_path,
    validate_solution,
)


def test_grid_dimensions_and_wrap():
    flat = GridTopology(width=3, height=2, pillar=False)
    assert (flat.grid_w, flat.grid_h) == (7, 5)
    assert flat.in_bounds(6, 4)
    assert not flat.in_bounds(7, 4)
    assert not flat.in_bounds(-1, 0)

    pillar = GridTopology(width=3, height=2, pillar=True)
    assert (pillar.grid_w, pillar.grid_h) == (6, 5)
    assert pillar.wrap_x(6) == 0
    assert pillar.wrap_x(-1) == 5
    assert pillar.in_bounds(7, 2)
    assert not pillar.in_bounds(0, 5)


def test_pillar_step_vertex_wrap():
    pillar = GridTopology(width=3, height=2, pillar=True)
    edge, nv = pillar.step_vertex((0, 2), (-2, 0))
    assert edge == (5, 2)
    assert nv == (4, 2)

    edge2, nv2 = pillar.step_vertex((4, 2), (2, 0))
    assert edge2 == (5, 2)
    assert nv2 == (0, 2)


def test_pillar_narrow_width_2_step_unambiguous():
    pillar = GridTopology(width=2, height=1, pillar=True)
    e_right, v_right = pillar.step_vertex((0, 0), (2, 0))
    e_left, v_left = pillar.step_vertex((0, 0), (-2, 0))
    assert v_right == (2, 0)
    assert v_left == (2, 0)
    assert e_right == (1, 0)
    assert e_left == (3, 0)


def test_symmetry_coordinates():
    topo = GridTopology(width=2, height=2, pillar=False)

    h = SymmetryMapper(topo, SymmetryType.HORIZONTAL)
    assert h.sym_coord((0, 4)) == (4, 4)
    assert h.sym_coord((1, 2)) == (3, 2)
    assert h.sym_direction((2, 0)) == (-2, 0)

    v = SymmetryMapper(topo, SymmetryType.VERTICAL)
    assert v.sym_coord((0, 4)) == (0, 0)
    assert v.sym_direction((0, -2)) == (0, 2)

    r = SymmetryMapper(topo, SymmetryType.ROTATIONAL)
    assert r.sym_coord((0, 4)) == (4, 0)
    assert r.sym_direction((2, 0)) == (-2, 0)

    p_topo = GridTopology(width=4, height=2, pillar=True)
    pp = SymmetryMapper(p_topo, SymmetryType.PILLAR_PARALLEL)
    assert pp.sym_coord((0, 4)) == (4, 4)
    assert pp.sym_coord((6, 2)) == (2, 2)
    assert pp.sym_direction((2, 0)) == (2, 0)


def test_pillar_parallel_validation():
    with pytest.raises(ValueError):
        Puzzle(
            width=4,
            height=2,
            pillar=False,
            symmetry=SymmetryType.PILLAR_PARALLEL,
            starts=frozenset({(0, 4)}),
            exits=frozenset({(0, 0), (4, 0)}),
        )
    with pytest.raises(ValueError):
        Puzzle(
            width=3,
            height=2,
            pillar=True,
            symmetry=SymmetryType.PILLAR_PARALLEL,
            starts=frozenset({(0, 4)}),
            exits=frozenset({(0, 0)}),
        )


def test_symmetry_collision_prevention():
    # Horizontal symmetry on 2x2 grid: stepping from (0,2)->(2,2) collides with (4,2)->(2,2).
    puzzle = Puzzle(
        width=2,
        height=2,
        symmetry=SymmetryType.HORIZONTAL,
        starts=frozenset({(0, 4)}),
        exits=frozenset({(0, 0), (4, 0)}),
    )
    assert trace_path(puzzle, ((0, 4), (2, 4))) is None
    assert trace_path(puzzle, ((0, 4), (0, 2), (2, 2))) is None

    # Valid path staying on its own side
    traced = trace_path(puzzle, ((0, 4), (0, 2), (0, 0)))
    assert traced is not None
    line_map = traced[0]
    assert line_map[(0, 4)] == LineColor.LINE_A
    assert line_map[(4, 4)] == LineColor.LINE_B
    assert line_map[(0, 0)] == LineColor.LINE_A
    assert line_map[(4, 0)] == LineColor.LINE_B


def test_rotational_symmetry_solve():
    # On 2x2, starting (0,4) and (4,0), exiting (4,4) and (0,0) via opposite edges.
    puzzle = Puzzle(
        width=2,
        height=2,
        symmetry=SymmetryType.ROTATIONAL,
        starts=frozenset({(0, 4)}),
        exits=frozenset({(4, 4), (0, 0)}),
    )
    sols = solve(puzzle, find_all=True)
    assert len(sols) > 0
    for path in sols:
        assert trace_path(puzzle, path) is not None


def test_pillar_width_2_parallel_edges_unambiguous():
    # On a width=2 pillar, (2, 0) and (0, 0) are connected by two distinct edges: (1, 0) and (3, 0).
    puzzle = Puzzle(
        width=2,
        height=2,
        pillar=True,
        starts=frozenset({(0, 4)}),
        exits=frozenset({(0, 0)}),
        hexagons=(Hexagon((1, 0)),),
    )
    via_1_0 = ((0, 4), (1, 4), (2, 4), (2, 3), (2, 2), (2, 1), (2, 0), (1, 0), (0, 0))
    via_3_0 = ((0, 4), (1, 4), (2, 4), (2, 3), (2, 2), (2, 1), (2, 0), (3, 0), (0, 0))

    assert validate_solution(puzzle, via_1_0)
    assert not validate_solution(puzzle, via_3_0)

    sols = solve(puzzle, find_all=True)
    assert via_1_0 in sols
    assert via_3_0 not in sols
    for path in sols:
        assert validate_solution(puzzle, path)
