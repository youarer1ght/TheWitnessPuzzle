"""Automated tests for the two-stage pure-numpy CNN vision engine."""

from __future__ import annotations

import io
import math

import numpy as np
from PIL import Image, ImageDraw

from witness_solver.vision import _parse_polyomino_shape, recognize_panel
from witness_solver.vision_cnn import load_cnn_weights, predict_cells_batch


def _render_synthetic_panel(
    width: int,
    height: int,
    bg_rgb: tuple[int, int, int],
    groove_rgb: tuple[int, int, int],
    *,
    drawn_edges: list[tuple[tuple[int, int], tuple[int, int]]] | None = None,
    drawn_rgb: tuple[int, int, int] = (245, 225, 40),
    symbols: list[dict] | None = None,
) -> bytes:
    """Render a clean synthetic Witness panel image for end-to-end vision tests."""
    size = 512
    margin = 36
    # Authentic dark bezel outside the grid, cell interior color inside the grid
    img = Image.new("RGB", (size, size), (28, 30, 34))
    draw = ImageDraw.Draw(img)
    draw.rectangle([margin, margin, size - margin, size - margin], fill=bg_rgb)
    cw = (size - 2 * margin) / width
    ch = (size - 2 * margin) / height
    gw = max(8, int(round(min(cw, ch) * 0.14)))

    # Draw grid grooves
    for gy in range(height + 1):
        y = int(round(margin + gy * ch))
        draw.line([(margin, y), (size - margin, y)], fill=groove_rgb, width=gw)
    for gx in range(width + 1):
        x = int(round(margin + gx * cw))
        draw.line([(x, margin), (x, size - margin)], fill=groove_rgb, width=gw)

    # Start bulb at bottom-left
    sx, sy = margin, size - margin
    br = int(gw * 1.4)
    start_col = drawn_rgb if drawn_edges else groove_rgb
    draw.ellipse([sx - br, sy - br, sx + br, sy + br], fill=start_col)

    # Optional drawn path
    for (x0, y0), (x1, y1) in drawn_edges or []:
        p0 = (int(round(margin + x0 * cw)), int(round(margin + y0 * ch)))
        p1 = (int(round(margin + x1 * cw)), int(round(margin + y1 * ch)))
        draw.line([p0, p1], fill=drawn_rgb, width=gw)

    # Draw symbols
    for sym in symbols or []:
        kind = sym["kind"]
        cx = margin + (sym["cx"] + 0.5) * cw
        cy = margin + (sym["cy"] + 0.5) * ch
        col = sym["rgb"]
        if kind == "square":
            r = min(cw, ch) * 0.22
            draw.rounded_rectangle([cx - r, cy - r, cx + r, cy + r], radius=r * 0.35, fill=col)
        elif kind == "star":
            r_out = min(cw, ch) * 0.26
            r_in = r_out * 0.62
            pts = [
                (cx + math.cos(i * math.pi / 8) * (r_out if i % 2 == 0 else r_in),
                 cy + math.sin(i * math.pi / 8) * (r_out if i % 2 == 0 else r_in))
                for i in range(16)
            ]
            draw.polygon(pts, fill=col)
        elif kind == "triangle":
            cnt = sym.get("count", 2)
            th = min(cw, ch) * 0.20
            tw = th * 1.05
            gap = th * 0.22
            offsets = [0.0] if cnt == 1 else ([-0.5 * (tw + gap), 0.5 * (tw + gap)] if cnt == 2 else [-(tw + gap), 0.0, (tw + gap)])
            for dx in offsets:
                tx = cx + dx
                draw.polygon([(tx, cy - th * 0.55), (tx - tw * 0.5, cy + th * 0.45), (tx + tw * 0.5, cy + th * 0.45)], fill=col)
        elif kind == "poly":
            shape = sym["shape"]
            rot = sym.get("rotatable", False)
            neg = sym.get("negative", False)
            layer = Image.new("RGBA", (size, size), (0, 0, 0, 0))
            ld = ImageDraw.Draw(layer)
            xs = [p[0] for p in shape]
            ys = [p[1] for p in shape]
            sw = max(xs) - min(xs) + 1
            sh = max(ys) - min(ys) + 1
            pitch = min(cw, ch) * 0.16
            gap = pitch * 0.22
            ssz = pitch - gap
            x_s = cx - (sw * pitch - gap) / 2.0
            y_s = cy - (sh * pitch - gap) / 2.0
            for px, py in shape:
                bx0, by0 = x_s + px * pitch, y_s + py * pitch
                if neg:
                    ld.rectangle([bx0, by0, bx0 + ssz, by0 + ssz], outline=(*col, 255), width=max(2, int(ssz * 0.25)))
                else:
                    ld.rectangle([bx0, by0, bx0 + ssz, by0 + ssz], fill=(*col, 255))
            if rot:
                layer = layer.rotate(18.0, resample=Image.Resampling.BICUBIC, center=(cx, cy))
            img = Image.alpha_composite(img.convert("RGBA"), layer).convert("RGB")
            draw = ImageDraw.Draw(img)

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_cnn_weights_load_and_predict():
    weights = load_cnn_weights()
    assert weights is not None, "Expected folded pure-numpy weights at models/cell_cnn.npz"
    blank = np.full((2, 40, 40, 3), 120.0, dtype=np.float32)
    bgs = np.full((2, 3), 120.0, dtype=np.float32)
    preds = predict_cells_batch(blank, bgs, weights=weights)
    assert preds is not None and len(preds) == 2
    assert preds[0]["label"] == "empty" and preds[0]["confidence"] > 0.90


