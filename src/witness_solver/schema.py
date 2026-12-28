"""Data models and JSON serialization schema for The Witness puzzles.

Coordinate convention (half-integer unified grid):
- Logical board has ``width`` x ``height`` cells.
- Unified grid coordinates ``(x, y)`` with ``y = 0`` at top (matches image/CV coords):
  - ``(even, even)``: vertices (starts, exits, vertex hexagons)
  - ``(odd, even)`` or ``(even, odd)``: edges (broken edges, edge hexagons, drawn path)
  - ``(odd, odd)``: cells (squares, stars, triangles, polyominoes, negations)
- When ``pillar=True``, ``x`` wraps modulo ``2 * width`` (valid ``x`` in ``0 .. 2*width - 1``).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any

Coord = tuple[int, int]


class LineColor(str, Enum):
    """Line identity / color constraint for paths and hexagons."""

    ANY = "any"
    LINE_A = "line_a"  # Primary line (e.g. blue in symmetry panels)
    LINE_B = "line_b"  # Secondary symmetric line (e.g. yellow in symmetry panels)


class SymmetryType(str, Enum):
    """Symmetry automorphism modes."""

    NONE = "none"
    HORIZONTAL = "horizontal"  # Mirror left-right across vertical axis
    VERTICAL = "vertical"  # Mirror top-bottom across horizontal axis
    ROTATIONAL = "rotational"  # 180-degree point symmetry
    PILLAR_PARALLEL = "pillar_parallel"  # Half-turn horizontal shift on a pillar


@dataclass(frozen=True)
class Hexagon:
    """Hexagonal dot placed on a vertex or edge."""

    pos: Coord
    line_color: LineColor = LineColor.ANY

    def to_dict(self) -> dict[str, Any]:
        return {"pos": [self.pos[0], self.pos[1]], "line_color": self.line_color.value}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Hexagon:
        pos = data["pos"]
        return cls(
            pos=(int(pos[0]), int(pos[1])),
            line_color=LineColor(data.get("line_color", "any")),
        )


@dataclass(frozen=True)
class Square:
    """Colored segregation square inside a cell."""

    pos: Coord
    color: str

    def to_dict(self) -> dict[str, Any]:
        return {"pos": [self.pos[0], self.pos[1]], "color": self.color}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Square:
        pos = data["pos"]
        return cls(pos=(int(pos[0]), int(pos[1])), color=str(data["color"]))


@dataclass(frozen=True)
class Star:
    """Colored star (sunburst) inside a cell."""

    pos: Coord
    color: str

    def to_dict(self) -> dict[str, Any]:
        return {"pos": [self.pos[0], self.pos[1]], "color": self.color}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Star:
        pos = data["pos"]
        return cls(pos=(int(pos[0]), int(pos[1])), color=str(data["color"]))


@dataclass(frozen=True)
class Triangle:
    """Triangle hint inside a cell specifying exact count of adjacent drawn edges (1..3)."""

    pos: Coord
    count: int
    color: str = "orange"

    def to_dict(self) -> dict[str, Any]:
        return {"pos": [self.pos[0], self.pos[1]], "count": self.count, "color": self.color}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Triangle:
        pos = data["pos"]
        return cls(
            pos=(int(pos[0]), int(pos[1])),
            count=int(data["count"]),
            color=str(data.get("color", "orange")),
        )


@dataclass(frozen=True)
class Polyomino:
    """Tetris / polyomino piece inside a cell.

    ``shape`` is a tuple of relative cell offsets ``(dx, dy)`` normalized on construction.
    """

    pos: Coord
    shape: tuple[Coord, ...]
    color: str = "yellow"
    rotatable: bool = False
    negative: bool = False

    def __post_init__(self) -> None:
        if not self.shape:
            raise ValueError("Polyomino shape must contain at least one cell.")
        normalized = normalize_shape(self.shape)
        object.__setattr__(self, "shape", normalized)

    def to_dict(self) -> dict[str, Any]:
        return {
            "pos": [self.pos[0], self.pos[1]],
            "color": self.color,
            "shape": [[dx, dy] for dx, dy in self.shape],
            "rotatable": self.rotatable,
            "negative": self.negative,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Polyomino:
        pos = data["pos"]
        shape = tuple((int(dx), int(dy)) for dx, dy in data["shape"])
        return cls(
            pos=(int(pos[0]), int(pos[1])),
            shape=shape,
            color=str(data.get("color", "yellow")),
            rotatable=bool(data.get("rotatable", False)),
            negative=bool(data.get("negative", False)),
        )


@dataclass(frozen=True)
class Negation:
    """Elimination symbol (white three-pointed mark) inside a cell."""

    pos: Coord
    color: str = "white"

    def to_dict(self) -> dict[str, Any]:
        return {"pos": [self.pos[0], self.pos[1]], "color": self.color}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Negation:
        pos = data["pos"]
        return cls(pos=(int(pos[0]), int(pos[1])), color=str(data.get("color", "white")))


CellEntity = Square | Star | Triangle | Polyomino


def normalize_shape(offsets: tuple[Coord, ...] | list[Coord]) -> tuple[Coord, ...]:
    """Shift shape offsets so min(dx) == 0 and min(dy) == 0, then sort canonically."""
    pts = [(int(x), int(y)) for x, y in offsets]
    min_x = min(x for x, _ in pts)
    min_y = min(y for _, y in pts)
    return tuple(sorted({(x - min_x, y - min_y) for x, y in pts}))


@dataclass(frozen=True)
class Puzzle:
    """Complete immutable description of a Witness panel puzzle.

    In symmetry panels, ``exits`` should include valid exits for both lines; a solution
    terminates when the primary cursor reaches an exit and the symmetric cursor is also
    on an exit.
    """

    width: int
    height: int
    starts: frozenset[Coord]
    exits: frozenset[Coord]
    pillar: bool = False
    symmetry: SymmetryType = SymmetryType.NONE
    broken_edges: frozenset[Coord] = field(default_factory=frozenset)
    missing_cells: frozenset[Coord] = field(default_factory=frozenset)
    hexagons: tuple[Hexagon, ...] = ()
    squares: tuple[Square, ...] = ()
    stars: tuple[Star, ...] = ()
    triangles: tuple[Triangle, ...] = ()
    polyominoes: tuple[Polyomino, ...] = ()
    negations: tuple[Negation, ...] = ()

    def __post_init__(self) -> None:
        if self.width <= 0 or self.height <= 0:
            raise ValueError("Puzzle width and height must be positive.")
        if self.symmetry == SymmetryType.PILLAR_PARALLEL:
            if not self.pillar:
                raise ValueError("PILLAR_PARALLEL symmetry requires pillar=True.")
            if self.width % 2 != 0:
                raise ValueError("PILLAR_PARALLEL symmetry requires even puzzle width.")
        if not self.starts:
            raise ValueError("Puzzle must define at least one start vertex.")
        if not self.exits:
            raise ValueError("Puzzle must define at least one exit vertex.")

        grid_w = 2 * self.width if self.pillar else 2 * self.width + 1
        grid_h = 2 * self.height + 1

        def check_in_bounds(c: Coord, kind: str) -> None:
            x, y = c
            if not (0 <= x < grid_w and 0 <= y < grid_h):
                raise ValueError(f"{kind} coordinate {c} out of bounds ({grid_w}x{grid_h}).")

        for s in self.starts:
            check_in_bounds(s, "Start")
            if s[0] % 2 != 0 or s[1] % 2 != 0:
                raise ValueError(f"Start {s} must be a vertex (even, even).")
        for e in self.exits:
            check_in_bounds(e, "Exit")
            if e[0] % 2 != 0 or e[1] % 2 != 0:
                raise ValueError(f"Exit {e} must be a vertex (even, even).")
        for b in self.broken_edges:
            check_in_bounds(b, "Broken edge")
            if (b[0] + b[1]) % 2 != 1:
                raise ValueError(f"Broken edge {b} must be an edge (mixed parity).")
        for mc in self.missing_cells:
            check_in_bounds(mc, "Missing cell")
            if mc[0] % 2 != 1 or mc[1] % 2 != 1:
                raise ValueError(f"Missing cell {mc} must be a cell (odd, odd).")
        for h in self.hexagons:
            check_in_bounds(h.pos, "Hexagon")
            if h.pos[0] % 2 == 1 and h.pos[1] % 2 == 1:
                raise ValueError(f"Hexagon {h.pos} cannot be placed on a cell.")
        for sq in self.squares:
            check_in_bounds(sq.pos, "Square")
            if sq.pos[0] % 2 != 1 or sq.pos[1] % 2 != 1:
                raise ValueError(f"Square {sq.pos} must be on a cell (odd, odd).")
        for st in self.stars:
            check_in_bounds(st.pos, "Star")
            if st.pos[0] % 2 != 1 or st.pos[1] % 2 != 1:
                raise ValueError(f"Star {st.pos} must be on a cell (odd, odd).")
        for tr in self.triangles:
            check_in_bounds(tr.pos, "Triangle")
            if tr.pos[0] % 2 != 1 or tr.pos[1] % 2 != 1:
                raise ValueError(f"Triangle {tr.pos} must be on a cell (odd, odd).")
            if not (1 <= tr.count <= 3):
                raise ValueError(f"Triangle count must be in 1..3, got {tr.count}.")
        for po in self.polyominoes:
            check_in_bounds(po.pos, "Polyomino")
            if po.pos[0] % 2 != 1 or po.pos[1] % 2 != 1:
                raise ValueError(f"Polyomino {po.pos} must be on a cell (odd, odd).")
        for ng in self.negations:
            check_in_bounds(ng.pos, "Negation")
            if ng.pos[0] % 2 != 1 or ng.pos[1] % 2 != 1:
                raise ValueError(f"Negation {ng.pos} must be on a cell (odd, odd).")

    @property
    def has_negations(self) -> bool:
        return bool(self.negations)

    def to_dict(self) -> dict[str, Any]:
        return {
            "width": self.width,
            "height": self.height,
            "pillar": self.pillar,
            "symmetry": self.symmetry.value,
            "starts": [[x, y] for x, y in sorted(self.starts)],
            "exits": [[x, y] for x, y in sorted(self.exits)],
            "broken_edges": [[x, y] for x, y in sorted(self.broken_edges)],
            "missing_cells": [[x, y] for x, y in sorted(self.missing_cells)],
            "hexagons": [h.to_dict() for h in self.hexagons],
            "squares": [s.to_dict() for s in self.squares],
            "stars": [s.to_dict() for s in self.stars],
            "triangles": [t.to_dict() for t in self.triangles],
            "polyominoes": [p.to_dict() for p in self.polyominoes],
            "negations": [n.to_dict() for n in self.negations],
        }

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), indent=indent, ensure_ascii=False)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Puzzle:
        return cls(
            width=int(data["width"]),
            height=int(data["height"]),
            pillar=bool(data.get("pillar", False)),
            symmetry=SymmetryType(data.get("symmetry", "none")),
            starts=frozenset((int(x), int(y)) for x, y in data["starts"]),
            exits=frozenset((int(x), int(y)) for x, y in data["exits"]),
            broken_edges=frozenset((int(x), int(y)) for x, y in data.get("broken_edges", ())),
            missing_cells=frozenset((int(x), int(y)) for x, y in data.get("missing_cells", ())),
            hexagons=tuple(Hexagon.from_dict(h) for h in data.get("hexagons", ())),
            squares=tuple(Square.from_dict(s) for s in data.get("squares", ())),
            stars=tuple(Star.from_dict(s) for s in data.get("stars", ())),
            triangles=tuple(Triangle.from_dict(t) for t in data.get("triangles", ())),
            polyominoes=tuple(Polyomino.from_dict(p) for p in data.get("polyominoes", ())),
            negations=tuple(Negation.from_dict(n) for n in data.get("negations", ())),
        )

    @classmethod
    def from_json(cls, text: str) -> Puzzle:
        return cls.from_dict(json.loads(text))

    @classmethod
    def from_json_file(cls, path: str | Path) -> Puzzle:
        return cls.from_json(Path(path).read_text(encoding="utf-8-sig"))


# A solution path is the sequence of primary cursor vertices from start to exit.
SolutionPath = tuple[Coord, ...]


@dataclass(frozen=True)
class Solution:
    """Wrapper around a validated solution path."""

    path: SolutionPath
    steps: tuple[tuple[int, int], ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": [[x, y] for x, y in self.path],
            "steps": [[dx, dy] for dx, dy in self.steps],
        }
