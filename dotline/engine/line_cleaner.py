"""1-pixel outline cleanup, anti-aliasing stripper, and Zhang-Suen thinning."""

from __future__ import annotations

import cv2
import numpy as np


def _zhang_suen_step(img: np.ndarray, step: int) -> np.ndarray:
    """Perform one vectorized sub-iteration of Zhang-Suen thinning on binary uint8 (0/1)."""
    p2 = img[0:-2, 1:-1]
    p3 = img[0:-2, 2:]
    p4 = img[1:-1, 2:]
    p5 = img[2:, 2:]
    p6 = img[2:, 1:-1]
    p7 = img[2:, 0:-2]
    p8 = img[1:-1, 0:-2]
    p9 = img[0:-2, 0:-2]
    center = img[1:-1, 1:-1]

    neighbors = p2 + p3 + p4 + p5 + p6 + p7 + p8 + p9
    # Count 0 -> 1 transitions in clockwise ring
    transitions = (
        ((p2 == 0) & (p3 == 1)).astype(np.uint8)
        + ((p3 == 0) & (p4 == 1)).astype(np.uint8)
        + ((p4 == 0) & (p5 == 1)).astype(np.uint8)
        + ((p5 == 0) & (p6 == 1)).astype(np.uint8)
        + ((p6 == 0) & (p7 == 1)).astype(np.uint8)
        + ((p7 == 0) & (p8 == 1)).astype(np.uint8)
        + ((p8 == 0) & (p9 == 1)).astype(np.uint8)
        + ((p9 == 0) & (p2 == 1)).astype(np.uint8)
    )

    if step == 0:
        cond_a = (p2 * p4 * p6) == 0
        cond_b = (p4 * p6 * p8) == 0
    else:
        cond_a = (p2 * p4 * p8) == 0
        cond_b = (p2 * p6 * p8) == 0

    remove = (center == 1) & (neighbors >= 2) & (neighbors <= 6) & (transitions == 1) & cond_a & cond_b
    out = img.copy()
    out[1:-1, 1:-1][remove] = 0
    return out


def _neighbor_degree(binary: np.ndarray) -> np.ndarray:
    """Compute exact 8-connected neighbor count for every cell using pure NumPy."""
    p = np.pad(binary.astype(np.uint8), 1, mode="constant", constant_values=0)
    return (
        p[0:-2, 0:-2] + p[0:-2, 1:-1] + p[0:-2, 2:]
        + p[1:-1, 0:-2] + p[1:-1, 2:]
        + p[2:, 0:-2] + p[2:, 1:-1] + p[2:, 2:]
    )


def _prune_short_spurs(skel: np.ndarray, iterations: int = 2) -> np.ndarray:
    """Remove tiny 1-2px hair spurs attached to junctions without shortening true open curves."""
    if iterations <= 0:
        return skel
    out = (skel > 0).astype(np.uint8)
    for _ in range(iterations):
        deg = _neighbor_degree(out)
        endpoints = (out == 1) & (deg == 1)
        if not np.any(endpoints):
            break
        # Dilate junction cells (deg >= 3) by 1px: only prune endpoints touching a junction!
        junctions = (out == 1) & (deg >= 3)
        near_junction = cv2.dilate(junctions.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
        mask_prune = endpoints & near_junction
        if not np.any(mask_prune):
            break
        out[mask_prune] = 0
    return out


def thin_binary_mask(
    mask: np.ndarray,
    heal_gaps: bool = False,
    prune_spurs: int = 2,
    min_component_size: int = 2,
    max_iters: int = 40,
) -> np.ndarray:
    """Thin a boolean/binary mask to crisp 1-pixel topological outlines."""
    work = np.pad((mask > 0).astype(np.uint8), 1, mode="constant", constant_values=0)

    if heal_gaps:
        work = cv2.morphologyEx(work, cv2.MORPH_CLOSE, np.ones((2, 2), np.uint8))

    for _ in range(max_iters):
        step1 = _zhang_suen_step(work, 0)
        step2 = _zhang_suen_step(step1, 1)
        if np.array_equal(step2, work):
            break
        work = step2

    skel = work[1:-1, 1:-1]
    if prune_spurs > 0:
        skel = _prune_short_spurs(skel, iterations=prune_spurs)

    if min_component_size > 1:
        num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(skel, connectivity=8)
        if num_labels > 1:
            keep = stats[:, cv2.CC_STAT_AREA] >= min_component_size
            keep[0] = False
            skel = np.where(keep[labels], np.uint8(1), np.uint8(0))

    return skel > 0


def clean_outlines_grid(
    grid: np.ndarray,
    palette: list[str] | None = None,
    bg_index: int = 0,
    target_index: int = 1,
    thin_to_1px: bool = True,
    strip_faint: bool = True,
    heal_gaps: bool = False,
    min_speck_size: int = 2,
    prune_spurs: int = 2,
) -> tuple[np.ndarray, dict]:
    """Clean messy, anti-aliased, or multi-pixel outlines on an indexed loom grid.

    When ``strip_faint`` is True and ``palette`` is provided, light anti-aliased
    grey/pastel fringe colors (close in luminance to background) are automatically
    removed before thinning strokes into crisp 1-px loom outlines.
    """
    h, w = grid.shape
    fg_mask = grid != bg_index

    stripped_indices: list[int] = []
    if strip_faint and palette:
        # Compute background luminance and strip colors with >82% similarity to bg
        from dotline.core.project import hex_to_rgb
        bg_rgb = np.array(hex_to_rgb(palette[bg_index]), dtype=np.float32)
        used = np.unique(grid)
        if len(used) > 2:
            # Keep strongly saturated or dark colors; drop faint anti-alias greys
            dists = {}
            for idx in used:
                if idx == bg_index:
                    continue
                c_rgb = np.array(hex_to_rgb(palette[int(idx)]), dtype=np.float32)
                dists[int(idx)] = float(np.linalg.norm(c_rgb - bg_rgb))
            max_dist = max(dists.values()) if dists else 0.0
            if max_dist > 30.0:
                cutoff = max_dist * 0.34
                for idx, d in dists.items():
                    if d < cutoff:
                        fg_mask[grid == idx] = False
                        stripped_indices.append(idx)

    before_px = int(np.count_nonzero(grid != bg_index))

    if thin_to_1px:
        cleaned_mask = thin_binary_mask(
            fg_mask,
            heal_gaps=heal_gaps,
            prune_spurs=prune_spurs,
            min_component_size=min_speck_size,
        )
        out = np.full((h, w), bg_index, dtype=np.uint8)
        out[cleaned_mask] = np.uint8(target_index)
    else:
        # De-speckle only, preserving original active color indices
        mask_u8 = fg_mask.astype(np.uint8)
        if heal_gaps:
            mask_u8 = cv2.morphologyEx(mask_u8, cv2.MORPH_CLOSE, np.ones((2, 2), np.uint8))
        if min_speck_size > 1:
            num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(mask_u8, connectivity=8)
            keep = stats[:, cv2.CC_STAT_AREA] >= min_speck_size
            keep[0] = False
            mask_u8 = np.where(keep[labels], np.uint8(1), np.uint8(0))
        out = np.where(mask_u8 > 0, np.where(grid != bg_index, grid, np.uint8(target_index)), np.uint8(bg_index)).astype(np.uint8)

    after_px = int(np.count_nonzero(out != bg_index))
    return out, {
        "before_active_pixels": before_px,
        "after_active_pixels": after_px,
        "stripped_aa_indices": stripped_indices,
    }
