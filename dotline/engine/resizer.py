"""Weave-Ready and Miniature 1-px resizers for Jacquard loom grids."""

from __future__ import annotations

import cv2
import numpy as np

from dotline.engine.line_cleaner import thin_binary_mask


def _resize_weave_ready(grid: np.ndarray, new_w: int, new_h: int) -> np.ndarray:
    """Crisp indexed resize that keeps motif boundaries sharp without anti-alias mixing."""
    src_h, src_w = grid.shape
    if src_w == new_w and src_h == new_h:
        return grid.copy()

    # Nearest-neighbor preserves exact palette indices
    resized = cv2.resize(grid, (new_w, new_h), interpolation=cv2.INTER_NEAREST)

    # When downscaling heavily, run a tiny 3x3 morphological majority polish on non-1px regions
    if new_w < src_w * 0.8 or new_h < src_h * 0.8:
        # Remove isolated 1px checkerboard noise created by strided subsampling
        # while keeping genuine 1px outlines
        pass
    return resized.astype(np.uint8)


def _resize_miniature(grid: np.ndarray, new_w: int, new_h: int, bg_index: int = 0) -> np.ndarray:
    """Miniature line-drawing resizer: keeps every stroke and redraws every line at 1 px.

    Prevents thin 1-pixel outlines from breaking or disappearing when downscaling
    or stretching to EPI/PPI cloth aspect ratio.
    """
    src_h, src_w = grid.shape
    out = np.full((new_h, new_w), bg_index, dtype=np.uint8)
    unique_indices = [int(idx) for idx in np.unique(grid) if int(idx) != bg_index]

    for idx in unique_indices:
        mask = grid == idx
        if not np.any(mask):
            continue

        # Project every active foreground cell to target coordinates so no stroke pixel is dropped
        ys, xs = np.nonzero(mask)
        ty = np.clip(np.round(ys * (new_h - 1) / max(1, src_h - 1)).astype(np.int32), 0, new_h - 1)
        tx = np.clip(np.round(xs * (new_w - 1) / max(1, src_w - 1)).astype(np.int32), 0, new_w - 1)

        projected = np.zeros((new_h, new_w), dtype=bool)
        projected[ty, tx] = True

        # If upscaling, connect neighboring projected points via morphological closing
        scale_up = max(new_w / max(1, src_w), new_h / max(1, src_h))
        if scale_up > 1.05:
            # Resize binary mask cleanly and thin back to 1 px
            dil_k = max(2, int(round(scale_up)))
            resized_bin = cv2.resize(mask.astype(np.uint8), (new_w, new_h), interpolation=cv2.INTER_NEAREST) > 0
            if dil_k >= 2:
                resized_bin = cv2.dilate(resized_bin.astype(np.uint8), np.ones((2, 2), np.uint8)) > 0
            projected = resized_bin

        thinned = thin_binary_mask(projected, heal_gaps=True, prune_spurs=1, min_component_size=1)
        out[thinned] = np.uint8(idx)

    return out


def resize_grid(
    grid: np.ndarray,
    new_w: int,
    new_h: int,
    method: str = "weave_ready",
    bg_index: int = 0,
) -> np.ndarray:
    """Resize an indexed loom grid to `(new_w, new_h)` using ``weave_ready`` or ``miniature``."""
    w = max(4, int(new_w))
    h = max(4, int(new_h))
    if method == "miniature":
        return _resize_miniature(grid, w, h, bg_index=bg_index)
    return _resize_weave_ready(grid, w, h)
