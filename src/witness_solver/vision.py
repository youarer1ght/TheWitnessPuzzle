"""Two-stage Witness panel screenshot recognition engine.

Zero OpenCV and zero PyTorch runtime dependencies (uses only Pillow + numpy + scipy):
- Stage 1 (Geometry & De-interference):
    * 8-DOF homography perspective warp from 4 normalized corners.
    * Illumination-tolerant saturated color-deviation 1D projection + periodic grid fitting.
    * Topology-aware drawn-path (solved line) detection & stripping — eliminates false hexagons
      and optionally recovers the drawn path for ground-truth reference saving.
    * Local-isolation hexagon & broken-edge detection + start-bulb / exit-stub detection.
- Stage 2 (Pure-NumPy Multi-Head CNN + Polyomino Sub-block Geometric Parser):
    * Batch inference via folded pure-numpy weights (`models/cell_cnn.npz`) on 6-channel
      (RGB + background-subtracted relative color) 40x40 cell crops.
    * High-precision "abstain when unsure" thresholding to eliminate junk/false symbols.
    * Dedicated polyomino sub-block parser with de-tilting (rotatable) and hole-filling (negative)
      to recover exact `(dx, dy)` polyomino shapes.
"""

from __future__ import annotations

import base64
import colorsys
import io
from collections import defaultdict
from typing import Any

import numpy as np
from PIL import Image
from scipy import ndimage

from .schema import (
    Hexagon,
    LineColor,
    Negation,
    Polyomino,
    Puzzle,
    Square,
    Star,
    SymmetryType,
    Triangle,
)
from .vision_cnn import (
    load_cnn_weights,
    load_edge_cnn_weights,
    predict_cells_batch,
    predict_edges_batch,
)

_NAMED_COLORS: dict[str, tuple[int, int, int]] = {
    "black": (20, 24, 32),
    "white": (240, 242, 246),
    "yellow": (245, 200, 32),
    "orange": (245, 138, 36),
    "purple": (175, 92, 235),
    "cyan": (40, 212, 230),
    "blue": (55, 128, 240),
    "green": (58, 204, 132),
    "red": (235, 82, 82),
}

_LABEL_ZH: dict[str, str] = {
    "square": "色块",
    "star": "星星",
    "triangle_1": "1三角",
    "triangle_2": "2三角",
    "triangle_3": "3三角",
    "negation": "消除",
    "poly_pos_fixed": "固定方块",
    "poly_pos_rot": "可旋转方块",
    "poly_neg_fixed": "空心固定方块",
    "poly_neg_rot": "空心可旋转方块",
}


def detect_panel_quad(img: Image.Image) -> list[list[float]]:
    """Estimate normalized panel corners ``[tl, tr, br, bl]`` in ``[0, 1]``."""
    rgb = img.convert("RGB")
    small = rgb.resize((160, 160), Image.Resampling.BILINEAR)
    arr = np.asarray(small, dtype=np.float32)

    border = np.concatenate([arr[0, :], arr[-1, :], arr[:, 0], arr[:, -1]], axis=0)
    bg = np.median(border, axis=0)
    dist = np.linalg.norm(arr - bg, axis=2)

    thresh = max(18.0, float(np.percentile(dist, 55)) * 0.6)
    mask = dist > thresh
    mask = ndimage.binary_closing(mask, iterations=2)
    mask = ndimage.binary_opening(mask, iterations=1)

    ys, xs = np.where(mask)
    if len(xs) < 160 * 160 * 0.12 or len(xs) > 160 * 160 * 0.96:
        return [[0.03, 0.03], [0.97, 0.03], [0.97, 0.97], [0.03, 0.97]]

    x0 = float(np.percentile(xs, 1.5)) / 160.0
    x1 = float(np.percentile(xs, 98.5)) / 160.0
    y0 = float(np.percentile(ys, 1.5)) / 160.0
    y1 = float(np.percentile(ys, 98.5)) / 160.0
    if (x1 - x0) < 0.25 or (y1 - y0) < 0.25:
        return [[0.03, 0.03], [0.97, 0.03], [0.97, 0.97], [0.03, 0.97]]

    return [
        [round(x0, 4), round(y0, 4)],
        [round(x1, 4), round(y0, 4)],
        [round(x1, 4), round(y1, 4)],
        [round(x0, 4), round(y1, 4)],
    ]


def _find_perspective_coeffs(
    src_pts: list[tuple[float, float]],
    dst_pts: list[tuple[float, float]],
) -> tuple[float, ...]:
    matrix: list[list[float]] = []
    rhs: list[float] = []
    for (sx, sy), (dx, dy) in zip(src_pts, dst_pts):
        matrix.append([dx, dy, 1.0, 0.0, 0.0, 0.0, -sx * dx, -sx * dy])
        matrix.append([0.0, 0.0, 0.0, dx, dy, 1.0, -sy * dx, -sy * dy])
        rhs.append(sx)
        rhs.append(sy)
    res = np.linalg.solve(np.asarray(matrix, dtype=np.float64), np.asarray(rhs, dtype=np.float64))
    return tuple(float(v) for v in res)


def warp_panel(
    img: Image.Image,
    corners: list[list[float]] | None = None,
    out_size: int = 512,
) -> Image.Image:
    """Perspective-warp the 4 normalized corners into a clean square RGB panel image."""
    rgb = img.convert("RGB")
    w, h = rgb.size
    if not corners or len(corners) != 4:
        corners = detect_panel_quad(rgb)
    src = [(float(c[0]) * w, float(c[1]) * h) for c in corners]
    dst = [(0.0, 0.0), (float(out_size), 0.0), (float(out_size), float(out_size)), (0.0, float(out_size))]
    coeffs = _find_perspective_coeffs(src, dst)
    return rgb.transform(
        (out_size, out_size),
        Image.Transform.PERSPECTIVE,
        coeffs,
        resample=Image.Resampling.BICUBIC,
    )


def _image_to_data_url(img: Image.Image) -> str:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def warp_panel_to_data_url(
    image_bytes: bytes,
    corners: list[list[float]] | None = None,
    out_size: int = 512,
) -> dict[str, Any]:
    """Warp raw screenshot bytes using ``corners`` and return a PNG data URL for exact canvas overlay."""
    img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
    used_corners = corners if (corners and len(corners) == 4) else detect_panel_quad(img)
    warped = warp_panel(img, used_corners, out_size=out_size)
    return {
        "corners": used_corners,
        "warped_data_url": _image_to_data_url(warped),
    }


