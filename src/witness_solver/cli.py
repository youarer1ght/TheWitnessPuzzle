"""Minimal CLI for solving JSON-serialized Witness puzzles."""

from __future__ import annotations

import argparse
import sys

from .grid import render_ascii
from .schema import Puzzle
from .solver import PrunedSolver
from .symmetry import trace_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Solve a Witness puzzle defined in JSON.")
    parser.add_argument("puzzle_json", help="Path to puzzle JSON file.")
    parser.add_argument("--all", action="store_true", help="Find all valid solutions.")
    parser.add_argument("--max", type=int, default=None, help="Maximum number of solutions to return.")
    args = parser.parse_args(argv)

    puzzle = Puzzle.from_json_file(args.puzzle_json)
    solver = PrunedSolver()
    solutions = solver.solve(puzzle, find_all=args.all, max_solutions=args.max)

    if not solutions:
        print("No solution found.")
        return 1

    print(f"Found {len(solutions)} solution(s):")
    for idx, path in enumerate(solutions, start=1):
        print(f"\n--- Solution {idx} ---")
        print(f"Path: {list(path)}")
        traced = trace_path(puzzle, path)
        if traced is not None:
            print(render_ascii(puzzle, traced[0]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
