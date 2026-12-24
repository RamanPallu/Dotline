"""Jaal / Dense Ground Motif Maker (inspired by Video 4 Dense Maker).

Extracts connected motif sub-elements from the current loom grid and packs
rotated/mirrored copies seamlessly into empty ground regions with optional
2x2 repeat wrap-around checking.
"""

from __future__ import annotations

import base64
import io
import time
from dataclasses import dataclass
from typing import List, Dict, Any, Tuple, Optional

import cv2
import numpy as np
from PIL import Image
from scipy import ndimage


@dataclass
class ExtractedMotif:
    """A sub-motif component isolated from the active canvas."""

    motif_id: int
    mask: np.ndarray            # bool (mh, mw)
    color_grid: np.ndarray      # uint8 (mh, mw)
    area: int
    width: int
    height: int
    preview_b64: str


def _render_motif_thumb(color_grid: np.ndarray, palette: List[str], bg_index: int = 0) -> str:
    """Render a small square thumbnail PNG data URL for the motif tray."""
    from dotline.core.project import hex_to_rgb
    h, w = color_grid.shape
    rgb = np.full((h, w, 3), 255, dtype=np.uint8)
    for idx in np.unique(color_grid):
        if int(idx) == bg_index:
            continue
        r, g, b = hex_to_rgb(palette[int(idx) % len(palette)])
        rgb[color_grid == idx] = (r, g, b)
    img = Image.fromarray(rgb, mode="RGB")
    img.thumbnail((64, 64), Image.Resampling.NEAREST)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def extract_submotifs(
    grid: np.ndarray,
    palette: List[str],
    bg_index: int = 0,
    join_px: int = 0,
    smallest_px: int = 12,
    largest_px: int = 25000,
    max_motifs: int = 36,
) -> List[ExtractedMotif]:
    """Extract candidate sub-motifs from the active grid for Jaal ground filling."""
    fg = (grid != bg_index).astype(np.uint8)
    if not np.any(fg):
        return []

    work = fg
    if join_px > 0:
        k = int(join_px) * 2 + 1
        work = cv2.dilate(fg, np.ones((k, k), np.uint8))

    num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(work, connectivity=8)
    motifs: List[ExtractedMotif] = []

    for lbl in range(1, num_labels):
        x = int(stats[lbl, cv2.CC_STAT_LEFT])
        y = int(stats[lbl, cv2.CC_STAT_TOP])
        w = int(stats[lbl, cv2.CC_STAT_WIDTH])
        h = int(stats[lbl, cv2.CC_STAT_HEIGHT])
        comp_mask = (labels[y : y + h, x : x + w] == lbl) & (fg[y : y + h, x : x + w] > 0)
        area = int(np.count_nonzero(comp_mask))
        if area < smallest_px or area > largest_px:
            continue

        sub_grid = np.where(comp_mask, grid[y : y + h, x : x + w], np.uint8(bg_index))
        motifs.append(
            ExtractedMotif(
                motif_id=len(motifs) + 1,
                mask=comp_mask,
                color_grid=sub_grid,
                area=area,
                width=w,
                height=h,
                preview_b64=_render_motif_thumb(sub_grid, palette, bg_index=bg_index),
            )
        )

    # Prefer varied medium-to-small filler motifs first, capped at max_motifs
    motifs.sort(key=lambda m: -m.area)
    if len(motifs) > max_motifs:
        motifs = motifs[:max_motifs]
        for i, m in enumerate(motifs, 1):
            m.motif_id = i
    return motifs


