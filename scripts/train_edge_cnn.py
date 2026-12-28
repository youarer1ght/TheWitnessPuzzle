"""Synthetic dataset generator & CUDA PyTorch trainer for Witness edge/vertex CNN.

Replaces brittle hand-tuned RGB/luma thresholds for:
- groove (intact grid line / junction / outer corner)
- drawn (continuous solved path on edge or vertex)
- hex_black (black / dark-grey hexagon dot, even when same color as cell_rgb!)
- hex_yellow (yellow / orange hexagon dot)
- hex_cyan (cyan / blue symmetry LINE_A hexagon dot)
- broken (broken edge gap with intact stubs on both ends)
- start (large circular start bulb)

Run from the repository root in any Python environment with PyTorch installed
(uses CUDA GPU automatically when available, otherwise falls back to CPU):
    python scripts/train_edge_cnn.py

Outputs pure-numpy folded weights:
    src/witness_solver/models/edge_cnn.npz
"""

from __future__ import annotations

import json
import math
import random
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter
import torch
import torch.nn as nn
import torch.nn.functional as F
from torch.utils.data import DataLoader, TensorDataset

EDGE_CLASSES: tuple[str, ...] = (
    "groove",
    "drawn",
    "hex_black",
    "hex_yellow",
    "hex_cyan",
    "broken",
    "start",
)

# Realistic Witness panel (cell_bg, groove_rgb, drawn_line_rgb, bezel_rgb) palettes
PANEL_THEMES: list[tuple[tuple[int, int, int], tuple[int, int, int], tuple[int, int, int], tuple[int, int, int]]] = [
    ((118, 118, 120), (54, 54, 58), (242, 242, 240), (34, 34, 38)),      # Grey / Symmetry
    ((72, 74, 74), (100, 140, 130), (240, 246, 245), (42, 44, 46)),      # Quarry dark-cell + teal-groove
    ((56, 72, 212), (20, 24, 115), (96, 170, 250), (26, 30, 88)),        # Quarry / Town blue
    ((116, 134, 24), (168, 174, 96), (242, 224, 36), (48, 54, 28)),      # Swamp green-yellow
    ((136, 116, 46), (72, 60, 24), (246, 218, 72), (38, 32, 18)),        # Desert sand
    ((46, 82, 56), (22, 42, 28), (235, 242, 215), (18, 28, 22)),         # Shady Trees / Jungle
    ((154, 96, 42), (76, 44, 18), (250, 232, 165), (42, 26, 14)),        # Treehouse orange-wood
    ((82, 86, 94), (30, 34, 42), (245, 245, 250), (20, 22, 26)),         # Mountain dark slate
    ((168, 164, 154), (88, 86, 80), (252, 252, 248), (48, 46, 44)),      # Light stone
    ((96, 48, 108), (44, 20, 52), (238, 196, 248), (26, 14, 30)),        # Bunker purple
    ((138, 52, 52), (62, 22, 24), (246, 210, 200), (34, 14, 16)),        # Greenhouse red
    ((42, 114, 122), (18, 54, 60), (210, 248, 252), (14, 30, 34)),       # Coastal teal
]


def _jitter(rgb: tuple[int, int, int], amt: float, rng: random.Random) -> tuple[int, int, int]:
    return tuple(int(max(0, min(255, round(c + rng.uniform(-amt, amt))))) for c in rgb)


def _draw_hex(draw: ImageDraw.ImageDraw, cx: float, cy: float, r: float, fill: tuple[int, int, int]) -> None:
    pts = [(cx + math.cos(i * math.pi / 3.0) * r, cy + math.sin(i * math.pi / 3.0) * r) for i in range(6)]
    draw.polygon(pts, fill=fill)


