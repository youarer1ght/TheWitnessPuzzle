"""Pure-numpy inference engine for the folded Witness cell symbol CNN.

Zero PyTorch / ONNX / OpenCV dependencies — runs anywhere with numpy!
Loads `models/cell_cnn.npz` exported by `scripts/train_vision_cnn.py`.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np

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

_DEFAULT_WEIGHTS_PATH = Path(__file__).resolve().parent / "models" / "cell_cnn.npz"
_CACHED_WEIGHTS: dict[str, np.ndarray] | None = None
_WEIGHTS_CHECKED = False

EDGE_CLASSES: tuple[str, ...] = (
    "groove",
    "drawn",
    "hex_black",
    "hex_yellow",
    "hex_cyan",
    "broken",
    "start",
)
_DEFAULT_EDGE_WEIGHTS_PATH = Path(__file__).resolve().parent / "models" / "edge_cnn.npz"
_CACHED_EDGE_WEIGHTS: dict[str, np.ndarray] | None = None
_EDGE_WEIGHTS_CHECKED = False


def load_edge_cnn_weights(path: Path | None = None) -> dict[str, np.ndarray] | None:
    global _CACHED_EDGE_WEIGHTS, _EDGE_WEIGHTS_CHECKED
    if path is None and _EDGE_WEIGHTS_CHECKED:
        return _CACHED_EDGE_WEIGHTS
    target = path or _DEFAULT_EDGE_WEIGHTS_PATH
    if not target.exists():
        if path is None:
            _EDGE_WEIGHTS_CHECKED = True
            _CACHED_EDGE_WEIGHTS = None
        return None
    data = np.load(target, allow_pickle=False)
    weights = {k: data[k] for k in data.files}
    if path is None:
        _CACHED_EDGE_WEIGHTS = weights
        _EDGE_WEIGHTS_CHECKED = True
    return weights


def predict_edges_batch(
    rgb_batch: np.ndarray,
    cell_rgb: np.ndarray,
    groove_rgb: np.ndarray,
    weights: dict[str, np.ndarray] | None = None,
) -> list[dict[str, Any]] | None:
    """Batch pure-numpy inference on `(N, 32, 32, 3)` edge/vertex patches."""
    w = weights if weights is not None else load_edge_cnn_weights()
    if w is None or len(rgb_batch) == 0:
        return None

    rgb_f = rgb_batch.astype(np.float32)
    c_rgb = cell_rgb.astype(np.float32)[None, None, None, :]
    g_rgb = groove_rgb.astype(np.float32)[None, None, None, :]
    feat_hwc = np.concatenate([rgb_f / 255.0, (rgb_f - c_rgb) / 255.0, (rgb_f - g_rgb) / 255.0], axis=-1)
    x = np.transpose(feat_hwc, (0, 3, 1, 2)).astype(np.float32)

    x = _maxpool2d_2x2(_conv2d_3x3_pad1_relu(x, w["c1w"], w["c1b"]))
    x = _maxpool2d_2x2(_conv2d_3x3_pad1_relu(x, w["c2w"], w["c2b"]))
    x = _maxpool2d_2x2(_conv2d_3x3_pad1_relu(x, w["c3w"], w["c3b"]))

    feat = np.concatenate([x.mean(axis=(2, 3)), x.max(axis=(2, 3))], axis=1)
    feat = np.maximum(feat @ w["fc1w"].T + w["fc1b"][None, :], 0.0)
    probs = _softmax(feat @ w["headw"].T + w["headb"][None, :])

    classes = tuple(str(c) for c in w["classes"]) if "classes" in w else EDGE_CLASSES
    results: list[dict[str, Any]] = []
    for i in range(len(rgb_batch)):
        p = probs[i]
        best = int(np.argmax(p))
        results.append(
            {
                "label": classes[best],
                "confidence": float(p[best]),
                "probs": {classes[j]: float(p[j]) for j in range(len(classes))},
            }
        )
    return results


def load_cnn_weights(path: Path | None = None) -> dict[str, np.ndarray] | None:
    global _CACHED_WEIGHTS, _WEIGHTS_CHECKED
    if path is None and _WEIGHTS_CHECKED:
        return _CACHED_WEIGHTS
    target = path or _DEFAULT_WEIGHTS_PATH
    if not target.exists():
        if path is None:
            _WEIGHTS_CHECKED = True
            _CACHED_WEIGHTS = None
        return None
    data = np.load(target, allow_pickle=False)
    weights = {k: data[k] for k in data.files}
    if path is None:
        _CACHED_WEIGHTS = weights
        _WEIGHTS_CHECKED = True
    return weights


def _conv2d_3x3_pad1_relu(x: np.ndarray, w: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Fast vectorized 3x3 same-padded Conv2D + ReLU in pure numpy.

    x: (N, C_in, H, W)
    w: (C_out, C_in, 3, 3)
    b: (C_out,)
    """
    n, c_in, h, w_in = x.shape
    c_out = w.shape[0]
    padded = np.pad(x, ((0, 0), (0, 0), (1, 1), (1, 1)), mode="constant")
    # Build 9 shifted views -> im2col (N, H, W, C_in, 3, 3)
    cols = np.empty((n, c_in, 3, 3, h, w_in), dtype=np.float32)
    for dy in range(3):
        for dx in range(3):
            cols[:, :, dy, dx, :, :] = padded[:, :, dy: dy + h, dx: dx + w_in]
    # Reshape to (N*H*W, C_in*9) @ (C_in*9, C_out)
    cols_2d = cols.transpose(0, 4, 5, 1, 2, 3).reshape(n * h * w_in, c_in * 9)
    w_2d = w.reshape(c_out, c_in * 9).T
    out = cols_2d @ w_2d + b[None, :]
    np.maximum(out, 0.0, out=out)
    return out.reshape(n, h, w_in, c_out).transpose(0, 3, 1, 2)