def _rotate_motif(mask: np.ndarray, color_grid: np.ndarray, angle_deg: float, bg_index: int = 0) -> Tuple[np.ndarray, np.ndarray]:
    """Rotate a discrete motif crisply using nearest-neighbor without blurring."""
    if abs(angle_deg) < 1.0:
        return mask, color_grid
    if abs(angle_deg - 90.0) < 1.0:
        return np.rot90(mask, 1), np.rot90(color_grid, 1)
    if abs(angle_deg - 180.0) < 1.0:
        return np.rot90(mask, 2), np.rot90(color_grid, 2)
    if abs(angle_deg - 270.0) < 1.0:
        return np.rot90(mask, 3), np.rot90(color_grid, 3)

    h, w = mask.shape
    diag = int(np.ceil(np.hypot(w, h))) + 4
    pad_m = np.zeros((diag, diag), dtype=np.uint8)
    pad_c = np.full((diag, diag), bg_index, dtype=np.uint8)
    oy = (diag - h) // 2
    ox = (diag - w) // 2
    pad_m[oy : oy + h, ox : ox + w] = mask.astype(np.uint8)
    pad_c[oy : oy + h, ox : ox + w] = color_grid

    mat = cv2.getRotationMatrix2D((diag / 2.0, diag / 2.0), angle_deg, 1.0)
    rot_m = cv2.warpAffine(pad_m, mat, (diag, diag), flags=cv2.INTER_NEAREST, borderValue=0) > 0
    rot_c = cv2.warpAffine(pad_c, mat, (diag, diag), flags=cv2.INTER_NEAREST, borderValue=bg_index)

    ys, xs = np.nonzero(rot_m)
    if not ys.size:
        return mask, color_grid
    y0, y1 = int(ys.min()), int(ys.max()) + 1
    x0, x1 = int(xs.min()), int(xs.max()) + 1
    return rot_m[y0:y1, x0:x1], rot_c[y0:y1, x0:x1]