def _render_edge_patch(
    cls_idx: int,
    rng: random.Random,
    size: int = 32,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Render one 32x32 edge/vertex patch + cell_rgb + groove_rgb.

    Vertical edges are rotated 90 deg at runtime so edge patches are always horizontal.
    Vertices can be cross (+), T-junction, or L-corner (with outer dark bezel!).
    """
    S = size * 2  # 64x64 supersampling
    cls_name = EDGE_CLASSES[cls_idx]

    if rng.random() < 0.82:
        b_cell, b_groove, b_line, b_bezel = rng.choice(PANEL_THEMES)
        cell_rgb = _jitter(b_cell, 20.0, rng)
        groove_rgb = _jitter(b_groove, 18.0, rng)
        line_rgb = _jitter(b_line, 20.0, rng)
        bezel_rgb = _jitter(b_bezel, 14.0, rng)
    else:
        cell_rgb = (rng.randint(35, 205), rng.randint(35, 205), rng.randint(35, 205))
        groove_rgb = (rng.randint(20, 185), rng.randint(20, 185), rng.randint(20, 185))
        if np.linalg.norm(np.array(cell_rgb) - np.array(groove_rgb)) < 30:
            groove_rgb = tuple(max(0, min(255, c + (60 if c < 128 else -60))) for c in cell_rgb)
        line_rgb = (rng.randint(175, 255), rng.randint(175, 255), rng.randint(150, 255))
        bezel_rgb = (rng.randint(15, 55), rng.randint(15, 55), rng.randint(15, 55))

    img = Image.new("RGB", (S, S), cell_rgb)
    draw = ImageDraw.Draw(img)

    # Deliberately inject realistic +/-5px perspective/snapping jitter!
    ox = rng.uniform(-5.5, 5.5)
    oy = rng.uniform(-5.5, 5.5)
    cx = S / 2.0 + ox
    cy = S / 2.0 + oy
    gw = rng.uniform(10.0, 18.0)  # groove thickness in 64x64 patch

    # Decide geometry topology: horizontal edge vs vertex (cross, T, L-corner)
    if cls_name == "broken":
        topo = "edge"
    elif cls_name == "start":
        topo = rng.choice(["corner", "t_junc", "cross", "corner"])
    else:
        topo = rng.choices(["edge", "cross", "t_junc", "corner"], weights=[0.50, 0.20, 0.18, 0.12])[0]

    # Optionally paint outer dark bezel outside perimeter edge/T/corner (CRITICAL hard negative!)
    if topo == "edge" and rng.random() < 0.35:
        if rng.random() < 0.5:
            draw.rectangle([0, 0, S, int(cy - gw * 0.45)], fill=bezel_rgb)
        else:
            draw.rectangle([0, int(cy + gw * 0.45), S, S], fill=bezel_rgb)
    elif topo == "t_junc" and rng.random() < 0.70:
        side = rng.choice(["top", "bottom", "left", "right"])
        if side == "top":
            draw.rectangle([0, 0, S, int(cy - gw * 0.45)], fill=bezel_rgb)
        elif side == "bottom":
            draw.rectangle([0, int(cy + gw * 0.45), S, S], fill=bezel_rgb)
        elif side == "left":
            draw.rectangle([0, 0, int(cx - gw * 0.45), S], fill=bezel_rgb)
        else:
            draw.rectangle([int(cx + gw * 0.45), 0, S, S], fill=bezel_rgb)
    elif topo == "corner":
        sx_bezel = rng.choice(["left", "right"])
        sy_bezel = rng.choice(["top", "bottom"])
        if sx_bezel == "left":
            draw.rectangle([0, 0, int(cx - gw * 0.45), S], fill=bezel_rgb)
        else:
            draw.rectangle([int(cx + gw * 0.45), 0, S, S], fill=bezel_rgb)
        if sy_bezel == "top":
            draw.rectangle([0, 0, S, int(cy - gw * 0.45)], fill=bezel_rgb)
        else:
            draw.rectangle([0, int(cy + gw * 0.45), S, S], fill=bezel_rgb)

    # Determine which arms exist around (cx, cy)
    arms: list[str]
    if topo == "edge":
        arms = ["left", "right"]
    elif topo == "cross":
        arms = ["left", "right", "up", "down"]
    elif topo == "t_junc":
        arms = rng.choice([["left", "right", "down"], ["left", "right", "up"], ["up", "down", "right"], ["up", "down", "left"]])
    else:  # corner
        arms = [
            "right" if (topo == "corner" and sx_bezel == "left") else "left",
            "down" if (topo == "corner" and sy_bezel == "top") else "up",
        ]

    def draw_arm(direction: str, col: tuple[int, int, int], start_frac: float = 0.0) -> None:
        hw = gw / 2.0
        if direction == "left":
            draw.rectangle([0, cy - hw, cx - start_frac * S, cy + hw], fill=col)
        elif direction == "right":
            draw.rectangle([cx + start_frac * S, cy - hw, S, cy + hw], fill=col)
        elif direction == "up":
            draw.rectangle([cx - hw, 0, cx + hw, cy - start_frac * S], fill=col)
        elif direction == "down":
            draw.rectangle([cx - hw, cy + start_frac * S, cx + hw, S], fill=col)

    # Draw base grooves
    if cls_name == "broken":
        # Intact stubs on left & right, clean cell_rgb gap in the middle!
        gap_frac = rng.uniform(0.16, 0.28)
        draw_arm("left", groove_rgb, start_frac=gap_frac)
        draw_arm("right", groove_rgb, start_frac=gap_frac)
    else:
        for a in arms:
            draw_arm(a, groove_rgb, start_frac=0.0)
        # Round junction hub
        hw = gw / 2.0
        draw.ellipse([cx - hw, cy - hw, cx + hw, cy + hw], fill=groove_rgb)

    # Draw continuous solved path for `drawn` (and occasionally under hex or at start!)
    if cls_name == "drawn":
        if topo == "edge":
            drawn_arms = ["left", "right"]
        else:
            drawn_arms = rng.sample(arms, k=min(2, len(arms)))
        for a in drawn_arms:
            draw_arm(a, line_rgb, start_frac=0.0)
        hw = gw / 2.0
        draw.ellipse([cx - hw, cy - hw, cx + hw, cy + hw], fill=line_rgb)

    elif cls_name == "start":
        is_drawn_start = rng.random() < 0.55
        bulb_col = line_rgb if is_drawn_start else groove_rgb
        if is_drawn_start and arms:
            draw_arm(rng.choice(arms), line_rgb, start_frac=0.0)
        br = gw * rng.uniform(1.15, 1.55)
        draw.ellipse([cx - br, cy - br, cx + br, cy + br], fill=bulb_col)

    elif cls_name == "hex_black":
        # Authentic Witness black/dark-grey hexagon (sometimes matches cell_rgb on light-groove panels!)
        if rng.random() < 0.45 and sum(cell_rgb) < sum(groove_rgb):
            hex_col = _jitter(cell_rgb, 14.0, rng)
        else:
            v = rng.randint(15, 78)
            hex_col = (v, v + rng.randint(-4, 4), v + rng.randint(-4, 4))
        hr = gw * rng.uniform(0.45, 0.68)
        _draw_hex(draw, cx, cy, hr, hex_col)

    elif cls_name == "hex_yellow":
        hex_col = _jitter(rng.choice([(245, 215, 32), (242, 185, 24), (248, 155, 30)]), 18.0, rng)
        hr = gw * rng.uniform(0.45, 0.72)
        _draw_hex(draw, cx, cy, hr, hex_col)

    elif cls_name == "hex_cyan":
        hex_col = _jitter(rng.choice([(40, 218, 238), (52, 155, 245), (30, 195, 220)]), 18.0, rng)
        hr = gw * rng.uniform(0.45, 0.72)
        _draw_hex(draw, cx, cy, hr, hex_col)

    # Ambient lighting gradient + slight blur + noise
    arr = np.asarray(img, dtype=np.float32)
    yy, xx = np.mgrid[0:S, 0:S].astype(np.float32) / float(S) - 0.5
    grad = (xx * rng.uniform(-1, 1) + yy * rng.uniform(-1, 1)) * rng.uniform(0, 22.0)
    arr = np.clip(arr + grad[:, :, None], 0, 255).astype(np.uint8)
    out_img = Image.fromarray(arr, mode="RGB")
    if rng.random() < 0.55:
        out_img = out_img.filter(ImageFilter.GaussianBlur(radius=rng.uniform(0.3, 1.2)))
    out_img = out_img.resize((size, size), Image.Resampling.BILINEAR)
    final_arr = np.asarray(out_img, dtype=np.float32)
    if rng.random() < 0.7:
        noise = np.random.normal(0.0, rng.uniform(1.0, 5.0), size=final_arr.shape).astype(np.float32)
        final_arr = np.clip(final_arr + noise, 0, 255)

    return (
        final_arr.astype(np.uint8),
        np.array(cell_rgb, dtype=np.float32),
        np.array(groove_rgb, dtype=np.float32),
    )


def build_edge_features_torch(rgb_u8: torch.Tensor, cell_f32: torch.Tensor, groove_f32: torch.Tensor) -> torch.Tensor:
    """Build 9-channel `(B, 9, 32, 32)` tensor: RGB + (RGB - cell_rgb) + (RGB - groove_rgb)."""
    rgb_f = rgb_u8.to(dtype=torch.float32)
    f0 = rgb_f / 255.0
    f1 = (rgb_f - cell_f32[:, None, None, :]) / 255.0
    f2 = (rgb_f - groove_f32[:, None, None, :]) / 255.0
    return torch.cat([f0, f1, f2], dim=-1).permute(0, 3, 1, 2).contiguous()


class WitnessEdgeNet(nn.Module):
    def __init__(self, n_cls: int = len(EDGE_CLASSES)) -> None:
        super().__init__()
        self.conv1 = nn.Conv2d(9, 24, kernel_size=3, padding=1)
        self.bn1 = nn.BatchNorm2d(24)
        self.conv2 = nn.Conv2d(24, 48, kernel_size=3, padding=1)
        self.bn2 = nn.BatchNorm2d(48)
        self.conv3 = nn.Conv2d(48, 64, kernel_size=3, padding=1)
        self.bn3 = nn.BatchNorm2d(64)
        self.fc1 = nn.Linear(128, 64)
        self.head = nn.Linear(64, n_cls)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        x = F.max_pool2d(F.relu(self.bn1(self.conv1(x))), 2)  # 16x16
        x = F.max_pool2d(F.relu(self.bn2(self.conv2(x))), 2)  # 8x8
        x = F.max_pool2d(F.relu(self.bn3(self.conv3(x))), 2)  # 4x4
        feat = torch.cat([x.mean(dim=(2, 3)), x.amax(dim=(2, 3))], dim=1)
        feat = F.relu(self.fc1(feat))
        return self.head(feat)


def _fold_conv_bn(conv: nn.Conv2d, bn: nn.BatchNorm2d) -> tuple[np.ndarray, np.ndarray]:
    w = conv.weight.detach().cpu().numpy()
    b = conv.bias.detach().cpu().numpy()
    gamma = bn.weight.detach().cpu().numpy()
    beta = bn.bias.detach().cpu().numpy()
    mean = bn.running_mean.detach().cpu().numpy()
    var = bn.running_var.detach().cpu().numpy()
    scale = gamma / np.sqrt(var + bn.eps)
    return (w * scale[:, None, None, None]).astype(np.float32), ((b - mean) * scale + beta).astype(np.float32)


def export_npz(model: WitnessEdgeNet, out_path: Path) -> None:
    model.eval()
    c1w, c1b = _fold_conv_bn(model.conv1, model.bn1)
    c2w, c2b = _fold_conv_bn(model.conv2, model.bn2)
    c3w, c3b = _fold_conv_bn(model.conv3, model.bn3)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        out_path,
        c1w=c1w, c1b=c1b,
        c2w=c2w, c2b=c2b,
        c3w=c3w, c3b=c3b,
        fc1w=model.fc1.weight.detach().cpu().numpy().astype(np.float32),
        fc1b=model.fc1.bias.detach().cpu().numpy().astype(np.float32),
        headw=model.head.weight.detach().cpu().numpy().astype(np.float32),
        headb=model.head.bias.detach().cpu().numpy().astype(np.float32),
        classes=np.array(EDGE_CLASSES),
    )


def generate_dataset(n_per_class: int, seed: int) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    rng = random.Random(seed)
    np.random.seed(seed)
    # 2x groove & drawn hard negatives so false positive rate on hexagons/broken edges is ultra-low!
    counts = [n_per_class * 2 if c in ("groove", "drawn") else n_per_class for c in EDGE_CLASSES]
    total = sum(counts)
    rgbs = np.empty((total, 32, 32, 3), dtype=np.uint8)
    cells = np.empty((total, 3), dtype=np.float32)
    grooves = np.empty((total, 3), dtype=np.float32)
    labels = np.empty(total, dtype=np.int64)

    idx = 0
    for cls_idx, cnt in enumerate(counts):
        for _ in range(cnt):
            arr, c_rgb, g_rgb = _render_edge_patch(cls_idx, rng, size=32)
            rgbs[idx] = arr
            cells[idx] = c_rgb
            grooves[idx] = g_rgb
            labels[idx] = cls_idx
            idx += 1

    return rgbs, cells, grooves, labels


def load_reference_real_edges(ref_dir: Path, repeat: int = 8) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray] | None:
    """Harvest real edge/vertex patches from saved reference cases (with saved corners!)."""
    if not ref_dir.exists():
        return None
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
    try:
        from witness_solver.vision import (
            _detect_drawn_edges_and_groove,
            _extract_edge_vertex_patch,
            estimate_grid_lines,
            warp_panel,
        )
    except Exception:
        return None

    rgbs_l: list[np.ndarray] = []
    cells_l: list[np.ndarray] = []
    grooves_l: list[np.ndarray] = []
    lbls_l: list[int] = []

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
            _, _, xs, ys = estimate_grid_lines(warped, w, h)
            arr = np.asarray(warped, dtype=np.float32)
            cw = (xs[-1] - xs[0]) / max(1, w)
            ch = (ys[-1] - ys[0]) / max(1, h)
            cell_samples = [
                arr[max(0, min(511, int(round(ys[cy] + fy * (ys[cy + 1] - ys[cy]))))),
                    max(0, min(511, int(round(xs[cx] + fx * (xs[cx + 1] - xs[cx])))))]
                for cy in range(h) for cx in range(w)
                for fx, fy in ((0.22, 0.22), (0.78, 0.22), (0.22, 0.78), (0.78, 0.78))
            ]
            cell_rgb = np.median(np.asarray(cell_samples, dtype=np.float32), axis=0)
            groove_rgb, drawn_edges, _ = _detect_drawn_edges_and_groove(arr, w, h, xs[0], xs[-1], ys[0], ys[-1], cell_rgb)
        except Exception:
            continue

        starts_set = {tuple(p) for p in pz.get("starts", [])}
        broken_set = {tuple(p) for p in pz.get("broken_edges", [])}
        hex_map = {tuple(hx["pos"]): str(hx.get("line_color", "any")) for hx in pz.get("hexagons", [])}

        # Collect vertices and edges
        items: list[tuple[tuple[int, int], float, float, bool]] = []
        for gy in range(h + 1):
            for gx in range(w + 1):
                items.append(((2 * gx, 2 * gy), xs[gx], ys[gy], False))
        for gy in range(h + 1):
            for gx in range(w):
                items.append(((2 * gx + 1, 2 * gy), 0.5 * (xs[gx] + xs[gx + 1]), ys[gy], False))
        for gy in range(h):
            for gx in range(w + 1):
                items.append(((2 * gx, 2 * gy + 1), xs[gx], 0.5 * (ys[gy] + ys[gy + 1]), True))

        for pos, px, py, is_vert_edge in items:
            if pos in starts_set:
                cname = "start"
            elif pos in broken_set:
                cname = "broken"
            elif pos in hex_map:
                lc = hex_map[pos]
                cname = "hex_cyan" if lc == "line_a" else ("hex_yellow" if lc == "line_b" else "hex_black")
            elif pos in drawn_edges:
                cname = "drawn"
            else:
                cname = "groove"
            patch = _extract_edge_vertex_patch(warped, px, py, cw, ch, rotate_90=is_vert_edge, size=32)
            for _ in range(repeat):
                rgbs_l.append(np.clip(patch, 0, 255).astype(np.uint8))
                cells_l.append(cell_rgb.astype(np.float32))
                grooves_l.append(groove_rgb.astype(np.float32))
                lbls_l.append(EDGE_CLASSES.index(cname))

    if not rgbs_l:
        return None
    return (
        np.stack(rgbs_l, axis=0),
        np.stack(cells_l, axis=0),
        np.stack(grooves_l, axis=0),
        np.array(lbls_l, dtype=np.int64),
    )


def main() -> None:
    t0 = time.perf_counter()
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    print(f"Training WitnessEdgeNet on device: {device}")

    print("Generating synthetic edge/vertex training set (2800/class -> 25,200 samples)...")
    rgb_tr, cell_tr, groove_tr, y_tr = generate_dataset(n_per_class=2800, seed=2026)
    ref_real = load_reference_real_edges(Path(__file__).resolve().parents[1] / "references", repeat=10)
    if ref_real is not None:
        r_rgb, r_cell, r_groove, r_y = ref_real
        rgb_tr = np.concatenate([rgb_tr, r_rgb], axis=0)
        cell_tr = np.concatenate([cell_tr, r_cell], axis=0)
        groove_tr = np.concatenate([groove_tr, r_groove], axis=0)
        y_tr = np.concatenate([y_tr, r_y], axis=0)
        print(f"Mixed {len(r_y)} real reference-library edge/vertex patches into training set!")
    print(f"Generated train set in {time.perf_counter() - t0:.1f}s")

    rgb_va, cell_va, groove_va, y_va = generate_dataset(n_per_class=300, seed=9999)

    train_loader = DataLoader(
        TensorDataset(torch.from_numpy(rgb_tr), torch.from_numpy(cell_tr), torch.from_numpy(groove_tr), torch.from_numpy(y_tr)),
        batch_size=256,
        shuffle=True,
    )
    val_loader = DataLoader(
        TensorDataset(torch.from_numpy(rgb_va), torch.from_numpy(cell_va), torch.from_numpy(groove_va), torch.from_numpy(y_va)),
        batch_size=256,
        shuffle=False,
    )

    model = WitnessEdgeNet().to(device)
    optimizer = torch.optim.AdamW(model.parameters(), lr=2.5e-3, weight_decay=1e-4)
    epochs = 16
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=epochs)

    best_acc = 0.0
    best_state = None
    for ep in range(1, epochs + 1):
        model.train()
        for brgb, bcell, bgroove, by in train_loader:
            bx = build_edge_features_torch(brgb.to(device), bcell.to(device), bgroove.to(device))
            by = by.to(device)
            optimizer.zero_grad()
            loss = F.cross_entropy(model(bx), by, label_smoothing=0.03)
            loss.backward()
            optimizer.step()
        scheduler.step()

        model.eval()
        ok = 0
        tot = 0
        with torch.no_grad():
            for brgb, bcell, bgroove, by in val_loader:
                bx = build_edge_features_torch(brgb.to(device), bcell.to(device), bgroove.to(device))
                by = by.to(device)
                ok += int((model(bx).argmax(1) == by).sum().item())
                tot += int(len(by))
        acc = ok / max(1, tot)
        print(f"Epoch {ep:02d}/{epochs} | val_acc={acc:.4f}")
        if acc >= best_acc:
            best_acc = acc
            best_state = {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}

    if best_state is not None:
        model.load_state_dict(best_state)

    out_path = Path(__file__).resolve().parents[1] / "src" / "witness_solver" / "models" / "edge_cnn.npz"
    export_npz(model, out_path)
    print(f"Exported pure-numpy edge weights to {out_path} ({out_path.stat().st_size / 1024:.1f} KB)")
    print(f"Total time: {time.perf_counter() - t0:.1f}s | Best val_acc={best_acc:.4f}")


if __name__ == "__main__":
    main()
