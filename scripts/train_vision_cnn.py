"""Synthetic dataset generator & PyTorch trainer for Witness cell symbol CNN.

Run from the repository root in any Python environment with PyTorch installed
(uses CUDA GPU automatically when available, otherwise falls back to CPU):
    python scripts/train_vision_cnn.py

Outputs a folded pure-numpy weights file:
    src/witness_solver/models/cell_cnn.npz

So the runtime `witness_solver` web app needs ZERO PyTorch dependencies!
"""

from __future__ import annotations

import math
import random
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter
import torch
import torch.nn as nn
import torch.nn.functional as F
from torch.utils.data import DataLoader, TensorDataset

# Ordered class vocabularies (MUST match vision_cnn.py!)
CELL_CLASSES: tuple[str, ...] = (
    "empty",
    "square",
    "star",
    "triangle_1",
    "triangle_2",
    "triangle_3",
    "negation",
    "poly_pos_fixed",
    "poly_pos_rot",
    "poly_neg_fixed",
    "poly_neg_rot",
)

COLOR_CLASSES: tuple[str, ...] = (
    "black",
    "white",
    "yellow",
    "orange",
    "purple",
    "cyan",
    "blue",
    "green",
    "red",
)

COLOR_RGB: dict[str, tuple[int, int, int]] = {
    "black": (20, 24, 30),
    "white": (240, 242, 246),
    "yellow": (244, 198, 28),
    "orange": (242, 134, 32),
    "purple": (176, 86, 232),
    "cyan": (38, 214, 228),
    "blue": (52, 128, 238),
    "green": (54, 198, 122),
    "red": (232, 76, 76),
}

# Realistic Witness panel (cell_bg, groove_rgb, drawn_line_rgb) palettes
PANEL_THEMES: list[tuple[tuple[int, int, int], tuple[int, int, int], tuple[int, int, int]]] = [
    ((118, 118, 120), (54, 54, 58), (242, 242, 240)),      # Grey / Symmetry
    ((72, 74, 74), (100, 140, 130), (240, 246, 245)),      # Quarry dark-cell + teal-groove
    ((56, 72, 212), (20, 24, 115), (96, 170, 250)),        # Quarry / Town blue
    ((116, 134, 24), (168, 174, 96), (242, 224, 36)),      # Swamp green-yellow
    ((136, 116, 46), (72, 60, 24), (246, 218, 72)),        # Desert sand
    ((46, 82, 56), (22, 42, 28), (235, 242, 215)),         # Shady Trees / Jungle
    ((154, 96, 42), (76, 44, 18), (250, 232, 165)),        # Treehouse orange-wood
    ((82, 86, 94), (30, 34, 42), (245, 245, 250)),         # Mountain dark slate
    ((168, 164, 154), (88, 86, 80), (252, 252, 248)),      # Light stone
    ((96, 48, 108), (44, 20, 52), (238, 196, 248)),        # Bunker purple
    ((138, 52, 52), (62, 22, 24), (246, 210, 200)),        # Greenhouse red-tinted
    ((42, 114, 122), (18, 54, 60), (210, 248, 252)),       # Coastal cyan-teal
    ((66, 66, 74), (26, 26, 32), (250, 186, 42)),          # Keep dark + gold line
]