def _fit_grid_axis(line_prof: np.ndarray, hint: int | None) -> tuple[int, float, float]:
    """Fit ``(n_cells, start_px, end_px)`` to a 1D saturated grid-line indicator profile."""
    length = len(line_prof)
    smooth = ndimage.gaussian_filter1d(line_prof.astype(np.float32), sigma=2.0)
    lo, hi = float(np.min(smooth)), float(np.max(smooth))
    if hi - lo < 0.05:
        n = int(hint) if (hint is not None and 1 <= hint <= 7) else 3
        return n, length * 0.05, length * 0.95
    norm = (smooth - lo) / (hi - lo)

    # Grid lines have HIGH norm (> 0.50); cell interiors have LOW norm (< 0.65).
    # Combining both cleanly trims BOTH dark bezels (low norm, like Quarry) AND bright bezels (high norm)!
    line_zone = np.where(norm > 0.50)[0]
    cell_zone = np.where(norm < 0.65)[0]
    if len(line_zone) >= 10:
        l0, l1 = float(line_zone[0]), float(line_zone[-1])
    else:
        l0, l1 = length * 0.04, length * 0.96
    if len(cell_zone) >= length * 0.30:
        # Restrict cell_zone to inside [l0, l1] so low-norm outer dark bezels are ignored!
        inner_cells = cell_zone[(cell_zone >= l0) & (cell_zone <= l1)]
        if len(inner_cells) >= length * 0.25:
            a0 = float(inner_cells[0])
            a1 = float(inner_cells[-1])
        else:
            a0 = max(l0, float(cell_zone[0]))
            a1 = min(l1, float(cell_zone[-1]))
    else:
        a0, a1 = l0, l1

    ns = [int(hint)] if (hint is not None and 1 <= hint <= 7) else list(range(2, 8))
    best_score = -1e9
    best_n = ns[0]
    best_m0 = max(2.0, a0 - 6.0)
    best_m1 = min(length - 3.0, a1 + 6.0)

    # Outermost grid grooves sit just outside the first/last inner cell (bounded by line_zone)
    m0_lo = max(2.0, min(l0, a0 - 28.0))
    m0_hi = min(length * 0.30, a0 + 10.0)
    m1_lo = max(length * 0.70, a1 - 10.0)
    m1_hi = min(length - 3.0, max(l1, a1 + 28.0))
    m0_candidates = np.linspace(m0_lo, m0_hi, 17)
    m1_candidates = np.linspace(m1_lo, m1_hi, 17)

    for n in ns:
        line_fracs = np.linspace(0.0, 1.0, n + 1)
        cell_fracs = (np.arange(n) + 0.5) / n
        for m0 in m0_candidates:
            for m1 in m1_candidates:
                span = m1 - m0
                if span < (a1 - a0) * 0.88:
                    continue
                l_idx = np.clip(np.round(m0 + line_fracs * span).astype(int), 0, length - 1)
                c_idx = np.clip(np.round(m0 + cell_fracs * span).astype(int), 0, length - 1)
                l_vals = norm[l_idx]
                c_vals = norm[c_idx]
                score = float(
                    np.mean(l_vals)
                    - np.mean(c_vals)
                    + 0.30 * np.min(l_vals)
                    - 0.30 * np.max(c_vals)
                )
                if score > best_score:
                    best_score = score
                    best_n = n
                    best_m0 = float(m0)
                    best_m1 = float(m1)

    return best_n, best_m0, best_m1


def _snap_grid_lines(
    prof: np.ndarray,
    n_cells: int,
    m0: float,
    m1: float,
) -> list[float]:
    """Snap each grid line independently to the nearest local groove peak (+/-12% cell pitch).

    Absorbs slight manual quad-corner drift and residual nonlinear perspective distortion!
    """
    length = len(prof)
    smooth = ndimage.gaussian_filter1d(prof.astype(np.float32), sigma=1.6)
    ideal = np.linspace(m0, m1, n_cells + 1)
    step = (m1 - m0) / max(1, n_cells)
    search_r = max(3, int(round(step * 0.14)))
    snapped: list[float] = []
    for pos in ideal:
        lo = max(1, int(round(pos)) - search_r)
        hi = min(length - 1, int(round(pos)) + search_r + 1)
        if hi <= lo:
            snapped.append(float(pos))
            continue
        window = smooth[lo:hi]
        # Small quadratic prior favoring positions near ideal so flat regions don't drift
        offs = np.arange(lo, hi, dtype=np.float32) - float(pos)
        score = window - 0.0004 * (offs * offs)
        best_px = float(lo + int(np.argmax(score)))
        snapped.append(best_px)
    return snapped


def estimate_grid_geometry(
    warped: Image.Image,
    hint_w: int | None = None,
    hint_h: int | None = None,
) -> tuple[int, int, float, float, float, float]:
    """Return ``(width, height, x0, x1, y0, y1)`` using saturated color deviation from cells."""
    est_w, est_h, xs, ys = estimate_grid_lines(warped, hint_w, hint_h)
    return est_w, est_h, xs[0], xs[-1], ys[0], ys[-1]


def estimate_grid_lines(
    warped: Image.Image,
    hint_w: int | None = None,
    hint_h: int | None = None,
) -> tuple[int, int, list[float], list[float]]:
    """Return ``(width, height, x_lines, y_lines)`` with per-line peak snapping."""
    arr = np.asarray(warped.convert("RGB"), dtype=np.float32)
    inner = arr[76:436, 76:436, :].reshape(-1, 3)
    cell_rgb = np.median(inner, axis=0)
    dist = np.linalg.norm(arr - cell_rgb, axis=2)

    line_ind = np.clip((dist - 18.0) / 36.0, 0.0, 1.0)
    col_profile = np.percentile(line_ind, 22, axis=0)
    row_profile = np.percentile(line_ind, 22, axis=1)

    est_w, x0, x1 = _fit_grid_axis(col_profile, hint_w)
    est_h, y0, y1 = _fit_grid_axis(row_profile, hint_h)
    xs = _snap_grid_lines(col_profile, est_w, x0, x1)
    ys = _snap_grid_lines(row_profile, est_h, y0, y1)
    return est_w, est_h, xs, ys


def estimate_grid_size(
    warped: Image.Image,
    hint_w: int | None = None,
    hint_h: int | None = None,
) -> tuple[int, int]:
    w, h, _, _, _, _ = estimate_grid_geometry(warped, hint_w, hint_h)
    return w, h


def nearest_color_name(rgb: tuple[float, float, float]) -> str:
    r, g, b = rgb
    luma = (0.299 * r + 0.587 * g + 0.114 * b) / 255.0
    _, s, v = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
    if luma < 0.26 or v < 0.24:
        return "black"
    if s < 0.22 and v > 0.72:
        return "white"
    best_name = "yellow"
    best_dist = 1e9
    for name, ref in _NAMED_COLORS.items():
        if name in ("black", "white"):
            continue
        d = (r - ref[0]) ** 2 + (g - ref[1]) ** 2 + (b - ref[2]) ** 2
        if d < best_dist:
            best_dist = d
            best_name = name
    return best_name


def _sample_median_rgb(arr: np.ndarray, px: float, py: float, r: int = 2) -> np.ndarray:
    h, w, _ = arr.shape
    ix0 = max(0, int(round(px)) - r)
    ix1 = min(w, int(round(px)) + r + 1)
    iy0 = max(0, int(round(py)) - r)
    iy1 = min(h, int(round(py)) + r + 1)
    return np.median(arr[iy0:iy1, ix0:ix1].reshape(-1, 3), axis=0)


def _edge_endpoints(edge_pos: tuple[int, int]) -> tuple[tuple[int, int], tuple[int, int]]:
    ex, ey = edge_pos
    if ex % 2 == 1:  # horizontal edge
        return (ex - 1, ey), (ex + 1, ey)
    return (ex, ey - 1), (ex, ey + 1)


