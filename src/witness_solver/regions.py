"""Cell region extraction via flood-fill over drawn path walls."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass

from .grid import GridTopology
from .schema import Coord, LineColor


@dataclass(frozen=True)
class Region:
    """A connected component of cells separated by drawn path edges."""

    cells: frozenset[Coord]
    boundary_edges: frozenset[Coord]
    boundary_vertices: frozenset[Coord]


def extract_regions(
    topo: GridTopology,
    line_map: dict[Coord, LineColor],
    missing_cells: frozenset[Coord] = frozenset(),
) -> list[Region]:
    """Partition all active cells into connected regions using ``line_map`` edges as walls.

    Both ``LINE_A`` and ``LINE_B`` act as walls identically; broken edges do NOT
    separate regions. Cells listed in ``missing_cells`` (cutout/non-rectangular boards)
    are excluded from all regions.
    """
    visited: set[Coord] = set(missing_cells)
    regions: list[Region] = []

    for start_cell in topo.all_cells():
        if start_cell in visited:
            continue
        cells: set[Coord] = {start_cell}
        visited.add(start_cell)
        b_edges: set[Coord] = set()
        b_verts: set[Coord] = set()
        queue: deque[Coord] = deque([start_cell])

        while queue:
            cell = queue.popleft()
            for e in topo.cell_edges(cell):
                b_edges.add(e)
            for v in topo.cell_vertices(cell):
                b_verts.add(v)
            for shared_edge, nbr in topo.cell_neighbors(cell):
                if shared_edge in line_map:
                    continue
                if nbr not in visited:
                    visited.add(nbr)
                    cells.add(nbr)
                    queue.append(nbr)

        regions.append(
            Region(
                cells=frozenset(cells),
                boundary_edges=frozenset(b_edges),
                boundary_vertices=frozenset(b_verts),
            )
        )

    return regions