# Diverse polyomino shapes (1..5 cells)
POLY_SHAPES: list[tuple[tuple[int, int], ...]] = [
    ((0, 0),),
    ((0, 0), (1, 0)),
    ((0, 0), (0, 1)),
    ((0, 0), (1, 0), (2, 0)),
    ((0, 0), (0, 1), (0, 2)),
    ((0, 0), (1, 0), (0, 1)),
    ((0, 0), (1, 0), (1, 1)),
    ((0, 0), (0, 1), (1, 1)),
    ((1, 0), (0, 1), (1, 1)),
    ((0, 0), (1, 0), (2, 0), (3, 0)),
    ((0, 0), (0, 1), (0, 2), (0, 3)),
    ((0, 0), (1, 0), (0, 1), (1, 1)),
    ((0, 0), (0, 1), (0, 2), (1, 2)),
    ((0, 0), (1, 0), (0, 1), (0, 2)),
    ((0, 0), (1, 0), (1, 1), (1, 2)),
    ((1, 0), (1, 1), (1, 2), (0, 2)),
    ((0, 0), (1, 0), (2, 0), (0, 1)),
    ((0, 0), (1, 0), (2, 0), (2, 1)),
    ((0, 0), (0, 1), (1, 1), (2, 1)),
    ((2, 0), (0, 1), (1, 1), (2, 1)),
    ((0, 0), (1, 0), (2, 0), (1, 1)),
    ((1, 0), (0, 1), (1, 1), (2, 1)),
    ((0, 0), (0, 1), (0, 2), (1, 1)),
    ((1, 0), (1, 1), (1, 2), (0, 1)),
    ((0, 0), (1, 0), (1, 1), (2, 1)),
    ((1, 0), (2, 0), (0, 1), (1, 1)),
    ((0, 0), (0, 1), (1, 1), (1, 2)),
    ((1, 0), (1, 1), (0, 1), (0, 2)),
    ((0, 0), (1, 0), (2, 0), (0, 1), (2, 1)),  # U-pentomino
    ((1, 0), (0, 1), (1, 1), (2, 1), (1, 2)),  # Plus-pentomino
]


def _jitter_rgb(rgb: tuple[int, int, int], amount: float, rng: random.Random) -> tuple[int, int, int]:
    return tuple(
        int(max(0, min(255, round(c + rng.uniform(-amount, amount)))))
        for c in rgb
    )


def _pick_contrasting_color(bg: tuple[int, int, int], candidates: list[str], rng: random.Random) -> str:
    good = []
    bg_arr = np.array(bg, dtype=np.float32)
    for cname in candidates:
        c_arr = np.array(COLOR_RGB[cname], dtype=np.float32)
        if float(np.linalg.norm(c_arr - bg_arr)) > 55.0:
            good.append(cname)
    if not good:
        good = candidates
    return rng.choice(good)