def _detect_drawn_edges_and_groove(
    arr: np.ndarray,
    width: int,
    height: int,
    x0: float,
    x1: float,
    y0: float,
    y1: float,
    cell_rgb: np.ndarray,
) -> tuple[np.ndarray, set[tuple[int, int]], dict[tuple[int, int], np.ndarray]]:
    """Separate intact dark/light grooves from continuous bright drawn paths.

    Uses 2-means clustering on uniform edges combined with topological degree analysis:
    a drawn path is a non-branching 1-stroke trail (mostly degree 1-2 vertices) and
    typically brighter/more saturated than the underlying grid grooves (which form a
    mesh with many degree 3-4 junctions).
    """
    cw = (x1 - x0) / max(1, width)
    ch = (y1 - y0) / max(1, height)

    edge_samples: dict[tuple[int, int], np.ndarray] = {}
    edge_medians: dict[tuple[int, int], np.ndarray] = {}
    uniform_edges: list[tuple[int, int]] = []

    fracs = (0.18, 0.30, 0.42, 0.50, 0.58, 0.70, 0.82)

    # Horizontal edges
    for gy in range(height + 1):
        py = y0 + gy * ch
        for gx in range(width):
            pos = (2 * gx + 1, 2 * gy)
            pts = np.array([_sample_median_rgb(arr, x0 + (gx + f) * cw, py, r=2) for f in fracs])
            edge_samples[pos] = pts
            med = np.median(pts, axis=0)
            edge_medians[pos] = med
            # Check uniformity across the edge (excluding potential midpoint hex at index 3)
            flank = np.concatenate([pts[:2], pts[5:]], axis=0)
            spread = float(np.max(np.linalg.norm(flank - np.median(flank, axis=0), axis=1)))
            if spread < 38.0:
                uniform_edges.append(pos)

    # Vertical edges
    for gy in range(height):
        for gx in range(width + 1):
            px = x0 + gx * cw
            pos = (2 * gx, 2 * gy + 1)
            pts = np.array([_sample_median_rgb(arr, px, y0 + (gy + f) * ch, r=2) for f in fracs])
            edge_samples[pos] = pts
            med = np.median(pts, axis=0)
            edge_medians[pos] = med
            flank = np.concatenate([pts[:2], pts[5:]], axis=0)
            spread = float(np.max(np.linalg.norm(flank - np.median(flank, axis=0), axis=1)))
            if spread < 38.0:
                uniform_edges.append(pos)

    if len(uniform_edges) < 4:
        all_meds = np.array(list(edge_medians.values()), dtype=np.float32)
        return np.median(all_meds, axis=0), set(), edge_medians

    # 2-means clustering on uniform edge flank colors
    u_colors = np.array(
        [np.median(np.concatenate([edge_samples[e][:2], edge_samples[e][5:]], axis=0), axis=0) for e in uniform_edges],
        dtype=np.float32,
    )
    # Initialize centroids with the darkest and brightest/farthest uniform edges
    lumas = u_colors @ np.array([0.299, 0.587, 0.114], dtype=np.float32)
    c0 = u_colors[int(np.argmin(lumas))].copy()
    c1 = u_colors[int(np.argmax(lumas))].copy()
    # Also try farthest pair in RGB space in case drawn line has similar luma but vivid hue
    d_from_c0 = np.linalg.norm(u_colors - c0, axis=1)
    c1_far = u_colors[int(np.argmax(d_from_c0))].copy()
    if float(np.linalg.norm(c1_far - c0)) > float(np.linalg.norm(c1 - c0)):
        c1 = c1_far

    labels = np.zeros(len(uniform_edges), dtype=np.int32)
    for _ in range(12):
        d0 = np.linalg.norm(u_colors - c0, axis=1)
        d1 = np.linalg.norm(u_colors - c1, axis=1)
        new_labels = (d1 < d0).astype(np.int32)
        if np.array_equal(new_labels, labels):
            break
        labels = new_labels
        if np.any(labels == 0):
            c0 = np.median(u_colors[labels == 0], axis=0)
        if np.any(labels == 1):
            c1 = np.median(u_colors[labels == 1], axis=0)

    cluster_dist = float(np.linalg.norm(c0 - c1))
    n0 = int(np.sum(labels == 0))
    n1 = int(np.sum(labels == 1))

    # If both clusters are close in color or one cluster is tiny (< 2 edges), no drawn path exists
    if cluster_dist < 42.0 or min(n0, n1) < 2:
        groove_rgb = np.median(u_colors, axis=0)
        return groove_rgb, set(), edge_medians

    # Decide which cluster is the drawn path vs the grid grooves using topology + brightness
    def cluster_path_score(cid: int, centroid: np.ndarray) -> float:
        edges_in = [uniform_edges[i] for i in range(len(uniform_edges)) if labels[i] == cid]
        deg: dict[tuple[int, int], int] = defaultdict(int)
        for e in edges_in:
            u, v = _edge_endpoints(e)
            deg[u] += 1
            deg[v] += 1
        if not deg:
            return -1e9
        branch_frac = sum(1 for d in deg.values() if d >= 3) / float(len(deg))
        luma = float(0.299 * centroid[0] + 0.587 * centroid[1] + 0.114 * centroid[2]) / 255.0
        mx = float(np.max(centroid))
        mn = float(np.min(centroid))
        sat = (mx - mn) / max(mx, 1.0)
        # Drawn path has LOW branching (nearly 0), HIGHER luma & saturation, and differs from cell_rgb
        diff_cell = float(np.linalg.norm(centroid - cell_rgb)) / 255.0
        return -3.0 * branch_frac + 1.4 * luma + 0.6 * sat + 0.4 * diff_cell

    s0 = cluster_path_score(0, c0)
    s1 = cluster_path_score(1, c1)
    drawn_cid = 1 if s1 > s0 else 0
    groove_rgb = c0 if drawn_cid == 1 else c1
    drawn_rgb = c1 if drawn_cid == 1 else c0

    # Verify drawn cluster really looks like a continuous bright/vivid path
    # (never broken edges matching cell_rgb, and never dark shadows/hexagons darker than groove!)
    if float(np.linalg.norm(drawn_rgb - cell_rgb)) < 32.0:
        return groove_rgb, set(), edge_medians
    drawn_luma = float(0.299 * drawn_rgb[0] + 0.587 * drawn_rgb[1] + 0.114 * drawn_rgb[2])
    groove_luma = float(0.299 * groove_rgb[0] + 0.587 * groove_rgb[1] + 0.114 * groove_rgb[2])
    d_sat = (float(np.max(drawn_rgb)) - float(np.min(drawn_rgb))) / max(float(np.max(drawn_rgb)), 1.0)
    g_sat = (float(np.max(groove_rgb)) - float(np.min(groove_rgb))) / max(float(np.max(groove_rgb)), 1.0)
    if drawn_luma < groove_luma + 16.0 and d_sat < g_sat + 0.25:
        return groove_rgb, set(), edge_medians

    drawn_edges: set[tuple[int, int]] = set()
    for pos, pts in edge_samples.items():
        # Count how many of the 7 points along the edge match drawn_rgb closer than groove_rgb
        d_drawn = np.linalg.norm(pts - drawn_rgb, axis=1)
        d_groove = np.linalg.norm(pts - groove_rgb, axis=1)
        # Require at least 6 of 7 points (full continuous stroke, not a start-bulb corner!)
        if int(np.sum((d_drawn < d_groove * 0.80) & (d_drawn < 48.0))) >= 6:
            drawn_edges.add(pos)

    if len(drawn_edges) < 2:
        return groove_rgb, set(), edge_medians

    return groove_rgb, drawn_edges, edge_medians


