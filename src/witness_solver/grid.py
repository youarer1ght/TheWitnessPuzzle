"""Layer 1: Unified half-integer grid topology and pillar wrap-around helpers."""

from __future__ import annotations

from dataclasses import dataclass

from .schema import Coord, LineColor, Puzzle

# Cardinal step directions in vertex space (delta of 2 skips over the intervening edge).
DIRECTIONS: tuple[Coord, ...] = ((2, 0), (-2, 0), (0, 2), (0, -2))


@dataclass(frozen=True)
class GridTopology:
    """Topology queries over a (2W+1)x(2H+1) grid (or (2W)x(2H+1) for pillars)."""

    width: int
    height: int
    pillar: bool = False

    @property
    def grid_w(self) -> int:
        return 2 * self.width if self.pillar else 2 * self.width + 1

    @property
    def grid_h(self) -> int:
        return 2 * self.height + 1

    @classmethod
    def from_puzzle(cls, puzzle: Puzzle) -> GridTopology:
        return cls(width=puzzle.width, height=puzzle.height, pillar=puzzle.pillar)

    def wrap_x(self, x: int) -> int:
        if self.pillar:
            return x % (2 * self.width)
        return x

    def in_bounds(self, x: int, y: int) -> bool:
        if not (0 <= y < self.grid_h):
            return False
        if self.pillar:
            return True
        return 0 <= x < self.grid_w

    def normalize(self, x: int, y: int) -> Coord | None:
        if not self.in_bounds(x, y):
            return None
        return (self.wrap_x(x), y)

    @staticmethod
    def is_vertex(pos: Coord) -> bool:
        return pos[0] % 2 == 0 and pos[1] % 2 == 0

    @staticmethod
    def is_edge(pos: Coord) -> bool:
        return (pos[0] + pos[1]) % 2 == 1

    @staticmethod
    def is_cell(pos: Coord) -> bool:
        return pos[0] % 2 == 1 and pos[1] % 2 == 1

    def step_vertex(self, v: Coord, d: Coord) -> tuple[Coord, Coord] | None:
        """Move from vertex ``v`` in direction ``d`` in ``DIRECTIONS``.

        Returns ``(edge_pos, next_vertex)`` or ``None`` if out of bounds.
        Using explicit direction vectors avoids ambiguity on narrow pillars (W <= 2).
        """
        dx, dy = d
        nx_raw = v[0] + dx
        ny = v[1] + dy
        if not self.in_bounds(nx_raw, ny):
            return None
        ex = self.wrap_x(v[0] + dx // 2)
        ey = v[1] + dy // 2
        nv = (self.wrap_x(nx_raw), ny)
        return (ex, ey), nv

    def all_cells(self) -> list[Coord]:
        return [
            (2 * cx + 1, 2 * cy + 1)
            for cy in range(self.height)
            for cx in range(self.width)
        ]

    def cell_to_logical(self, cell: Coord) -> Coord:
        return (cell[0] // 2, cell[1] // 2)

    def logical_to_cell(self, cx: int, cy: int) -> Coord:
        return (2 * cx + 1, 2 * cy + 1)

    def cell_edges(self, cell: Coord) -> tuple[Coord, Coord, Coord, Coord]:
        """Return the 4 edges (right, left, down, up) bordering ``cell``."""
        x, y = cell
        return (
            (self.wrap_x(x + 1), y),
            (self.wrap_x(x - 1), y),
            (x, y + 1),
            (x, y - 1),
        )

    def cell_vertices(self, cell: Coord) -> tuple[Coord, Coord, Coord, Coord]:
        """Return the 4 corner vertices bordering ``cell``."""
        x, y = cell
        return (
            (self.wrap_x(x - 1), y - 1),
            (self.wrap_x(x + 1), y - 1),
            (self.wrap_x(x - 1), y + 1),
            (self.wrap_x(x + 1), y + 1),
        )

    def cell_neighbors(self, cell: Coord) -> list[tuple[Coord, Coord]]:
        """Return ``(shared_edge, adjacent_cell)`` pairs for a cell."""
        x, y = cell
        out: list[tuple[Coord, Coord]] = []
        # Horizontal neighbors (wrap around X on pillars)
        for step in (-1, 1):
            ex = x + step
            nx = x + 2 * step
            if self.pillar or (0 <= nx < self.grid_w):
                out.append(((self.wrap_x(ex), y), (self.wrap_x(nx), y)))
        # Vertical neighbors (never wrap)
        for step in (-1, 1):
            ey = y + step
            ny = y + 2 * step
            if 0 <= ny < self.grid_h:
                out.append(((x, ey), (x, ny)))
        return out

    def adjacent_cells(self, pos: Coord) -> list[Coord]:
        """Return all cells adjacent to a vertex or edge ``pos``."""
        x, y = pos
        cells: list[Coord] = []
        if self.is_edge(pos):
            if x % 2 == 1:  # horizontal edge (odd, even)
                for dy in (-1, 1):
                    ny = y + dy
                    if 0 <= ny < self.grid_h:
                        cells.append((x, ny))
            else:  # vertical edge (even, odd)
                for dx in (-1, 1):
                    nx = x + dx
                    if self.pillar or (0 <= nx < self.grid_w):
                        cells.append((self.wrap_x(nx), y))
        elif self.is_vertex(pos):
            for dx in (-1, 1):
                for dy in (-1, 1):
                    nx = x + dx
                    ny = y + dy
                    if 0 <= ny < self.grid_h and (self.pillar or 0 <= nx < self.grid_w):
                        cells.append((self.wrap_x(nx), ny))
        return cells

    def edge_endpoints(self, edge: Coord) -> tuple[Coord, Coord]:
        """Return the two vertex endpoints connected by ``edge``."""
        x, y = edge
        if x % 2 == 1:  # horizontal edge
            return ((self.wrap_x(x - 1), y), (self.wrap_x(x + 1), y))
        return ((x, y - 1), (x, y + 1))

    def vertex_incident_edges(self, v: Coord) -> list[tuple[Coord, Coord]]:
        """Return ``(edge, neighbor_vertex)`` pairs incident to vertex ``v``."""
        out: list[tuple[Coord, Coord]] = []
        for d in DIRECTIONS:
            res = self.step_vertex(v, d)
            if res is not None:
                out.append(res)
        return out


def render_ascii(
    puzzle: Puzzle,
    line_map: dict[Coord, LineColor] | None = None,
) -> str:
    """Render a puzzle (and optional drawn line map) as readable ASCII art."""
    topo = GridTopology.from_puzzle(puzzle)
    lines: list[str] = []

    hex_map = {h.pos: h for h in puzzle.hexagons}
    sq_map = {s.pos: s for s in puzzle.squares}
    st_map = {s.pos: s for s in puzzle.stars}
    tr_map = {t.pos: t for t in puzzle.triangles}
    po_map = {p.pos: p for p in puzzle.polyominoes}
    ng_map = {n.pos: n for n in puzzle.negations}

    def edge_char(pos: Coord, horizontal: bool) -> str:
        if line_map and pos in line_map:
            lc = line_map[pos]
            if lc == LineColor.LINE_A:
                return "=" if horizontal else "║"
            return "~" if horizontal else "┃"
        if pos in puzzle.broken_edges:
            return " "
        if pos in hex_map:
            return "h"
        return "-" if horizontal else "|"

    def vertex_char(pos: Coord) -> str:
        if pos in puzzle.starts:
            return "S"
        if pos in puzzle.exits:
            return "E"
        if line_map and pos in line_map:
            return "#" if line_map[pos] == LineColor.LINE_A else "*"
        if pos in hex_map:
            return "H"
        return "+"

    def cell_text(pos: Coord) -> str:
        if pos in sq_map:
            return f"[{sq_map[pos].color[0].upper()}]"
        if pos in st_map:
            return f"*{st_map[pos].color[0].upper()}*"
        if pos in tr_map:
            return f"^{tr_map[pos].count}^"
        if pos in po_map:
            return " P-" if po_map[pos].negative else " P+"
        if pos in ng_map:
            return " Y "
        return "   "

    for y in range(topo.grid_h):
        row: list[str] = []
        for x in range(topo.grid_w):
            pos = (x, y)
            if y % 2 == 0:
                if x % 2 == 0:
                    row.append(vertex_char(pos))
                else:
                    row.append(edge_char(pos, horizontal=True) * 3)
            else:
                if x % 2 == 0:
                    row.append(edge_char(pos, horizontal=False))
                else:
                    row.append(cell_text(pos))
        if topo.pillar:
            row.append(vertex_char((0, y)) if y % 2 == 0 else edge_char((0, y), horizontal=False))
        lines.append("".join(row))
    return "\n".join(lines)