def _render_synthetic_cell(
    cls_idx: int,
    rng: random.Random,
    size: int = 40,
) -> tuple[np.ndarray, np.ndarray, int]:
    """Render one synthetic 40x40 cell crop + local_bg RGB + color_idx.

    Renders at 2x supersampled resolution (80x80) and downscales for realistic anti-aliasing.
    """
    S = size * 2  # 80x80 supersampling
    cls_name = CELL_CLASSES[cls_idx]

    # Pick panel theme (80% authentic Witness themes, 20% random RGB themes)
    if rng.random() < 0.80:
        base_bg, base_groove, base_line = rng.choice(PANEL_THEMES)
        bg = _jitter_rgb(base_bg, 22.0, rng)
        groove = _jitter_rgb(base_groove, 18.0, rng)
        line_col = _jitter_rgb(base_line, 20.0, rng)
    else:
        bg = (rng.randint(35, 205), rng.randint(35, 205), rng.randint(35, 205))
        groove = tuple(max(0, c - rng.randint(25, 70)) for c in bg)
        line_col = (rng.randint(170, 255), rng.randint(170, 255), rng.randint(150, 255))

    img = Image.new("RGBA", (S, S), (*bg, 255))
    draw = ImageDraw.Draw(img)

    # Subtle ambient lighting gradient + shadow band
    grad_img = np.zeros((S, S, 3), dtype=np.float32)
    gx_dir = rng.uniform(-1.0, 1.0)
    gy_dir = rng.uniform(-1.0, 1.0)
    g_strength = rng.uniform(0.0, 24.0)
    yy, xx = np.mgrid[0:S, 0:S].astype(np.float32) / float(S) - 0.5
    grad = (xx * gx_dir + yy * gy_dir) * g_strength
    if rng.random() < 0.25:
        # Diagonal shadow edge (like tree shadows in Shady Trees)
        shadow_line = xx * rng.uniform(-1.5, 1.5) + yy * rng.uniform(-1.5, 1.5) + rng.uniform(-0.35, 0.35)
        grad += np.where(shadow_line > 0, -rng.uniform(10.0, 28.0), 0.0)
    grad_img[:, :, :] = grad[:, :, None]

    # Random translation & scale jitter
    ox = rng.uniform(-4.5, 4.5)
    oy = rng.uniform(-4.5, 4.5)
    sc = rng.uniform(0.82, 1.12)
    cx = S / 2.0 + ox
    cy = S / 2.0 + oy

    # Determine symbol color
    if cls_name == "empty":
        color_name = "black"
    elif cls_name in ("square", "star"):
        color_name = _pick_contrasting_color(bg, list(COLOR_CLASSES), rng)
    elif cls_name.startswith("triangle_"):
        color_name = rng.choice(["orange", "orange", "orange", "yellow"])
    elif cls_name == "negation":
        color_name = rng.choice(["white", "white", "white", "black", "cyan"])
    elif cls_name.startswith("poly_pos"):
        color_name = rng.choice(["yellow", "yellow", "yellow", "orange"])
    else:  # poly_neg
        color_name = rng.choice(["blue", "blue", "cyan"])

    sym_rgb = _jitter_rgb(COLOR_RGB[color_name], 18.0, rng)
    # Apply slight ambient color tint to symbol (like blue/green tinted panels)
    if rng.random() < 0.35:
        tint = np.array(bg, dtype=np.float32) - 128.0
        alpha_t = rng.uniform(0.05, 0.22)
        sym_rgb = tuple(int(max(0, min(255, round(sym_rgb[i] + tint[i] * alpha_t)))) for i in range(3))

    # Draw symbol on separate RGBA layer so we can rotate cleanly for poly_rot
    sym_layer = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    sdraw = ImageDraw.Draw(sym_layer)

    if cls_name == "square":
        hw = rng.uniform(13.0, 19.0) * sc
        hh = hw * rng.uniform(0.75, 1.15)
        rad = rng.uniform(4.0, 9.0) * sc
        sdraw.rounded_rectangle(
            [cx - hw, cy - hh, cx + hw, cy + hh],
            radius=rad,
            fill=(*sym_rgb, 255),
        )

    elif cls_name == "star":
        r_out = rng.uniform(16.0, 22.0) * sc
        r_in = r_out * rng.uniform(0.56, 0.72)
        pts = []
        rot0 = rng.uniform(-0.1, 0.1)
        for i in range(16):
            ang = rot0 + i * math.pi / 8.0
            r = r_out if i % 2 == 0 else r_in
            pts.append((cx + math.cos(ang) * r, cy + math.sin(ang) * r))
        sdraw.polygon(pts, fill=(*sym_rgb, 255))

    elif cls_name.startswith("triangle_"):
        count = int(cls_name.split("_")[1])
        tri_h = rng.uniform(13.0, 18.0) * sc
        tri_w = tri_h * rng.uniform(0.95, 1.2)
        gap = rng.uniform(2.5, 5.0) * sc
        if count == 1:
            centers = [(cx, cy)]
        elif count == 2:
            dx = (tri_w + gap) * 0.5
            centers = [(cx - dx, cy), (cx + dx, cy)]
        else:
            if rng.random() < 0.75:
                # 3 in a row (classic Witness)
                tri_w *= 0.88
                tri_h *= 0.88
                step = tri_w + gap * 0.8
                centers = [(cx - step, cy), (cx, cy), (cx + step, cy)]
            else:
                # 2 bottom + 1 top pyramid
                dx = (tri_w + gap) * 0.5
                dy = tri_h * 0.52
                centers = [(cx, cy - dy), (cx - dx, cy + dy), (cx + dx, cy + dy)]
        for tx, ty in centers:
            pts = [
                (tx, ty - tri_h * 0.55),
                (tx - tri_w * 0.52, ty + tri_h * 0.45),
                (tx + tri_w * 0.52, ty + tri_h * 0.45),
            ]
            sdraw.polygon(pts, fill=(*sym_rgb, 255))

    elif cls_name == "negation":
        # Authentic Witness negation (elimination) symbol is compact & chunky (25%-45% of cell width)
        arm = rng.uniform(8.5, 19.0) * sc
        thick = max(4, int(round(rng.uniform(4.8, 8.2) * sc)))
        rot0 = rng.uniform(-0.08, 0.08)
        for k in range(3):
            ang = rot0 - math.pi / 2.0 + k * (2.0 * math.pi / 3.0)
            ex = cx + math.cos(ang) * arm
            ey = cy + math.sin(ang) * arm
            sdraw.line([(cx, cy), (ex, ey)], fill=(*sym_rgb, 255), width=thick)
        # Chunky center hub matching the Witness triangular junction
        hub = thick * 0.62
        sdraw.ellipse([cx - hub, cy - hub, cx + hub, cy + hub], fill=(*sym_rgb, 255))

    elif cls_name.startswith("poly_"):
        is_rot = cls_name.endswith("_rot")
        is_neg = "_neg_" in cls_name
        shape = rng.choice(POLY_SHAPES)
        xs = [p[0] for p in shape]
        ys = [p[1] for p in shape]
        sw = max(xs) - min(xs) + 1
        sh = max(ys) - min(ys) + 1
        max_dim = max(sw, sh)
        # Sub-square pitch & size adapted to fit inside cell comfortably
        if max_dim <= 2:
            pitch = rng.uniform(13.0, 17.0) * sc
        elif max_dim == 3:
            pitch = rng.uniform(11.0, 14.5) * sc
        else:
            pitch = rng.uniform(9.5, 12.2) * sc
        gap = pitch * rng.uniform(0.16, 0.28)
        sub_sz = pitch - gap
        total_w = sw * pitch - gap
        total_h = sh * pitch - gap
        x_start = cx - total_w / 2.0
        y_start = cy - total_h / 2.0

        for px, py in shape:
            bx0 = x_start + px * pitch
            by0 = y_start + py * pitch
            bx1 = bx0 + sub_sz
            by1 = by0 + sub_sz
            if is_neg:
                bw = max(2, int(round(sub_sz * rng.uniform(0.22, 0.30))))
                sdraw.rectangle([bx0, by0, bx1, by1], outline=(*sym_rgb, 255), width=bw)
            else:
                sdraw.rectangle([bx0, by0, bx1, by1], fill=(*sym_rgb, 255))

        if is_rot:
            angle = rng.choice([-1.0, 1.0]) * rng.uniform(13.0, 24.0)
            sym_layer = sym_layer.rotate(angle, resample=Image.Resampling.BICUBIC, center=(cx, cy))
        else:
            # Tiny perspective tilt even on fixed shapes
            angle = rng.uniform(-3.0, 3.0)
            if abs(angle) > 0.5:
                sym_layer = sym_layer.rotate(angle, resample=Image.Resampling.BICUBIC, center=(cx, cy))

    # Composite symbol onto background
    img = Image.alpha_composite(img, sym_layer).convert("RGB")
    arr = np.asarray(img, dtype=np.float32) + grad_img

    # Add realistic groove / drawn-line edge bleed on 0..4 sides (crucial hard negatives!)
    bleed_prob = 0.65 if cls_name == "empty" else 0.45
    if rng.random() < bleed_prob:
        n_sides = rng.randint(1, 3)
        sides = rng.sample(["top", "bottom", "left", "right"], n_sides)
        for side in sides:
            is_drawn = rng.random() < 0.60
            b_col = np.array(line_col if is_drawn else groove, dtype=np.float32)
            bw = rng.randint(2, 7) if is_drawn else rng.randint(1, 5)
            if side == "top":
                arr[:bw, :, :] = b_col
            elif side == "bottom":
                arr[-bw:, :, :] = b_col
            elif side == "left":
                arr[:, :bw, :] = b_col
            else:
                arr[:, -bw:, :] = b_col

    # Slight blur + sensor noise
    arr = np.clip(arr, 0.0, 255.0).astype(np.uint8)
    out_img = Image.fromarray(arr, mode="RGB")
    if rng.random() < 0.55:
        out_img = out_img.filter(ImageFilter.GaussianBlur(radius=rng.uniform(0.4, 1.3)))
    out_img = out_img.resize((size, size), Image.Resampling.BILINEAR)
    final_arr = np.asarray(out_img, dtype=np.float32)

    if rng.random() < 0.7:
        noise = np.random.normal(0.0, rng.uniform(1.0, 5.5), size=final_arr.shape).astype(np.float32)
        final_arr = np.clip(final_arr + noise, 0.0, 255.0)

    # Estimate local_bg the exact same way runtime does (median of inner-ring border avoiding drawn bleed)
    ring = np.concatenate([
        final_arr[3, 3:-3], final_arr[-4, 3:-3],
        final_arr[3:-3, 3], final_arr[3:-3, -4],
    ], axis=0)
    local_bg = np.median(ring, axis=0).astype(np.float32)

    return final_arr, local_bg, COLOR_CLASSES.index(color_name)