def _trace_detected_path(
    drawn_edges: set[tuple[int, int]],
    starts: frozenset[tuple[int, int]],
) -> list[list[int]]:
    """Recover an ordered alternating path `[v0, e0, v1, ...]` from detected drawn edges."""
    if not drawn_edges:
        return []
    adj: dict[tuple[int, int], list[tuple[tuple[int, int], tuple[int, int]]]] = defaultdict(list)
    for e in drawn_edges:
        u, v = _edge_endpoints(e)
        adj[u].append((e, v))
        adj[v].append((e, u))

    # Pick start vertex: prefer a known start bulb that touches drawn_edges, else a degree-1 endpoint
    start_v = None
    for s in sorted(starts):
        if s in adj:
            start_v = s
            break
    if start_v is None:
        deg1 = sorted(v for v, nbrs in adj.items() if len(nbrs) == 1)
        start_v = deg1[0] if deg1 else sorted(adj.keys())[0]

    path: list[list[int]] = [[start_v[0], start_v[1]]]
    visited_v = {start_v}
    used_e: set[tuple[int, int]] = set()
    cur = start_v
    while True:
        nxt = None
        for e, nb in adj[cur]:
            if e not in used_e and nb not in visited_v:
                nxt = (e, nb)
                break
        if nxt is None:
            break
        e, nb = nxt
        used_e.add(e)
        visited_v.add(nb)
        path.append([e[0], e[1]])
        path.append([nb[0], nb[1]])
        cur = nb
    return path if len(path) >= 3 else []


def _detect_starts_and_exits(
    arr: np.ndarray,
    width: int,
    height: int,
    x0: float,
    x1: float,
    y0: float,
    y1: float,
    cell_rgb: np.ndarray,
    groove_rgb: np.ndarray,
    drawn_edges: set[tuple[int, int]],
    pillar: bool,
    sym_enum: SymmetryType,
) -> tuple[frozenset[tuple[int, int]], frozenset[tuple[int, int]]]:
    """Detect start bulb(s) and exit stub(s) with clean defaults when ambiguous."""
    h_img, w_img, _ = arr.shape
    cw = (x1 - x0) / max(1, width)
    ch = (y1 - y0) / max(1, height)
    rad = max(6, int(round(min(cw, ch) * 0.22)))

    # Score every grid vertex for a large circular start bulb:
    # A start bulb fills a wide disk around the vertex with non-cell_rgb pixels!
    yy, xx = np.ogrid[-rad: rad + 1, -rad: rad + 1]
    ring_mask = (xx * xx + yy * yy <= rad * rad) & (xx * xx + yy * yy >= int((rad * 0.45) ** 2))

    bulb_scores: list[tuple[float, tuple[int, int]]] = []
    for gy in range(height + 1):
        py = int(round(y0 + gy * ch))
        for gx in range(width + 1):
            px = int(round(x0 + gx * cw))
            if px - rad < 0 or px + rad >= w_img or py - rad < 0 or py + rad >= h_img:
                continue
            patch = arr[py - rad: py + rad + 1, px - rad: px + rad + 1]
            ring_px = patch[ring_mask]
            # How much of the outer ring deviates strongly from cell_rgb?
            d_cell = np.linalg.norm(ring_px - cell_rgb, axis=1)
            fill = float(np.mean(d_cell > 35.0))
            bulb_scores.append((fill, (2 * gx, 2 * gy)))

    detected_starts: set[tuple[int, int]] = set()
    if bulb_scores:
        bulb_scores.sort(reverse=True)
        top_score, top_v = bulb_scores[0]
        med_score = float(np.median([s for s, _ in bulb_scores]))
        if top_score > max(0.68, med_score + 0.24):
            detected_starts.add(top_v)
            # Check if there's a second strong start bulb (e.g. symmetry puzzles)
            for sc, v in bulb_scores[1:4]:
                if sc > max(0.68, top_score - 0.08):
                    detected_starts.add(v)

    if not detected_starts:
        detected_starts = {(0, 2 * height)}

    # Detect exit stubs on outer perimeter vertices (or end of drawn_edges on perimeter)
    detected_exits: set[tuple[int, int]] = set()
    if drawn_edges:
        deg: dict[tuple[int, int], int] = defaultdict(int)
        for e in drawn_edges:
            u, v = _edge_endpoints(e)
            deg[u] += 1
            deg[v] += 1
        for v, d in deg.items():
            if d == 1 and v not in detected_starts:
                vx, vy = v
                if vx in (0, 2 * width) or vy in (0, 2 * height):
                    detected_exits.add(v)

    if not detected_exits:
        if sym_enum == SymmetryType.HORIZONTAL:
            detected_exits = {(0, 0), (0 if pillar else 2 * width, 0)}
        elif sym_enum == SymmetryType.VERTICAL:
            detected_exits = {(0 if pillar else 2 * width, 0), (0 if pillar else 2 * width, 2 * height)}
        elif sym_enum == SymmetryType.ROTATIONAL:
            detected_exits = {(0 if pillar else 2 * width, 2 * height), (0, 0)}
        elif sym_enum == SymmetryType.PILLAR_PARALLEL and pillar and width % 2 == 0:
            detected_exits = {(0, 0), (width, 0)}
        else:
            detected_exits = {(0 if pillar else 2 * width, 0)}

    return frozenset(detected_starts), frozenset(detected_exits)