def generate_dense_jaal(
    grid: np.ndarray,
    palette: List[str],
    selected_indices: Optional[List[int]] = None,
    min_gap_px: int = 4,
    target_fill_pct: float = 40.0,
    rotation_mode: str = "any",  # "none" | "90" | "any"
    allow_mirror: bool = True,
    tile_wrap: bool = True,
    join_px: int = 0,
    smallest_px: int = 12,
    seed: int = 42,
    bg_index: int = 0,
) -> Dict[str, Any]:
    """Pack sub-motifs seamlessly into open ground around existing motifs."""
    t0 = time.perf_counter()
    h, w = grid.shape
    total_cells = max(1, h * w)

    motifs = extract_submotifs(
        grid,
        palette=palette,
        bg_index=bg_index,
        join_px=join_px,
        smallest_px=smallest_px,
    )
    if selected_indices:
        sel = set(int(i) for i in selected_indices)
        filtered = [m for m in motifs if m.motif_id in sel]
        if filtered:
            motifs = filtered

    out_grid = grid.copy()
    new_mask = np.zeros((h, w), dtype=bool)
    occupied = grid != bg_index

    free_before = float(np.count_nonzero(~occupied) / total_cells * 100.0)
    if not motifs:
        return {
            "grid": out_grid,
            "new_copies_mask": new_mask,
            "copies_placed": 0,
            "free_ground_before_pct": round(free_before, 1),
            "free_ground_after_pct": round(free_before, 1),
            "elapsed_ms": int((time.perf_counter() - t0) * 1000),
        }

    rng = np.random.default_rng(seed)
    gap = max(1, int(min_gap_px))

    # Build padded collision map (with 2x2 wrap if tile_wrap=True)
    def build_forbidden(occ: np.ndarray) -> np.ndarray:
        if tile_wrap:
            tiled = np.tile(occ.astype(np.uint8), (3, 3))
            dil = cv2.dilate(tiled, np.ones((gap * 2 + 1, gap * 2 + 1), np.uint8))
            return dil[h : 2 * h, w : 2 * w] > 0
        return cv2.dilate(occ.astype(np.uint8), np.ones((gap * 2 + 1, gap * 2 + 1), np.uint8)) > 0

    forbidden = build_forbidden(occupied)
    target_occupied_frac = min(0.88, (1.0 - free_before / 100.0) + (target_fill_pct / 100.0) * (free_before / 100.0))

    # Pre-generate rotated variants for fast placement
    variants: List[Tuple[np.ndarray, np.ndarray, int]] = []
    if rotation_mode == "none":
        angles = [0.0]
    elif rotation_mode == "90":
        angles = [0.0, 90.0, 180.0, 270.0]
    else:
        angles = [0.0, 30.0, 60.0, 90.0, 120.0, 150.0, 180.0, 210.0, 240.0, 270.0, 300.0, 330.0]

    for m in motifs:
        for ang in angles:
            rm, rc = _rotate_motif(m.mask, m.color_grid, ang, bg_index=bg_index)
            if rm.shape[0] < h and rm.shape[1] < w:
                variants.append((rm, rc, int(np.count_nonzero(rm))))
            if allow_mirror and ang in (0.0, 90.0):
                fm, fc = np.fliplr(rm), np.fliplr(rc)
                if fm.shape[0] < h and fm.shape[1] < w:
                    variants.append((fm, fc, int(np.count_nonzero(fm))))

    # Sort larger motifs early, then smaller motifs fill tight pockets!
    variants.sort(key=lambda v: -v[2])

    copies_placed = 0
    max_attempts = min(900, max(200, len(variants) * 14))

    # Periodic distance transform identifies open ground pockets rapidly
    dist_map = ndimage.distance_transform_edt(~(np.tile(occupied, (3, 3)) if tile_wrap else occupied))
    if tile_wrap:
        dist_map = dist_map[h : 2 * h, w : 2 * w]

    candidate_ys, candidate_xs = np.nonzero(~forbidden)
    for attempt in range(max_attempts):
        if np.count_nonzero(occupied) / total_cells >= target_occupied_frac:
            break
        if candidate_ys.size == 0:
            break

        # Recompute candidate pool periodically to keep placement snappy
        if attempt > 0 and attempt % 80 == 0:
            forbidden = build_forbidden(occupied)
            candidate_ys, candidate_xs = np.nonzero(~forbidden)
            if candidate_ys.size == 0:
                break

        # Pick an open ground spot biased toward larger open gaps early on
        idx_pick = int(rng.integers(0, candidate_ys.size))
        cy = int(candidate_ys[idx_pick])
        cx = int(candidate_xs[idx_pick])
        local_r = float(dist_map[cy, cx]) if attempt < 80 else 999.0

        # Choose a motif variant that roughly fits the local gap
        v_idx = int(rng.integers(0, len(variants)))
        rm, rc, area = variants[v_idx]
        mh, mw = rm.shape
        if attempt < 80 and min(mh, mw) > local_r * 2.4 + 4:
            # Try a smaller variant
            small_pool = [v for v in variants if max(v[0].shape) <= max(8, int(local_r * 2.5))]
            if small_pool:
                rm, rc, area = small_pool[int(rng.integers(0, len(small_pool)))]
                mh, mw = rm.shape

        top = cy - mh // 2
        left = cx - mw // 2

        if not tile_wrap and (top < 0 or left < 0 or top + mh > h or left + mw > w):
            continue

        # Check collision with forbidden region (toroidally if tile_wrap)
        ys_m, xs_m = np.nonzero(rm)
        ty = (top + ys_m) % h if tile_wrap else (top + ys_m)
        tx = (left + xs_m) % w if tile_wrap else (left + xs_m)

        if np.any(forbidden[ty, tx]):
            continue

        # Place motif cleanly!
        out_grid[ty, tx] = rc[ys_m, xs_m]
        occupied[ty, tx] = True
        new_mask[ty, tx] = True
        copies_placed += 1

        # Dilate newly occupied bounding box locally into `forbidden`
        pad_y = np.arange(-gap, gap + 1)
        pad_x = np.arange(-gap, gap + 1)
        # Fast local update: dilate just the bounding region
        y0_b = top - gap
        x0_b = left - gap
        if not tile_wrap:
            sub_y0 = max(0, y0_b)
            sub_y1 = min(h, top + mh + gap)
            sub_x0 = max(0, x0_b)
            sub_x1 = min(w, left + mw + gap)
            forbidden[sub_y0:sub_y1, sub_x0:sub_x1] |= (
                cv2.dilate(occupied[sub_y0:sub_y1, sub_x0:sub_x1].astype(np.uint8), np.ones((gap * 2 + 1, gap * 2 + 1), np.uint8)) > 0
            )
        else:
            # Stamp small dilation box around placed coordinates
            for dy in (-gap, 0, gap):
                for dx in (-gap, 0, gap):
                    forbidden[(ty + dy) % h, (tx + dx) % w] = True
            # Full exact refresh every 12 placements
            if copies_placed % 12 == 0:
                forbidden = build_forbidden(occupied)

    free_after = float(np.count_nonzero(~occupied) / total_cells * 100.0)
    return {
        "grid": out_grid,
        "new_copies_mask": new_mask,
        "copies_placed": copies_placed,
        "free_ground_before_pct": round(free_before, 1),
        "free_ground_after_pct": round(free_after, 1),
        "elapsed_ms": int((time.perf_counter() - t0) * 1000),
    }