def build_features_torch(rgb_u8: torch.Tensor, bg_f32: torch.Tensor) -> torch.Tensor:
    """Convert GPU batch `(B, H, W, 3)` uint8 + `(B, 3)` float32 -> `(B, 6, H, W)` float32."""
    rgb_f = rgb_u8.to(dtype=torch.float32)
    rgb_norm = rgb_f / 255.0
    rel = (rgb_f - bg_f32[:, None, None, :]) / 255.0
    feat = torch.cat([rgb_norm, rel], dim=-1)
    return feat.permute(0, 3, 1, 2).contiguous()


class WitnessCellNet(nn.Module):
    def __init__(self, n_cls: int = len(CELL_CLASSES), n_col: int = len(COLOR_CLASSES)) -> None:
        super().__init__()
        self.conv1 = nn.Conv2d(6, 24, kernel_size=3, padding=1)
        self.bn1 = nn.BatchNorm2d(24)
        self.conv2 = nn.Conv2d(24, 48, kernel_size=3, padding=1)
        self.bn2 = nn.BatchNorm2d(48)
        self.conv3 = nn.Conv2d(48, 64, kernel_size=3, padding=1)
        self.bn3 = nn.BatchNorm2d(64)
        self.conv4 = nn.Conv2d(64, 96, kernel_size=3, padding=1)
        self.bn4 = nn.BatchNorm2d(96)
        self.fc1 = nn.Linear(192, 96)
        self.head_cls = nn.Linear(96, n_cls)
        self.head_col = nn.Linear(96, n_col)

    def forward(self, x: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
        x = F.max_pool2d(F.relu(self.bn1(self.conv1(x))), 2)  # 20x20
        x = F.max_pool2d(F.relu(self.bn2(self.conv2(x))), 2)  # 10x10
        x = F.max_pool2d(F.relu(self.bn3(self.conv3(x))), 2)  # 5x5
        x = F.relu(self.bn4(self.conv4(x)))                   # 5x5
        avg_p = x.mean(dim=(2, 3))
        max_p = x.amax(dim=(2, 3))
        feat = F.relu(self.fc1(torch.cat([avg_p, max_p], dim=1)))
        return self.head_cls(feat), self.head_col(feat)


def _fold_conv_bn(conv: nn.Conv2d, bn: nn.BatchNorm2d) -> tuple[np.ndarray, np.ndarray]:
    w = conv.weight.detach().cpu().numpy()
    b = conv.bias.detach().cpu().numpy()
    gamma = bn.weight.detach().cpu().numpy()
    beta = bn.bias.detach().cpu().numpy()
    mean = bn.running_mean.detach().cpu().numpy()
    var = bn.running_var.detach().cpu().numpy()
    scale = gamma / np.sqrt(var + bn.eps)
    w_folded = w * scale[:, None, None, None]
    b_folded = (b - mean) * scale + beta
    return w_folded.astype(np.float32), b_folded.astype(np.float32)


def export_npz(model: WitnessCellNet, out_path: Path) -> None:
    model.eval()
    c1w, c1b = _fold_conv_bn(model.conv1, model.bn1)
    c2w, c2b = _fold_conv_bn(model.conv2, model.bn2)
    c3w, c3b = _fold_conv_bn(model.conv3, model.bn3)
    c4w, c4b = _fold_conv_bn(model.conv4, model.bn4)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        out_path,
        c1w=c1w, c1b=c1b,
        c2w=c2w, c2b=c2b,
        c3w=c3w, c3b=c3b,
        c4w=c4w, c4b=c4b,
        fc1w=model.fc1.weight.detach().cpu().numpy().astype(np.float32),
        fc1b=model.fc1.bias.detach().cpu().numpy().astype(np.float32),
        clsw=model.head_cls.weight.detach().cpu().numpy().astype(np.float32),
        clsb=model.head_cls.bias.detach().cpu().numpy().astype(np.float32),
        colw=model.head_col.weight.detach().cpu().numpy().astype(np.float32),
        colb=model.head_col.bias.detach().cpu().numpy().astype(np.float32),
        classes=np.array(CELL_CLASSES),
        colors=np.array(COLOR_CLASSES),
    )


