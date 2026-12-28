"""Layer 2: Symmetry automorphisms and atomic dual-cursor stepping."""

from __future__ import annotations

from dataclasses import dataclass

from .grid import GridTopology
from .schema import Coord, LineColor, Puzzle, SymmetryType


@dataclass(frozen=True)
class DualStep:
    """Result of advancing the primary (and optional symmetric) cursor by one step."""

    next_p1: Coord
    edge_1: Coord
    next_p2: Coord | None = None
    edge_2: Coord | None = None


class SymmetryMapper:
    """Maps primary cursor coordinates and step directions to their symmetric counterparts."""

    def __init__(self, topo: GridTopology, symmetry: SymmetryType) -> None:
        self.topo = topo
        self.symmetry = symmetry

    @property
    def enabled(self) -> bool:
        return self.symmetry != SymmetryType.NONE

    def sym_coord(self, pos: Coord) -> Coord:
        """Return the symmetric coordinate of ``pos`` (returns ``pos`` if symmetry is NONE)."""
        x, y = pos
        w2 = 2 * self.topo.width
        h2 = 2 * self.topo.height

        if self.symmetry == SymmetryType.NONE:
            return pos
        if self.symmetry == SymmetryType.HORIZONTAL:
            sx = self.topo.wrap_x(w2 - x)
            return (sx, y)
        if self.symmetry == SymmetryType.VERTICAL:
            return (x, h2 - y)
        if self.symmetry == SymmetryType.ROTATIONAL:
            sx = self.topo.wrap_x(w2 - x)
            return (sx, h2 - y)
        if self.symmetry == SymmetryType.PILLAR_PARALLEL:
            sx = self.topo.wrap_x(x + self.topo.width)
            return (sx, y)
        raise ValueError(f"Unsupported symmetry type: {self.symmetry}")

    def sym_direction(self, d: Coord) -> Coord:
        """Return the direction vector induced on the symmetric line by primary direction ``d``."""
        dx, dy = d
        if self.symmetry == SymmetryType.NONE:
            return d
        if self.symmetry == SymmetryType.HORIZONTAL:
            return (-dx, dy)
        if self.symmetry == SymmetryType.VERTICAL:
            return (dx, -dy)
        if self.symmetry == SymmetryType.ROTATIONAL:
            return (-dx, -dy)
        if self.symmetry == SymmetryType.PILLAR_PARALLEL:
            return (dx, dy)
        raise ValueError(f"Unsupported symmetry type: {self.symmetry}")

    def initial_state(self, start: Coord) -> tuple[Coord, Coord | None] | None:
        """Return ``(p1, p2)`` for starting at ``start``, or ``None`` if immediately colliding."""
        if not self.enabled:
            return start, None
        p2 = self.sym_coord(start)
        if p2 == start:
            return None
        return start, p2

    def try_step(
        self,
        p1: Coord,
        p2: Coord | None,
        direction: Coord,
        broken_edges: frozenset[Coord],
        line_map: dict[Coord, LineColor],
    ) -> DualStep | None:
        """Attempt an atomic move along ``direction`` from ``(p1, p2)``.

        Validates bounds, broken edges, previously visited vertices/edges, and
        mutual collision between the primary and symmetric lines.
        """
        res1 = self.topo.step_vertex(p1, direction)
        if res1 is None:
            return None
        e1, n1 = res1
        if e1 in broken_edges or e1 in line_map or n1 in line_map:
            return None

        if not self.enabled:
            return DualStep(next_p1=n1, edge_1=e1)

        assert p2 is not None
        sdir = self.sym_direction(direction)
        res2 = self.topo.step_vertex(p2, sdir)
        if res2 is None:
            return None
        e2, n2 = res2
        if e2 in broken_edges or e2 in line_map or n2 in line_map:
            return None
        if n1 == n2 or e1 == e2:
            return None

        return DualStep(next_p1=n1, edge_1=e1, next_p2=n2, edge_2=e2)


def trace_path(
    puzzle: Puzzle,
    path: tuple[Coord, ...],
) -> tuple[dict[Coord, LineColor], GridTopology, SymmetryMapper] | None:
    """Replay a primary ``path`` and build its ``line_map``.

    Accepts both:
    - Full alternating ``(v0, e0, v1, e1, ..., vk)`` paths (unambiguous on narrow pillars).
    - Vertex-only shorthand ``(v0, v1, ..., vk)`` paths for convenience in tests.

    Returns ``None`` if the path violates topology, broken edges, self-intersection,
    symmetry collision, or start/exit rules.
    """
    topo = GridTopology.from_puzzle(puzzle)
    sym = SymmetryMapper(topo, puzzle.symmetry)

    if len(path) < 1 or path[0] not in puzzle.starts:
        return None
    init = sym.initial_state(path[0])
    if init is None:
        return None
    p1, p2 = init

    line_map: dict[Coord, LineColor] = {p1: LineColor.LINE_A}
    if p2 is not None:
        line_map[p2] = LineColor.LINE_B

    is_alternating = len(path) >= 2 and topo.is_edge(path[1])
    if is_alternating:
        if len(path) % 2 != 1:
            return None
        for idx in range(1, len(path), 2):
            edge = path[idx]
            target = path[idx + 1]
            if not topo.is_edge(edge) or not topo.is_vertex(target):
                return None
            step: DualStep | None = None
            for d in ((2, 0), (-2, 0), (0, 2), (0, -2)):
                res = topo.step_vertex(p1, d)
                if res is not None and res == (edge, target):
                    step = sym.try_step(p1, p2, d, puzzle.broken_edges, line_map)
                    break
            if step is None:
                return None
            line_map[step.edge_1] = LineColor.LINE_A
            line_map[step.next_p1] = LineColor.LINE_A
            p1 = step.next_p1
            if sym.enabled:
                assert step.edge_2 is not None and step.next_p2 is not None
                line_map[step.edge_2] = LineColor.LINE_B
                line_map[step.next_p2] = LineColor.LINE_B
                p2 = step.next_p2
    else:
        for target in path[1:]:
            step = None
            for d in ((2, 0), (-2, 0), (0, 2), (0, -2)):
                res = topo.step_vertex(p1, d)
                if res is not None and res[1] == target:
                    step = sym.try_step(p1, p2, d, puzzle.broken_edges, line_map)
                    break
            if step is None:
                return None
            line_map[step.edge_1] = LineColor.LINE_A
            line_map[step.next_p1] = LineColor.LINE_A
            p1 = step.next_p1
            if sym.enabled:
                assert step.edge_2 is not None and step.next_p2 is not None
                line_map[step.edge_2] = LineColor.LINE_B
                line_map[step.next_p2] = LineColor.LINE_B
                p2 = step.next_p2

    if p1 not in puzzle.exits:
        return None
    if sym.enabled and (p2 is None or p2 not in puzzle.exits):
        return None
    return line_map, topo, sym