def test_recognize_swamp_with_drawn_line_and_rotatable_hollow_polyominoes():
    # 3x3 olive-green panel with bright yellow drawn path, a rotatable yellow L-tetromino,
    # a hollow blue monomino, a purple star, and a 2-triangle cell.
    raw = _render_synthetic_panel(
        3,
        3,
        bg_rgb=(112, 130, 28),
        groove_rgb=(162, 168, 94),
        drawn_edges=[((0, 3), (1, 3)), ((1, 3), (1, 2)), ((1, 2), (2, 2)), ((2, 2), (2, 1)), ((2, 1), (3, 1)), ((3, 1), (3, 0))],
        drawn_rgb=(245, 224, 34),
        symbols=[
            {"kind": "poly", "cx": 0, "cy": 2, "rgb": (244, 198, 28), "shape": ((0, 0), (0, 1), (1, 1)), "rotatable": True, "negative": False},
            {"kind": "poly", "cx": 2, "cy": 2, "rgb": (52, 128, 238), "shape": ((0, 0), (1, 0)), "rotatable": False, "negative": True},
            {"kind": "star", "cx": 0, "cy": 0, "rgb": (176, 86, 232)},
            {"kind": "triangle", "cx": 2, "cy": 0, "rgb": (242, 134, 32), "count": 2},
        ],
    )
    res = recognize_panel(raw, corners=[[0.0, 0.0], [1.0, 0.0], [1.0, 1.0], [0.0, 1.0]], width=3, height=3, keep_path=True)
    p = res["puzzle"]
    assert res["engine"] == "cnn_v2"
    assert res["drawn_edges_count"] == 6
    assert len(res["detected_path"]) == 13
    # Zero false hexagons along the bright yellow drawn line!
    assert len(p["hexagons"]) == 0
    assert len(p["stars"]) == 1 and p["stars"][0]["pos"] == [1, 1]
    assert len(p["triangles"]) == 1 and p["triangles"][0]["count"] == 2
    assert len(p["polyominoes"]) == 2
    by_pos = {tuple(x["pos"]): x for x in p["polyominoes"]}
    assert by_pos[(1, 5)]["rotatable"] is True and by_pos[(1, 5)]["negative"] is False
    assert by_pos[(5, 5)]["negative"] is True and by_pos[(5, 5)]["rotatable"] is False
    assert len(by_pos[(5, 5)]["shape"]) == 2