def generate_dataset(n_per_class: int, seed: int) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    rng = random.Random(seed)
    np.random.seed(seed)
    # Generate 2x more empty samples (hard negatives) so false positive rate is ultra-low!
    counts = [n_per_class * 2 if c == "empty" else n_per_class for c in CELL_CLASSES]
    total = sum(counts)
    rgbs = np.empty((total, 40, 40, 3), dtype=np.uint8)
    bgs = np.empty((total, 3), dtype=np.float32)
    y_cls = np.empty(total, dtype=np.int64)
    y_col = np.empty(total, dtype=np.int64)

    idx = 0
    for cls_idx, cnt in enumerate(counts):
        for _ in range(cnt):
            arr, bg, col_idx = _render_synthetic_cell(cls_idx, rng, size=40)
            rgbs[idx] = np.clip(arr, 0, 255).astype(np.uint8)
            bgs[idx] = bg
            y_cls[idx] = cls_idx
            y_col[idx] = col_idx
            idx += 1

    return rgbs, bgs, y_cls, y_col


def load_reference_real_samples(ref_dir: Path, repeat: int = 8) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray] | None:
    """Optionally harvest real ground-truth cell crops from saved reference cases."""
    import json
    import sys

    if not ref_dir.exists():
        return None
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
    try:
        from witness_solver.vision import _extract_cell_crop, estimate_grid_geometry, warp_panel
    except Exception:
        return None

    rgbs_list: list[np.ndarray] = []
    bgs_list: list[np.ndarray] = []
    cls_list: list[int] = []
    col_list: list[int] = []

    for meta_path in sorted(ref_dir.glob("*/case.json")):
        try:
            rec = json.loads(meta_path.read_text(encoding="utf-8-sig"))
        except Exception:
            continue
        img_file = rec.get("screenshot") or rec.get("image_file")
        if not img_file:
            continue
        img_path = meta_path.parent / img_file
        if not img_path.exists():
            continue
        pz = rec.get("puzzle") or {}
        w, h = int(pz.get("width", 0)), int(pz.get("height", 0))
        if w <= 0 or h <= 0:
            continue
        try:
            img = Image.open(img_path).convert("RGB")
            warped = warp_panel(img, corners=rec.get("corners"), out_size=512)
            _, _, x0, x1, y0, y1 = estimate_grid_geometry(warped, w, h)
        except Exception:
            continue

        # Build ground-truth cell map
        cell_gt: dict[tuple[int, int], tuple[str, str]] = {}
        for sq in pz.get("squares", []):
            cell_gt[tuple(sq["pos"])] = ("square", str(sq.get("color", "black")))
        for st in pz.get("stars", []):
            cell_gt[tuple(st["pos"])] = ("star", str(st.get("color", "yellow")))
        for tr in pz.get("triangles", []):
            cell_gt[tuple(tr["pos"])] = (f"triangle_{int(tr.get('count', 1))}", "orange")
        for ng in pz.get("negations", []):
            cell_gt[tuple(ng["pos"])] = ("negation", str(ng.get("color", "white")))
        for pl in pz.get("polyominoes", []):
            rot = bool(pl.get("rotatable", False))
            neg = bool(pl.get("negative", False))
            lbl = ("poly_neg_" if neg else "poly_pos_") + ("rot" if rot else "fixed")
            cell_gt[tuple(pl["pos"])] = (lbl, "blue" if neg else "yellow")

        for cy in range(h):
            for cx in range(w):
                pos = (2 * cx + 1, 2 * cy + 1)
                lbl, cname = cell_gt.get(pos, ("empty", "black"))
                if lbl not in CELL_CLASSES:
                    continue
                col_name = cname if cname in COLOR_CLASSES else "black"
                crop, lbg = _extract_cell_crop(warped, w, h, x0, x1, y0, y1, cx, cy, size=40, inset=0.16)
                for _ in range(repeat):
                    rgbs_list.append(np.clip(crop, 0, 255).astype(np.uint8))
                    bgs_list.append(lbg.astype(np.float32))
                    cls_list.append(CELL_CLASSES.index(lbl))
                    col_list.append(COLOR_CLASSES.index(col_name))

    if not rgbs_list:
        return None
    return (
        np.stack(rgbs_list, axis=0),
        np.stack(bgs_list, axis=0),
        np.array(cls_list, dtype=np.int64),
        np.array(col_list, dtype=np.int64),
    )


