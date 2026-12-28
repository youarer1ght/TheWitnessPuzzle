"""Tests for procedural puzzle generator and failure diagnostics."""

from witness_solver import (
    GenerateConfig,
    Hexagon,
    Puzzle,
    Square,
    SymmetryType,
    Triangle,
    diagnose_solution,
    generate_puzzle,
    validate_solution,
)


def test_diagnose_solution_reports_exact_failing_positions():
    puzzle = Puzzle(
        width=2,
        height=2,
        starts=frozenset({(0, 4)}),
        exits=frozenset({(4, 0)}),
        squares=(Square((1, 1), "black"), Square((3, 1), "white")),
        triangles=(Triangle((1, 3), 3),),
        hexagons=(Hexagon((0, 1)),),
    )
    # Path stays bottom & right: misses hex (0,1), fails triangle (1,3), mixes squares (1,1)+(3,1)
    path = ((0, 4), (1, 4), (2, 4), (3, 4), (4, 4), (4, 3), (4, 2), (4, 1), (4, 0))
    diag = diagnose_solution(puzzle, path)
    assert diag["valid"] is False
    assert diag["trace_ok"] is True
    failing = set(diag["failing_positions"])
    assert (0, 1) in failing
    assert (1, 1) in failing
    assert (3, 1) in failing
    assert (1, 3) in failing


def test_generate_flat_mixed_elements():
    cfg = GenerateConfig(
        width=3,
        height=3,
        pillar=False,
        symmetry=SymmetryType.NONE,
        enabled_elements=("hexagon", "square", "triangle", "star", "broken"),
        difficulty="medium",
        seed=101,
    )
    gen = generate_puzzle(cfg)
    assert gen.puzzle.width == 3 and gen.puzzle.height == 3
    assert validate_solution(gen.puzzle, gen.secret_path)
    assert gen.solution_count >= 1


def test_generate_with_polyomino_and_negation():
    cfg = GenerateConfig(
        width=3,
        height=3,
        enabled_elements=("polyomino", "negation", "square"),
        difficulty="easy",
        seed=202,
    )
    gen = generate_puzzle(cfg)
    assert validate_solution(gen.puzzle, gen.secret_path)
    assert gen.solution_count >= 1


def test_generate_symmetry_and_pillar():
    sym_gen = generate_puzzle(
        GenerateConfig(
            width=3,
            height=3,
            symmetry=SymmetryType.HORIZONTAL,
            enabled_elements=("hexagon", "square"),
            difficulty="easy",
            seed=303,
        )
    )
    assert sym_gen.puzzle.symmetry == SymmetryType.HORIZONTAL
    assert validate_solution(sym_gen.puzzle, sym_gen.secret_path)

    pil_gen = generate_puzzle(
        GenerateConfig(
            width=4,
            height=2,
            pillar=True,
            symmetry=SymmetryType.PILLAR_PARALLEL,
            enabled_elements=("hexagon", "square"),
            difficulty="easy",
            seed=404,
        )
    )
    assert pil_gen.puzzle.pillar is True
    assert validate_solution(pil_gen.puzzle, pil_gen.secret_path)


def test_generate_large_boards_promptly():
    for w, h in ((2, 2), (4, 4), (5, 5), (6, 6)):
        gen = generate_puzzle(
            GenerateConfig(
                width=w,
                height=h,
                enabled_elements=("hexagon", "square", "triangle"),
                difficulty="medium",
                seed=w * 10 + h,
            )
        )
        assert (gen.puzzle.width, gen.puzzle.height) == (w, h)
        assert validate_solution(gen.puzzle, gen.secret_path)
        assert gen.elapsed_ms < 2500.0
