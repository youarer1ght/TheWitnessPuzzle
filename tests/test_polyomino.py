"""Tests for exact polyomino packing, rotation, hollow subtraction, and zero-net cancellation."""

from witness_solver import GridTopology, Polyomino, validate_polyominoes


def _cells(topo: GridTopology, logical_pts: list[tuple[int, int]]) -> frozenset[tuple[int, int]]:
    return frozenset(topo.logical_to_cell(cx, cy) for cx, cy in logical_pts)


def test_fixed_vs_rotatable():
    topo = GridTopology(width=3, height=3)
    region = _cells(topo, [(0, 0), (1, 0)])  # horizontal 2x1
    vert = Polyomino(pos=(1, 1), shape=((0, 0), (0, 1)), rotatable=False)
    vert_rot = Polyomino(pos=(1, 1), shape=((0, 0), (0, 1)), rotatable=True)

    assert not validate_polyominoes([vert], region, topo)
    assert validate_polyominoes([vert_rot], region, topo)


def test_multi_piece_exact_cover():
    topo = GridTopology(width=3, height=3)
    # 2x3 rectangle covered by two L-trominoes (one rotated).
    region = _cells(topo, [(x, y) for x in range(3) for y in range(2)])
    l_shape = ((0, 0), (0, 1), (1, 1))
    p1 = Polyomino(pos=(1, 1), shape=l_shape, rotatable=True)
    p2 = Polyomino(pos=(3, 1), shape=l_shape, rotatable=True)
    assert validate_polyominoes([p1, p2], region, topo)

    # Fixed orientation cannot tile 2x3 with two identical L-trominoes.
    p1_fix = Polyomino(pos=(1, 1), shape=l_shape, rotatable=False)
    p2_fix = Polyomino(pos=(3, 1), shape=l_shape, rotatable=False)
    assert not validate_polyominoes([p1_fix, p2_fix], region, topo)


def test_duplicate_pieces_fast():
    topo = GridTopology(width=4, height=4)
    region = _cells(topo, [(x, y) for x in range(4) for y in range(2)])
    pieces = [
        Polyomino(pos=(1, 1), shape=((0, 0),), rotatable=False)
        for _ in range(8)
    ]
    assert validate_polyominoes(pieces, region, topo)


def test_hollow_subtraction_matches_region():
    topo = GridTopology(width=3, height=3)
    # Positive 2x2 minus negative 1x1 corner => L-tromino (area 3)
    region = _cells(topo, [(0, 0), (1, 0), (0, 1)])
    pos = Polyomino(pos=(1, 1), shape=((0, 0), (1, 0), (0, 1), (1, 1)))
    neg = Polyomino(pos=(1, 1), shape=((0, 0),), negative=True)
    assert validate_polyominoes([pos, neg], region, topo)

    # Non-matching 3-cell horizontal bar cannot be formed by 2x2 - 1x1
    bar = _cells(topo, [(0, 0), (1, 0), (2, 0)])
    assert not validate_polyominoes([pos, neg], bar, topo)


def test_hollow_subtraction_outside_region_cancels():
    topo = GridTopology(width=3, height=3)
    # Two separated cells (0,0) and (2,0) via a 1x3 bar minus center (1,0)
    region = _cells(topo, [(0, 0), (2, 0)])
    bar = Polyomino(pos=(1, 1), shape=((0, 0), (1, 0), (2, 0)))
    hole = Polyomino(pos=(5, 1), shape=((0, 0),), negative=True)
    assert validate_polyominoes([bar, hole], region, topo)


def test_zero_net_area_exact_cancellation():
    topo = GridTopology(width=3, height=3)
    # Authentic Witness Swamp rule: net area == 0 cancels completely regardless of
    # region shape or whether positive and negative shapes match identically.
    region = _cells(topo, [(0, 0)])
    p_pos = Polyomino(pos=(1, 1), shape=((0, 0), (1, 0), (0, 1)))
    p_neg = Polyomino(pos=(1, 1), shape=((0, 0), (1, 0), (0, 1)), negative=True)
    assert validate_polyominoes([p_pos, p_neg], region, topo)

    # Different shapes with equal positive & negative area (3 - 3 == 0) also cancel in Witness!
    p_neg_bar3 = Polyomino(pos=(1, 1), shape=((0, 0), (1, 0), (2, 0)), negative=True)
    assert validate_polyominoes([p_pos, p_neg_bar3], region, topo)

    # Non-zero net area that doesn't match region size still fails
    p_neg_small = Polyomino(pos=(1, 1), shape=((0, 0),), negative=True)
    assert not validate_polyominoes([p_pos, p_neg_small], region, topo)


def test_zero_net_area_multi_piece_chain_cancellation():
    topo = GridTopology(width=3, height=3)
    region = _cells(topo, [(0, 0)])
    # Positive 2x1 + 1x1 == Negative 3x1
    pos1 = Polyomino(pos=(1, 1), shape=((0, 0), (1, 0)))
    pos2 = Polyomino(pos=(1, 1), shape=((0, 0),))
    neg1 = Polyomino(pos=(1, 1), shape=((0, 0), (1, 0), (2, 0)), negative=True)
    assert validate_polyominoes([pos1, pos2, neg1], region, topo)


def test_pillar_wrapping_polyomino():
    topo = GridTopology(width=3, height=2, pillar=True)
    # Cells (2,0) and (0,0) are adjacent across the pillar seam!
    region = _cells(topo, [(2, 0), (0, 0)])
    bar = Polyomino(pos=(1, 1), shape=((0, 0), (1, 0)), rotatable=False)
    assert validate_polyominoes([bar], region, topo)