def main() -> None:
    t0 = time.perf_counter()
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    print(f"Training WitnessCellNet on device: {device}")

    print("Generating synthetic training set (2800/class, 5600 empty -> 33,600 samples)...")
    rgb_tr, bg_tr, y_cls_tr, y_col_tr = generate_dataset(n_per_class=2800, seed=42)
    ref_real = load_reference_real_samples(Path(__file__).resolve().parents[1] / "references", repeat=12)
    if ref_real is not None:
        r_rgb, r_bg, r_cls, r_col = ref_real
        rgb_tr = np.concatenate([rgb_tr, r_rgb], axis=0)
        bg_tr = np.concatenate([bg_tr, r_bg], axis=0)
        y_cls_tr = np.concatenate([y_cls_tr, r_cls], axis=0)
        y_col_tr = np.concatenate([y_col_tr, r_col], axis=0)
        print(f"Mixed {len(r_cls)} real reference-library cell crops into training set!")
    print(f"Generated train set in {time.perf_counter() - t0:.1f}s")

    print("Generating synthetic validation set (300/class -> 3,600 samples)...")
    rgb_va, bg_va, y_cls_va, y_col_va = generate_dataset(n_per_class=300, seed=1337)

    train_loader = DataLoader(
        TensorDataset(
            torch.from_numpy(rgb_tr),
            torch.from_numpy(bg_tr),
            torch.from_numpy(y_cls_tr),
            torch.from_numpy(y_col_tr),
        ),
        batch_size=256,
        shuffle=True,
    )
    val_loader = DataLoader(
        TensorDataset(
            torch.from_numpy(rgb_va),
            torch.from_numpy(bg_va),
            torch.from_numpy(y_cls_va),
            torch.from_numpy(y_col_va),
        ),
        batch_size=256,
        shuffle=False,
    )

    model = WitnessCellNet().to(device)
    optimizer = torch.optim.AdamW(model.parameters(), lr=2.5e-3, weight_decay=1e-4)
    epochs = 18
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=epochs)

    best_acc = 0.0
    best_state = None

    for ep in range(1, epochs + 1):
        model.train()
        for brgb, bbg, by_cls, by_col in train_loader:
            bx = build_features_torch(brgb.to(device), bbg.to(device))
            by_cls = by_cls.to(device)
            by_col = by_col.to(device)
            optimizer.zero_grad()
            out_cls, out_col = model(bx)
            loss_cls = F.cross_entropy(out_cls, by_cls, label_smoothing=0.03)
            # Only supervise color head on non-empty samples
            non_empty = by_cls != 0
            if non_empty.any():
                loss_col = F.cross_entropy(out_col[non_empty], by_col[non_empty], label_smoothing=0.02)
            else:
                loss_col = torch.tensor(0.0, device=device)
            loss = loss_cls + 0.5 * loss_col
            loss.backward()
            optimizer.step()
        scheduler.step()

        model.eval()
        cls_ok = 0
        col_ok = 0
        col_tot = 0
        tot = 0
        with torch.no_grad():
            for brgb, bbg, by_cls, by_col in val_loader:
                bx = build_features_torch(brgb.to(device), bbg.to(device))
                by_cls = by_cls.to(device)
                by_col = by_col.to(device)
                out_cls, out_col = model(bx)
                cls_ok += int((out_cls.argmax(1) == by_cls).sum().item())
                tot += int(len(by_cls))
                ne = by_cls != 0
                if ne.any():
                    col_ok += int((out_col[ne].argmax(1) == by_col[ne]).sum().item())
                    col_tot += int(ne.sum().item())

        cls_acc = cls_ok / max(1, tot)
        col_acc = col_ok / max(1, col_tot)
        print(f"Epoch {ep:02d}/{epochs} | val_cls_acc={cls_acc:.4f} | val_col_acc={col_acc:.4f}")
        if cls_acc >= best_acc:
            best_acc = cls_acc
            best_state = {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}

    if best_state is not None:
        model.load_state_dict(best_state)

    out_path = Path(__file__).resolve().parents[1] / "src" / "witness_solver" / "models" / "cell_cnn.npz"
    export_npz(model, out_path)
    print(f"Exported pure-numpy folded weights to {out_path} ({out_path.stat().st_size / 1024:.1f} KB)")
    print(f"Total time: {time.perf_counter() - t0:.1f}s | Best val_cls_acc={best_acc:.4f}")


if __name__ == "__main__":
    main()