def _detect_grid_features(
    arr: np.ndarray,
    width: int,
    height: int,
    xs: list[float],
    ys: list[float],
    cell_rgb: np.ndarray,
    groove_rgb: np.ndarray,
    drawn_edges: set[tuple[int, int]],
    symmetry: SymmetryType,
) -> tuple[list[tuple[int, int]], list[Hexagon]]:
    """Detect broken edges and isolated vertex/edge hexagons using per-line snapped coords."""
    ph, pw, _ = arr.shape
    cw = (xs[-1] - xs[0]) / max(1, width)
    ch = (ys[-1] - ys[0]) / max(1, height)
    bg_groove_diff = float(np.linalg.norm(groove_rgb - cell_rgb))

    drawn_vertices: set[tuple[int, int]] = set()
    for e in drawn_edges:
        u, v = _edge_endpoints(e)
        drawn_vertices.add(u)
        drawn_vertices.add(v)

    broken: list[tuple[int, int]] = []
    hexes: list[Hexagon] = []

    def check_isolated_hex(
        pos: tuple[int, int],
        px: float,
        py: float,
        flank_pts: list[tuple[float, float]],
        on_drawn: bool,
    ) -> bool:
        """Require local isolation: center dot MUST contrast sharply with flanking groove/line."""
        flank_rgbs = [_sample_median_rgb(arr, fx, fy, r=2) for fx, fy in flank_pts]
        local_line_rgb = np.median(np.array(flank_rgbs, dtype=np.float32), axis=0)

        # Inspect 11x11 neighborhood around exact grid point
        ix0 = max(0, int(round(px)) - 5)
        ix1 = min(pw, int(round(px)) + 6)
        iy0 = max(0, int(round(py)) - 5)
        iy1 = min(ph, int(round(py)) + 6)
        patch = arr[iy0:iy1, ix0:ix1].reshape(-1, 3)
        if len(patch) == 0:
            return False

        # Compute color distance of every pixel in the patch from the local flanking groove/line
        d_local = np.linalg.norm(patch - local_line_rgb, axis=1)
        d_cell = np.linalg.norm(patch - cell_rgb, axis=1)

        # 1. Vivid yellow/orange/cyan/blue hexagon (must differ from BOTH local groove/line AND cell_rgb)
        min_contrast = 68.0 if on_drawn else 50.0
        dot_mask = (d_local > min_contrast) & (d_cell > 45.0)
        if int(np.sum(dot_mask)) >= 8:
            dom = np.median(patch[dot_mask], axis=0)
            flank_dists = [float(np.linalg.norm(f_rgb - dom)) for f_rgb in flank_rgbs]
            if min(flank_dists) >= (58.0 if on_drawn else 42.0):
                mx = float(np.max(dom))
                mn = float(np.min(dom))
                sat = (mx - mn) / max(mx, 1.0)
                val = mx / 255.0
                cname = nearest_color_name((float(dom[0]), float(dom[1]), float(dom[2])))
                if sat > 0.45 and val > 0.45:
                    if symmetry != SymmetryType.NONE:
                        if cname in ("cyan", "blue"):
                            hexes.append(Hexagon(pos, LineColor.LINE_A))
                            return True
                        if cname == "yellow":
                            hexes.append(Hexagon(pos, LineColor.LINE_B))
                            return True
                    if cname in ("yellow", "orange"):
                        hexes.append(Hexagon(pos, LineColor.ANY))
                        return True

        # 2. Black / dark-grey hexagon dot:
        # On light-groove / dark-cell panels (like Quarry), dark hexagons can have almost the
        # SAME color as `cell_rgb`, so we MUST NOT require `d_cell > 45` here!
        # Require the exact 5x5 center to be clearly darker & lower-chroma than flanking groove/line,
        # NOT continuous with an outer dark bezel, and NOT a wide broken gap.
        center_rgb = _sample_median_rgb(arr, px, py, r=2)
        local_luma = float(0.299 * local_line_rgb[0] + 0.587 * local_line_rgb[1] + 0.114 * local_line_rgb[2])
        center_luma = float(0.299 * center_rgb[0] + 0.587 * center_rgb[1] + 0.114 * center_rgb[2])
        center_dist = float(np.linalg.norm(center_rgb - local_line_rgb))
        c_mx = float(np.max(center_rgb))
        c_mn = float(np.min(center_rgb))
        c_sat = (c_mx - c_mn) / max(c_mx, 1.0)
        flank_to_center = [float(np.linalg.norm(f_rgb - center_rgb)) for f_rgb in flank_rgbs]
        min_dark_contrast = 65.0 if on_drawn else 36.0
        if (
            local_luma > 55.0
            and center_luma < local_luma * 0.78
            and center_luma < 115.0
            and c_sat < 0.25
            and center_dist > min_dark_contrast
            and min(flank_to_center) > (50.0 if on_drawn else 30.0)
        ):
            gx_pos, gy_pos = pos
            # Only the 4 outer corner vertices can suffer from dark outer bezel clipping
            if gx_pos in (0, 2 * width) and gy_pos in (0, 2 * height):
                out_x = -12.0 if gx_pos == 0 else 12.0
                out_y = -12.0 if gy_pos == 0 else 12.0
                outer_rgb = _sample_median_rgb(arr, px + out_x, py + out_y, r=2)
                if float(np.linalg.norm(outer_rgb - center_rgb)) < 26.0:
                    return False
            if (gx_pos % 2 == 1) or (gy_pos % 2 == 1):
                if gx_pos % 2 == 1:
                    near_a = _sample_median_rgb(arr, px - cw * 0.20, py, r=2)
                    near_b = _sample_median_rgb(arr, px + cw * 0.20, py, r=2)
                else:
                    near_a = _sample_median_rgb(arr, px, py - ch * 0.20, r=2)
                    near_b = _sample_median_rgb(arr, px, py + ch * 0.20, r=2)
                near_ok = (
                    float(np.linalg.norm(near_a - local_line_rgb)) < 36.0
                    and float(np.linalg.norm(near_b - local_line_rgb)) < 36.0
                )
                if not near_ok and float(np.linalg.norm(center_rgb - cell_rgb)) < 24.0:
                    return False
            hexes.append(Hexagon(pos, LineColor.ANY))
            return True

        return False

    # 1. Vertices (even, even) -> check isolated vertex hexagons
    for gy in range(height + 1):
        py = ys[gy]
        for gx in range(width + 1):
            px = xs[gx]
            pos = (2 * gx, 2 * gy)
            flanks: list[tuple[float, float]] = []
            if gx > 0:
                flanks.append((px - (px - xs[gx - 1]) * 0.28, py))
            if gx < width:
                flanks.append((px + (xs[gx + 1] - px) * 0.28, py))
            if gy > 0:
                flanks.append((px, py - (py - ys[gy - 1]) * 0.28))
            if gy < height:
                flanks.append((px, py + (ys[gy + 1] - py) * 0.28))
            if flanks:
                check_isolated_hex(pos, px, py, flanks, on_drawn=(pos in drawn_vertices))

    # 2. Horizontal edges (odd, even)
    for gy in range(height + 1):
        py = ys[gy]
        for gx in range(width):
            pos = (2 * gx + 1, 2 * gy)
            lx0, lx1 = xs[gx], xs[gx + 1]
            ecw = lx1 - lx0
            px = 0.5 * (lx0 + lx1)
            on_drawn = pos in drawn_edges
            flanks = [(lx0 + 0.22 * ecw, py), (lx0 + 0.78 * ecw, py)]
            if check_isolated_hex(pos, px, py, flanks, on_drawn=on_drawn):
                continue
            if not on_drawn and bg_groove_diff >= 18.0:
                mid_rgb = _sample_median_rgb(arr, px, py, r=3)
                d_cell = float(np.linalg.norm(mid_rgb - cell_rgb))
                d_groove = float(np.linalg.norm(mid_rgb - groove_rgb))
                # A real broken edge has intact groove stubs near BOTH ends (0.14 & 0.86)
                # and a clean cell-colored gap only in the middle (prevents misaligned lines
                # from ever producing a row of fake broken edges!).
                if d_cell < bg_groove_diff * 0.30 and d_groove > bg_groove_diff * 0.68:
                    end_a = _sample_median_rgb(arr, lx0 + 0.14 * ecw, py, r=2)
                    end_b = _sample_median_rgb(arr, lx0 + 0.86 * ecw, py, r=2)
                    if (
                        float(np.linalg.norm(end_a - groove_rgb)) < bg_groove_diff * 0.55
                        and float(np.linalg.norm(end_b - groove_rgb)) < bg_groove_diff * 0.55
                    ):
                        broken.append(pos)

    # 3. Vertical edges (even, odd)
    for gy in range(height):
        ly0, ly1 = ys[gy], ys[gy + 1]
        ech = ly1 - ly0
        py = 0.5 * (ly0 + ly1)
        for gx in range(width + 1):
            pos = (2 * gx, 2 * gy + 1)
            px = xs[gx]
            on_drawn = pos in drawn_edges
            flanks = [(px, ly0 + 0.22 * ech), (px, ly0 + 0.78 * ech)]
            if check_isolated_hex(pos, px, py, flanks, on_drawn=on_drawn):
                continue
            if not on_drawn and bg_groove_diff >= 18.0:
                mid_rgb = _sample_median_rgb(arr, px, py, r=3)
                d_cell = float(np.linalg.norm(mid_rgb - cell_rgb))
                d_groove = float(np.linalg.norm(mid_rgb - groove_rgb))
                if d_cell < bg_groove_diff * 0.30 and d_groove > bg_groove_diff * 0.68:
                    end_a = _sample_median_rgb(arr, px, ly0 + 0.14 * ech, r=2)
                    end_b = _sample_median_rgb(arr, px, ly0 + 0.86 * ech, r=2)
                    if (
                        float(np.linalg.norm(end_a - groove_rgb)) < bg_groove_diff * 0.55
                        and float(np.linalg.norm(end_b - groove_rgb)) < bg_groove_diff * 0.55
                    ):
                        broken.append(pos)

    return broken, hexes


