"""Jacquard Weave Float Analyzer & Auto-Binder.

In real saree weaving, excessively long uninterrupted warp or weft floats
(> 8-14 threads) snag easily. This module measures longest warp/weft floats
and inserts clean satin/twill binding stitches strictly inside solid regions,
leaving motif edges crisp.
"""

from __future__ import annotations

from typing import Dict, Any, Tuple

import cv2
import numpy as np


def _max_runs_1d(mask: np.ndarray, axis: int) -> Tuple[int, np.ndarray]:
    """Compute max contiguous True run length along axis (0=warp/col, 1=weft/row) and run lengths per cell."""
    h, w = mask.shape
    lengths = np.zeros((h, w), dtype=np.int32)
    max_run = 0

    if axis == 1:
        # Horizontal (weft floats)
        for y in range(h):
            row = mask[y]
            if not np.any(row):
                continue
            padded = np.concatenate(([False], row, [False]))
            diffs = np.diff(padded.astype(np.int8))
            starts = np.nonzero(diffs == 1)[0]
            ends = np.nonzero(diffs == -1)[0]
            for s, e in zip(starts, ends):
                run = int(e - s)
                lengths[y, s:e] = run
                if run > max_run:
                    max_run = run
    else:
        # Vertical (warp floats)
        for x in range(w):
            col = mask[:, x]
            if not np.any(col):
                continue
            padded = np.concatenate(([False], col, [False]))
            diffs = np.diff(padded.astype(np.int8))
            starts = np.nonzero(diffs == 1)[0]
            ends = np.nonzero(diffs == -1)[0]
            for s, e in zip(starts, ends):
                run = int(e - s)
                lengths[s:e, x] = run
                if run > max_run:
                    max_run = run

    return max_run, lengths


def analyze_floats(
    grid: np.ndarray,
    max_float: int = 10,
    bg_index: int = 0,
    include_ground: bool = False,
) -> Dict[str, Any]:
    """Analyze longest contiguous warp & weft floats across motif color indices."""
    h, w = grid.shape
    max_weft = 0
    max_warp = 0
    risk_mask = np.zeros((h, w), dtype=bool)

    for idx in np.unique(grid):
        if not include_ground and int(idx) == bg_index:
            continue
        mask = grid == idx
        w_run, w_lens = _max_runs_1d(mask, axis=1)
        v_run, v_lens = _max_runs_1d(mask, axis=0)
        max_weft = max(max_weft, w_run)
        max_warp = max(max_warp, v_run)
        risk_mask |= (w_lens > max_float) | (v_lens > max_float)

    risk_pct = float(np.count_nonzero(risk_mask) / max(1, grid.size) * 100.0)
    return {
        "max_weft_float": int(max_weft),
        "max_warp_float": int(max_warp),
        "limit": int(max_float),
        "risk_pixels": int(np.count_nonzero(risk_mask)),
        "risk_pct": round(risk_pct, 2),
        "risk_mask": risk_mask,
    }


def _build_binding_matrix(h: int, w: int, weave_type: str = "satin_8", step: int = 8) -> np.ndarray:
    """Create a periodic Jacquard binding stitch matrix (True = insert binding stitch)."""
    ys = np.arange(h)[:, None]
    xs = np.arange(w)[None, :]

    if weave_type == "twill_2x2":
        # Clean diagonal 1-in-4/1-in-6 twill bind
        p = max(4, min(step, 8))
        return ((ys + xs) % p) == 0
    if weave_type == "satin_5":
        # 5-end satin (move number = 2)
        return ((ys * 2 + xs) % 5) == 0
    # Default 8-end satin (move number = 3 — smoothest silk brocade binding)
    period = max(5, min(12, step))
    move = 3 if period % 3 != 0 else 5
    return ((ys * move + xs) % period) == 0


def bind_long_floats(
    grid: np.ndarray,
    max_float: int = 10,
    weave_type: str = "satin_8",
    margin: int = 1,
    bind_ground: bool = False,
    bg_index: int = 0,
    bind_to_index: int = 0,
) -> Tuple[np.ndarray, Dict[str, Any]]:
    """Insert clean satin/twill bindings inside oversized motif blocks.

    Protects crisp motif borders by eroding each region by ``margin`` pixels
    before applying binding points, ensuring outlines remain sharp.
    """
    h, w = grid.shape
    out = grid.copy()
    before_stats = analyze_floats(grid, max_float=max_float, bg_index=bg_index)

    bind_pattern = _build_binding_matrix(h, w, weave_type=weave_type, step=max(4, max_float - 2))
    erode_k = np.ones((max(1, margin) * 2 + 1, max(1, margin) * 2 + 1), np.uint8)
    stitches_added = 0

    for idx in np.unique(grid):
        idx_int = int(idx)
        if not bind_ground and idx_int == bg_index:
            continue

        mask = (grid == idx_int).astype(np.uint8)
        interior = cv2.erode(mask, erode_k) > 0
        if not np.any(interior):
            continue

        # Only bind pixels that actually participate in floats > max_float
        _, w_lens = _max_runs_1d(mask > 0, axis=1)
        _, v_lens = _max_runs_1d(mask > 0, axis=0)
        needs_bind = interior & ((w_lens > max_float) | (v_lens > max_float))

        apply_mask = needs_bind & bind_pattern
        target_idx = bg_index if idx_int != bg_index else bind_to_index
        if target_idx == idx_int:
            target_idx = 1 if idx_int == 0 else 0

        out[apply_mask] = np.uint8(target_idx)
        stitches_added += int(np.count_nonzero(apply_mask))

    after_stats = analyze_floats(out, max_float=max_float, bg_index=bg_index)
    return out, {
        "stitches_added": stitches_added,
        "before_max_weft": before_stats["max_weft_float"],
        "before_max_warp": before_stats["max_warp_float"],
        "after_max_weft": after_stats["max_weft_float"],
        "after_max_warp": after_stats["max_warp_float"],
        "before_risk_pixels": before_stats["risk_pixels"],
        "after_risk_pixels": after_stats["risk_pixels"],
    }