def _maxpool2d_2x2(x: np.ndarray) -> np.ndarray:
    n, c, h, w = x.shape
    return x.reshape(n, c, h // 2, 2, w // 2, 2).max(axis=(3, 5))


def _softmax(logits: np.ndarray) -> np.ndarray:
    shifted = logits - np.max(logits, axis=1, keepdims=True)
    exp = np.exp(shifted)
    return exp / np.sum(exp, axis=1, keepdims=True)


def build_cnn_features(rgb_batch: np.ndarray, bg_batch: np.ndarray) -> np.ndarray:
    """Build `(N, 6, 40, 40)` features: normalized RGB + background-subtracted relative color."""
    rgb_norm = rgb_batch.astype(np.float32) / 255.0
    rel = (rgb_batch.astype(np.float32) - bg_batch.astype(np.float32)[:, None, None, :]) / 255.0
    feat = np.concatenate([rgb_norm, rel], axis=-1)
    return np.transpose(feat, (0, 3, 1, 2)).astype(np.float32)


def predict_cells_batch(
    rgb_batch: np.ndarray,
    bg_batch: np.ndarray,
    weights: dict[str, np.ndarray] | None = None,
) -> list[dict[str, Any]] | None:
    """Run batch inference on `(N, 40, 40, 3)` RGB crops + `(N, 3)` local_bg.

    Returns a list of prediction dicts per cell, or `None` if weights are unavailable.
    """
    w = weights if weights is not None else load_cnn_weights()
    if w is None or len(rgb_batch) == 0:
        return None

    x = build_cnn_features(rgb_batch, bg_batch)
    x = _maxpool2d_2x2(_conv2d_3x3_pad1_relu(x, w["c1w"], w["c1b"]))
    x = _maxpool2d_2x2(_conv2d_3x3_pad1_relu(x, w["c2w"], w["c2b"]))
    x = _maxpool2d_2x2(_conv2d_3x3_pad1_relu(x, w["c3w"], w["c3b"]))
    x = _conv2d_3x3_pad1_relu(x, w["c4w"], w["c4b"])

    avg_p = x.mean(axis=(2, 3))
    max_p = x.max(axis=(2, 3))
    feat = np.concatenate([avg_p, max_p], axis=1)
    feat = np.maximum(feat @ w["fc1w"].T + w["fc1b"][None, :], 0.0)

    cls_probs = _softmax(feat @ w["clsw"].T + w["clsb"][None, :])
    col_probs = _softmax(feat @ w["colw"].T + w["colb"][None, :])

    classes = tuple(str(c) for c in w["classes"]) if "classes" in w else CELL_CLASSES
    colors = tuple(str(c) for c in w["colors"]) if "colors" in w else COLOR_CLASSES

    results: list[dict[str, Any]] = []
    for i in range(len(rgb_batch)):
        cp = cls_probs[i]
        order = np.argsort(cp)[::-1]
        best_idx = int(order[0])
        second_idx = int(order[1])
        col_idx = int(np.argmax(col_probs[i]))
        results.append(
            {
                "label": classes[best_idx],
                "confidence": float(cp[best_idx]),
                "second_label": classes[second_idx],
                "second_confidence": float(cp[second_idx]),
                "empty_prob": float(cp[0]),
                "color": colors[col_idx],
                "color_confidence": float(col_probs[i][col_idx]),
            }
        )
    return results