def _extract_edge_vertex_patch(
    warped: Image.Image,
    px: float,
    py: float,
    cw: float,
    ch: float,
    *,
    rotate_90: bool = False,
    size: int = 32,
) -> np.ndarray:
    """Extract a 32x32 RGB patch centered at `(px, py)` spanning ~0.72 cell pitch."""
    arr = np.asarray(warped, dtype=np.uint8)
    h, w, _ = arr.shape
    half = max(10, int(round(min(cw, ch) * 0.36)))
    cx = int(round(px))
    cy = int(round(py))
    x0, x1 = cx - half, cx + half
    y0, y1 = cy - half, cy + half

    # Pad with edge pixels if window extends outside [0, w) x [0, h)
    pad_l = max(0, -x0)
    pad_t = max(0, -y0)
    pad_r = max(0, x1 - w)
    pad_b = max(0, y1 - h)
    sub = arr[max(0, y0): min(h, y1), max(0, x0): min(w, x1)]
    if pad_l or pad_t or pad_r or pad_b:
        sub = np.pad(sub, ((pad_t, pad_b), (pad_l, pad_r), (0, 0)), mode="edge")
    if rotate_90:
        sub = np.rot90(sub, k=1)
    patch_img = Image.fromarray(sub).resize((size, size), Image.Resampling.BILINEAR)
    return np.asarray(patch_img, dtype=np.float32)


def _detect_grid_features_cnn(
    warped: Image.Image,
    width: int,
    height: int,
    xs: list[float],
    ys: list[float],
    cell_rgb: np.ndarray,
    groove_rgb: np.ndarray,
    drawn_edges: set[tuple[int, int]],
    symmetry: SymmetryType,
    edge_weights: dict[str, np.ndarray],
) -> tuple[list[tuple[int, int]], list[Hexagon], set[tuple[int, int]]]:
    """Batch-classify all vertices & edges via pure-numpy `edge_cnn.npz`."""
    cw = (xs[-1] - xs[0]) / max(1, width)
    ch = (ys[-1] - ys[0]) / max(1, height)

    drawn_vertices: set[tuple[int, int]] = set()
    for e in drawn_edges:
        u, v = _edge_endpoints(e)
        drawn_vertices.add(u)
        drawn_vertices.add(v)

    items: list[tuple[tuple[int, int], bool]] = []  # (pos, is_vertex)
    patches: list[np.ndarray] = []

    # Vertices (even, even)
    for gy in range(height + 1):
        py = ys[gy]
        for gx in range(width + 1):
            items.append(((2 * gx, 2 * gy), True))
            patches.append(_extract_edge_vertex_patch(warped, xs[gx], py, cw, ch, rotate_90=False, size=32))

    # Horizontal edges (odd, even)
    for gy in range(height + 1):
        py = ys[gy]
        for gx in range(width):
            items.append(((2 * gx + 1, 2 * gy), False))
            patches.append(
                _extract_edge_vertex_patch(warped, 0.5 * (xs[gx] + xs[gx + 1]), py, cw, ch, rotate_90=False, size=32)
            )

    # Vertical edges (even, odd) -> rotate 90 deg to match horizontal training orientation
    for gy in range(height):
        py = 0.5 * (ys[gy] + ys[gy + 1])
        for gx in range(width + 1):
            items.append(((2 * gx, 2 * gy + 1), False))
            patches.append(_extract_edge_vertex_patch(warped, xs[gx], py, cw, ch, rotate_90=True, size=32))

    preds = predict_edges_batch(np.stack(patches, axis=0), cell_rgb, groove_rgb, weights=edge_weights)
    assert preds is not None

    broken: list[tuple[int, int]] = []
    hexes: list[Hexagon] = []
    cnn_starts: set[tuple[int, int]] = set()

    for (pos, is_vertex), pred in zip(items, preds):
        lbl = str(pred["label"])
        conf = float(pred["confidence"])
        on_drawn = (pos in drawn_vertices) if is_vertex else (pos in drawn_edges)

        if lbl == "start" and is_vertex and conf >= 0.75:
            cnn_starts.add(pos)
            continue

        if lbl == "broken" and not is_vertex and not on_drawn and conf >= 0.80:
            broken.append(pos)
            continue

        if lbl == "hex_black":
            min_c = 0.90 if on_drawn else 0.72
            if conf >= min_c:
                hexes.append(Hexagon(pos, LineColor.ANY))
            continue

        if lbl == "hex_yellow":
            min_c = 0.92 if on_drawn else 0.72
            if conf >= min_c:
                lc = LineColor.LINE_B if symmetry != SymmetryType.NONE else LineColor.ANY
                hexes.append(Hexagon(pos, lc))
            continue

        if lbl == "hex_cyan":
            if symmetry != SymmetryType.NONE and conf >= (0.92 if on_drawn else 0.75):
                hexes.append(Hexagon(pos, LineColor.LINE_A))
            continue

    return broken, hexes, cnn_starts


