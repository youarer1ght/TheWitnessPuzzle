"""Public API for witness-solver."""

from .generator import GenerateConfig, GeneratedPuzzle, generate_puzzle
from .grid import GridTopology, render_ascii
from .polyomino import validate_polyominoes
from .regions import Region, extract_regions
from .schema import (
    Coord,
    Hexagon,
    LineColor,
    Negation,
    Polyomino,
    Puzzle,
    Solution,
    SolutionPath,
    Square,
    Star,
    SymmetryType,
    Triangle,
)
from .solver import NaiveSolver, PrunedSolver, SolveReport, solve
from .symmetry import SymmetryMapper, trace_path
from .validators import diagnose_solution, validate_solution

__all__ = [
    "Coord",
    "GenerateConfig",
    "GeneratedPuzzle",
    "GridTopology",
    "Hexagon",
    "LineColor",
    "NaiveSolver",
    "Negation",
    "Polyomino",
    "PrunedSolver",
    "Puzzle",
    "Region",
    "Solution",
    "SolutionPath",
    "SolveReport",
    "Square",
    "Star",
    "SymmetryMapper",
    "SymmetryType",
    "Triangle",
    "diagnose_solution",
    "extract_regions",
    "generate_puzzle",
    "render_ascii",
    "solve",
    "trace_path",
    "validate_polyominoes",
    "validate_solution",
]