def _extract_cell_crop(
    warped: Image.Image,
    width: int,
    height: int,
    x0: float,
    x1: float,
    y0: float,
    y1: float,
    cx: int,
    cy: int,
    size: int = 40,
    inset: float = 0.16,
) -> tuple[np.ndarray, np.ndarray]:
    """Extract cell RGB crop `(size, size, 3)` and robust `local_bg` RGB."""
    pw, ph = warped.size
    cw = (x1 - x0) / max(1, width)
    ch = (y1 - y0) / max(1, height)
    pad_x = cw * inset
    pad_y = ch * inset
    bx0 = max(0, int(round(x0 + cx * cw + pad_x)))
    by0 = max(0, int(round(y0 + cy * ch + pad_y)))
    bx1 = min(pw, max(bx0 + 6, int(round(x0 + (cx + 1) * cw - pad_x))))
    by1 = min(ph, max(by0 + 6, int(round(y0 + (cy + 1) * ch - pad_y))))
    crop = warped.crop((bx0, by0, bx1, by1)).resize((size, size), Image.Resampling.BILINEAR)
    arr = np.asarray(crop, dtype=np.float32)

    # Compute local background from an inner ring 3px inside the crop border
    m = max(2, size // 12)
    ring = np.concatenate(
        [
            arr[m, m:-m],
            arr[-m - 1, m:-m],
            arr[m:-m, m],
            arr[m:-m, -m - 1],
        ],
        axis=0,
    )
    local_bg = np.median(ring, axis=0).astype(np.float32)
    return arr, local_bg


def _parse_polyomino_shape(
    crop_hi: np.ndarray,
    local_bg: np.ndarray,
    *,
    is_rotatable: bool,
    is_negative: bool,
) -> tuple[tuple[tuple[int, int], ...], bool]:
    """Extract exact `(dx, dy)` sub-block coordinates from a 64x64 polyomino cell crop.

    Returns `(normalized_shape, parsed_cleanly)`.
    """
    h, w, _ = crop_hi.shape
    dist = np.linalg.norm(crop_hi - local_bg[None, None, :], axis=2)

    # Focus strictly inside the cell interior to exclude edge bleed
    margin = max(4, h // 10)
    inner_dist = dist[margin: h - margin, margin: w - margin]
    max_d = float(np.percentile(inner_dist, 98))
    if max_d < 32.0:
        return ((0, 0), (1, 0)), False

    thr = max(34.0, max_d * 0.48)
    raw_mask = dist > thr

    # Drop components touching the crop outer edge (groove / drawn-line bleed)
    labeled, n_raw = ndimage.label(raw_mask)
    mask = np.zeros_like(raw_mask)
    for lbl in range(1, n_raw + 1):
        cm = labeled == lbl
        if int(np.sum(cm)) < 8:
            continue
        if cm[0, :].any() or cm[-1, :].any() or cm[:, 0].any() or cm[:, -1].any():
            continue
        mask |= cm

    if int(np.sum(mask)) < 12:
        return ((0, 0), (1, 0)), False

    # Hollow negative blue polyominoes -> fill hollow interiors into solid sub-squares first!
    if is_negative:
        mask = ndimage.binary_fill_holes(mask)

    # De-tilt if rotatable (search angle that maximizes axis-aligned projection sharpness)
    best_mask = mask
    if is_rotatable:
        best_energy = -1.0
        for ang in list(range(-24, -9, 2)) + list(range(10, 25, 2)):
            rot = ndimage.rotate(mask.astype(np.float32), ang, reshape=False, order=1) > 0.45
            proj_x = rot.sum(axis=0).astype(np.float32)
            proj_y = rot.sum(axis=1).astype(np.float32)
            energy = float(np.sum(proj_x * proj_x) + np.sum(proj_y * proj_y))
            if energy > best_energy:
                best_energy = energy
                best_mask = rot
    else:
        best_energy = -1.0
        for ang in (-3, -1, 0, 1, 3):
            rot = mask if ang == 0 else (ndimage.rotate(mask.astype(np.float32), ang, reshape=False, order=1) > 0.45)
            proj_x = rot.sum(axis=0).astype(np.float32)
            proj_y = rot.sum(axis=1).astype(np.float32)
            energy = float(np.sum(proj_x * proj_x) + np.sum(proj_y * proj_y))
            if energy > best_energy:
                best_energy = energy
                best_mask = rot

    # Extract separated sub-squares
    lbl_blocks, n_blocks = ndimage.label(best_mask)
    blocks: list[tuple[float, float, float, float, int]] = []
    for lbl in range(1, n_blocks + 1):
        ys, xs = np.where(lbl_blocks == lbl)
        area = len(xs)
        if area < 9:
            continue
        bw = float(xs.max() - xs.min() + 1)
        bh = float(ys.max() - ys.min() + 1)
        blocks.append((float(xs.mean()), float(ys.mean()), bw, bh, area))

    if not blocks:
        return ((0, 0), (1, 0)), False

    # Case A: Clear separated sub-squares (the standard Witness look!)
    if len(blocks) >= 2:
        med_sz = float(np.median([0.5 * (b[2] + b[3]) for b in blocks]))
        # Estimate grid pitch from adjacent axis-aligned pairs
        pitches: list[float] = []
        for i in range(len(blocks)):
            for j in range(i + 1, len(blocks)):
                dx = abs(blocks[i][0] - blocks[j][0])
                dy = abs(blocks[i][1] - blocks[j][1])
                if dx > med_sz * 0.7 and dy < med_sz * 0.55 and dx < med_sz * 2.1:
                    pitches.append(dx)
                elif dy > med_sz * 0.7 and dx < med_sz * 0.55 and dy < med_sz * 2.1:
                    pitches.append(dy)
        pitch = float(np.median(pitches)) if pitches else med_sz * 1.28
        pitch = max(4.0, pitch)

        min_cx = min(b[0] for b in blocks)
        min_cy = min(b[1] for b in blocks)
        coords: set[tuple[int, int]] = set()
        for cx_b, cy_b, bw, bh, _ in blocks:
            # Handle occasional merged 2x1 or 1x2 sub-block pair
            nx = max(1, int(round(bw / pitch)))
            ny = max(1, int(round(bh / pitch)))
            if nx == 1 and ny == 1:
                gx = int(round((cx_b - min_cx) / pitch))
                gy = int(round((cy_b - min_cy) / pitch))
                coords.add((gx, gy))
            else:
                x_left = cx_b - (bw - med_sz) / 2.0
                y_top = cy_b - (bh - med_sz) / 2.0
                for ix in range(nx):
                    for iy in range(ny):
                        gx = int(round((x_left + ix * pitch - min_cx) / pitch))
                        gy = int(round((y_top + iy * pitch - min_cy) / pitch))
                        coords.add((gx, gy))

        if 1 <= len(coords) <= 7:
            mx = min(p[0] for p in coords)
            my = min(p[1] for p in coords)
            norm = tuple(sorted((p[0] - mx, p[1] - my) for p in coords))
            if max(p[0] for p in norm) <= 4 and max(p[1] for p in norm) <= 4:
                return norm, True

    # Case B: Single component (either a 1x1 monomino or blurred/merged sub-blocks)
    _, _, bw, bh, area = blocks[0]
    aspect = max(bw, bh) / max(1.0, min(bw, bh))
    extent = area / max(1.0, bw * bh)
    if aspect < 1.35 and extent > 0.68:
        # Check if 1x1 monomino (small) vs 2x2 square (large)
        if max(bw, bh) < h * 0.34:
            return ((0, 0),), True
        return ((0, 0), (1, 0), (0, 1), (1, 1)), False
    if aspect >= 1.5 and extent > 0.65:
        n_len = max(2, min(4, int(round(aspect))))
        if bw >= bh:
            return tuple((i, 0) for i in range(n_len)), True
        return tuple((0, i) for i in range(n_len)), True

    return ((0, 0), (1, 0)), False


def _fallback_classify_cell(crop: np.ndarray, local_bg: np.ndarray) -> dict[str, Any]:
    """Simple fallback used only if `models/cell_cnn.npz` is absent."""
    inner = crop[7:33, 7:33, :]
    dist = np.linalg.norm(inner - local_bg[None, None, :], axis=2)
    mask = dist > 46.0
    if float(np.mean(mask)) < 0.05:
        return {"label": "empty", "confidence": 0.9, "color": "black", "second_label": "square", "second_confidence": 0.05}
    dom = np.median(inner[mask], axis=0)
    cname = nearest_color_name((float(dom[0]), float(dom[1]), float(dom[2])))
    return {"label": "square", "confidence": 0.55, "color": cname, "second_label": "empty", "second_confidence": 0.2}


def recognize_panel(
    image_bytes: bytes,
    *,
    corners: list[list[float]] | None = None,
    width: int | None = None,
    height: int | None = None,
    pillar: bool = False,
    symmetry: str = "none",
    keep_path: bool = False,
) -> dict[str, Any]:
    """Warp screenshot, strip drawn paths, classify all symbols via pure-numpy CNN + poly parser."""
    img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
    used_corners = corners if (corners and len(corners) == 4) else detect_panel_quad(img)
    warped = warp_panel(img, used_corners, out_size=512)
    est_w, est_h, xs, ys = estimate_grid_lines(warped, width, height)
    x0, x1, y0, y1 = xs[0], xs[-1], ys[0], ys[-1]

    arr = np.asarray(warped, dtype=np.float32)
    cw = (x1 - x0) / max(1, est_w)
    ch = (y1 - y0) / max(1, est_h)

    # Sample cell background from quarter-points so centered symbols never hijack cell_rgb
    cell_samples = [
        arr[
            max(0, min(511, int(round(y0 + (cy + fy) * ch)))),
            max(0, min(511, int(round(x0 + (cx + fx) * cw)))),
        ]
        for cy in range(est_h)
        for cx in range(est_w)
        for fx, fy in ((0.22, 0.22), (0.78, 0.22), (0.22, 0.78), (0.78, 0.78))
    ]
    cell_rgb = np.median(np.asarray(cell_samples, dtype=np.float32), axis=0)

    # Stage 1A: Separate grid grooves from continuous drawn paths (solved lines)
    groove_rgb, drawn_edges, _ = _detect_drawn_edges_and_groove(
        arr, est_w, est_h, x0, x1, y0, y1, cell_rgb
    )

    sym_enum = SymmetryType(symmetry)
    if sym_enum == SymmetryType.PILLAR_PARALLEL and (not pillar or est_w % 2 != 0):
        sym_enum = SymmetryType.NONE

    # Stage 1B: Detect starts & exits + trace optional drawn path
    starts, exits = _detect_starts_and_exits(
        arr, est_w, est_h, x0, x1, y0, y1, cell_rgb, groove_rgb, drawn_edges, pillar, sym_enum
    )
    detected_path = _trace_detected_path(drawn_edges, starts) if drawn_edges else []

    # Stage 1C: Detect hexagons, broken edges & start bulbs via pure-numpy edge CNN (fallback to geometric)
    edge_weights = load_edge_cnn_weights()
    if edge_weights is not None:
        broken_list, hex_list, cnn_starts = _detect_grid_features_cnn(
            warped, est_w, est_h, xs, ys, cell_rgb, groove_rgb, drawn_edges, sym_enum, edge_weights
        )
        cnn_starts -= set(exits)
        if cnn_starts and len(cnn_starts) <= 2:
            starts = frozenset(cnn_starts)
    else:
        broken_list, hex_list = _detect_grid_features(
            arr, est_w, est_h, xs, ys, cell_rgb, groove_rgb, drawn_edges, sym_enum
        )
    if pillar:
        grid_w = 2 * est_w
        broken_list = [b for b in broken_list if b[0] < grid_w]
        hex_list = [h for h in hex_list if h.pos[0] < grid_w]

    # Stage 2: Extract 40x40 cell crops and run batch pure-numpy CNN inference
    crops_40: list[np.ndarray] = []
    local_bgs: list[np.ndarray] = []
    cell_coords: list[tuple[int, int]] = []
    for cy in range(est_h):
        for cx in range(est_w):
            c40, lbg = _extract_cell_crop(warped, est_w, est_h, x0, x1, y0, y1, cx, cy, size=40, inset=0.16)
            # If local_bg drifted far from panel cell_rgb (e.g. huge symbol touching ring), blend safely
            if float(np.linalg.norm(lbg - cell_rgb)) > 48.0:
                lbg = cell_rgb.copy()
            crops_40.append(c40)
            local_bgs.append(lbg)
            cell_coords.append((cx, cy))

    weights = load_cnn_weights()
    if weights is not None and crops_40:
        preds = predict_cells_batch(np.stack(crops_40, axis=0), np.stack(local_bgs, axis=0), weights=weights)
        engine_name = "cnn_v2"
    else:
        preds = [_fallback_classify_cell(c, b) for c, b in zip(crops_40, local_bgs)]
        engine_name = "fallback"

    squares: list[Square] = []
    stars: list[Star] = []
    triangles: list[Triangle] = []
    polyominoes: list[Polyomino] = []
    negations: list[Negation] = []
    low_confidence: list[dict[str, Any]] = []
    warnings: list[str] = []

    if drawn_edges:
        if keep_path and detected_path:
            warnings.append(f"已检测并保留面板上的已画路径（共 {len(drawn_edges)} 条边），同时自动排除了路径干扰")
        else:
            warnings.append(f"已自动剥离面板上的已通关亮线（共 {len(drawn_edges)} 条边），防止产生假六边形")

    # High-precision "abstain when unsure" thresholds
    ACCEPT_THRESH = 0.76
    REVIEW_THRESH = 0.45

    assert preds is not None
    for (cx, cy), pred, lbg in zip(cell_coords, preds, local_bgs):
        label = str(pred["label"])
        conf = float(pred["confidence"])
        color_name = str(pred["color"])
        pos = (2 * cx + 1, 2 * cy + 1)

        if label == "empty":
            # Only flag an empty cell if non-empty runner-up is suspiciously strong
            if float(pred.get("second_confidence", 0.0)) > 0.35 and conf < 0.62:
                sec = str(pred.get("second_label", "square"))
                low_confidence.append(
                    {"pos": [pos[0], pos[1]], "label": sec, "color": color_name, "confidence": round(1.0 - conf, 3), "abstained": True}
                )
                warnings.append(f"格子 ({cx},{cy}) 疑似{_LABEL_ZH.get(sec, sec)}但置信度较低，已留空请人工确认")
            continue

        # Abstain on medium-confidence predictions: DO NOT pollute the board with junk symbols!
        if conf < REVIEW_THRESH:
            continue
        if conf < ACCEPT_THRESH:
            low_confidence.append(
                {"pos": [pos[0], pos[1]], "label": label, "color": color_name, "confidence": round(conf, 3), "abstained": True}
            )
            warnings.append(
                f"格子 ({cx},{cy}) 疑似{_LABEL_ZH.get(label, label)} ({int(conf * 100)}%)，置信度不足已留空，请核对"
            )
            continue

        # High confidence -> emit clean symbol
        if label == "square":
            squares.append(Square(pos, color_name))
        elif label == "star":
            stars.append(Star(pos, color_name))
        elif label.startswith("triangle_"):
            triangles.append(Triangle(pos, int(label.split("_")[1]), color="orange"))
        elif label == "negation":
            negations.append(Negation(pos, color=color_name if color_name in ("white", "black", "cyan") else "white"))
        elif label.startswith("poly_"):
            is_rot = label.endswith("_rot")
            is_neg = "_neg_" in label
            c64, _ = _extract_cell_crop(warped, est_w, est_h, x0, x1, y0, y1, cx, cy, size=64, inset=0.14)
            shape, clean = _parse_polyomino_shape(c64, lbg, is_rotatable=is_rot, is_negative=is_neg)
            poly_color = "blue" if is_neg else "yellow"
            polyominoes.append(Polyomino(pos, shape, rotatable=is_rot, negative=is_neg, color=poly_color))
            if not clean:
                low_confidence.append(
                    {"pos": [pos[0], pos[1]], "label": label, "color": poly_color, "confidence": round(conf * 0.75, 3)}
                )
                warnings.append(f"格子 ({cx},{cy}) 已识别为{_LABEL_ZH.get(label, '方块')}，请核对子块形状")

    puzzle = Puzzle(
        width=est_w,
        height=est_h,
        pillar=pillar,
        symmetry=sym_enum,
        starts=starts,
        exits=exits,
        broken_edges=frozenset(broken_list),
        hexagons=tuple(hex_list),
        squares=tuple(squares),
        stars=tuple(stars),
        triangles=tuple(triangles),
        polyominoes=tuple(polyominoes),
        negations=tuple(negations),
    )

    crop_box = (
        max(0, int(round(x0))),
        max(0, int(round(y0))),
        min(512, int(round(x1))),
        min(512, int(round(y1))),
    )
    aligned_overlay = warped.crop(crop_box).resize((512, 512), Image.Resampling.BICUBIC)

    return {
        "puzzle": puzzle.to_dict(),
        "corners": used_corners,
        "width": est_w,
        "height": est_h,
        "engine": engine_name,
        "drawn_edges_count": len(drawn_edges),
        "detected_path": detected_path if keep_path else [],
        "low_confidence": low_confidence,
        "warnings": warnings,
        "warped_data_url": _image_to_data_url(aligned_overlay),
    }
