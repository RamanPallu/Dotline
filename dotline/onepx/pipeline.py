"""Deterministic 1-Px Line Studio processing pipeline (P1-P5, R1-R8, Q1-Q4)."""

from __future__ import annotations

import math
from typing import Any, Callable, Dict, List, Optional, Tuple

import cv2
import numpy as np

from dotline.engine.converter import decode_image_bytes
from dotline.engine.geometry import rasterize_bresenham
from dotline.engine.line_cleaner import _neighbor_degree, _zhang_suen_step
from dotline.native import (
    native_enforce_strict_1px,
    native_symmetric_thick_n,
    native_zhang_suen_thin,
)
from dotline.onepx.calibration import (
    apply_mirror_symmetry,
    compute_calibrated_grid_size,
    prescale_image_for_loom,
)
from dotline.onepx.models import OnePxCalibration, PipelineConfig
from dotline.onepx.svg_io import rasterize_svg_to_grid
from dotline.onepx.vectorize import douglas_peucker, trace_binary_paths, vectorize_and_rasterize

ProgressCb = Optional[Callable[[int, str], None]]


def _guo_hall_step(img: np.ndarray, step: int) -> np.ndarray:
    """Vectorized Guo-Hall thinning sub-iteration on binary uint8 (0/1)."""
    p2 = img[0:-2, 1:-1]
    p3 = img[0:-2, 2:]
    p4 = img[1:-1, 2:]
    p5 = img[2:, 2:]
    p6 = img[2:, 1:-1]
    p7 = img[2:, 0:-2]
    p8 = img[1:-1, 0:-2]
    p9 = img[0:-2, 0:-2]
    center = img[1:-1, 1:-1]

    c = (
        ((p2 == 0) & ((p3 == 1) | (p4 == 1))).astype(np.uint8)
        + ((p4 == 0) & ((p5 == 1) | (p6 == 1))).astype(np.uint8)
        + ((p6 == 0) & ((p7 == 1) | (p8 == 1))).astype(np.uint8)
        + ((p8 == 0) & ((p9 == 1) | (p2 == 1))).astype(np.uint8)
    )
    n1 = (p9 | p2) + (p3 | p4) + (p5 | p6) + (p7 | p8)
    n2 = (p2 | p3) + (p4 | p5) + (p6 | p7) + (p8 | p9)
    n = np.minimum(n1, n2)
    m = ((p2 | p3 | (1 - p5)) & p4) if step == 0 else ((p6 | p7 | (1 - p9)) & p8)

    remove = (center == 1) & (c == 1) & (n >= 2) & (n <= 3) & (m == 0)
    out = img.copy()
    out[1:-1, 1:-1][remove] = 0
    return out


def _thin_crop(mask: np.ndarray, algorithm: str = "zhang_suen", max_iters: int = 120) -> np.ndarray:
    """Thin a binary boolean mask tightly cropped to its active bounding box (native C accelerated)."""
    if algorithm == "zhang_suen":
        nat = native_zhang_suen_thin(mask, max_iters=max_iters)
        if nat is not None:
            return nat
    ys, xs = np.nonzero(mask)
    if ys.size == 0:
        return np.zeros_like(mask, dtype=bool)
    y0, y1 = int(ys.min()), int(ys.max()) + 1
    x0, x1 = int(xs.min()), int(xs.max()) + 1
    work = np.pad(mask[y0:y1, x0:x1].astype(np.uint8), 1, mode="constant", constant_values=0)
    step_fn = _guo_hall_step if algorithm == "guo_hall" else _zhang_suen_step

    for _ in range(max_iters):
        s1 = step_fn(work, 0)
        s2 = step_fn(s1, 1)
        if np.array_equal(s2, work):
            break
        work = s2

    out = np.zeros_like(mask, dtype=bool)
    out[y0:y1, x0:x1] = work[1:-1, 1:-1] > 0
    return out


def thin_mask_tiled(
    mask: np.ndarray,
    algorithm: str = "zhang_suen",
    seamless: bool = False,
    tile_size: int = 1024,
    margin: int = 32,
    progress_cb: ProgressCb = None,
) -> np.ndarray:
    """Fast deterministic thinning supporting huge grids (e.g. 4000x12000) via overlapping tiles."""
    h, w = mask.shape
    if seamless:
        pad = min(margin, h, w)
        padded = np.pad(mask, pad, mode="wrap")
        thinned = thin_mask_tiled(
            padded,
            algorithm=algorithm,
            seamless=False,
            tile_size=tile_size,
            margin=margin,
            progress_cb=progress_cb,
        )
        return thinned[pad : pad + h, pad : pad + w]

    if h * w <= 1_500_000:
        return _thin_crop(mask, algorithm=algorithm)

    out = np.zeros((h, w), dtype=bool)
    rows = list(range(0, h, tile_size))
    cols = list(range(0, w, tile_size))
    total_tiles = max(1, len(rows) * len(cols))
    done = 0

    for ty0 in rows:
        ty1 = min(h, ty0 + tile_size)
        py0 = max(0, ty0 - margin)
        py1 = min(h, ty1 + margin)
        for tx0 in cols:
            tx1 = min(w, tx0 + tile_size)
            px0 = max(0, tx0 - margin)
            px1 = min(w, tx1 + margin)
            sub = mask[py0:py1, px0:px1]
            if np.any(sub):
                th = _thin_crop(sub, algorithm=algorithm)
                out[ty0:ty1, tx0:tx1] = th[ty0 - py0 : ty1 - py0, tx0 - px0 : tx1 - px0]
            done += 1
            if progress_cb and (done % 4 == 0 or done == total_tiles):
                pct = 20 + int((done / total_tiles) * 55)
                progress_cb(pct, f"Thinning tile {done}/{total_tiles}…")

    return out


def _n8_components_count(win: np.ndarray) -> int:
    """Count 8-connected foreground components in the 8 surrounding neighbors of a 3x3 window."""
    # Clockwise ring indices in 3x3: (0,1),(0,2),(1,2),(2,2),(2,1),(2,0),(1,0),(0,0)
    ring = [
        bool(win[0, 1]), bool(win[0, 2]), bool(win[1, 2]), bool(win[2, 2]),
        bool(win[2, 1]), bool(win[2, 0]), bool(win[1, 0]), bool(win[0, 0]),
    ]
    # Standard 8-connected crossing count over the 8-ring:
    # A 0->1 transition along the 8-ring (with diagonal corners bridged by orthogonals)
    # Using explicit BFS on the 8 neighbor cells for 100% exactness:
    coords = [(0, 1), (0, 2), (1, 2), (2, 2), (2, 1), (2, 0), (1, 0), (0, 0)]
    active = {c for c, flag in zip(coords, ring) if flag}
    if not active:
        return 0
    comps = 0
    while active:
        comps += 1
        stack = [active.pop()]
        while stack:
            cy, cx = stack.pop()
            for ny, nx in list(active):
                if abs(ny - cy) <= 1 and abs(nx - cx) <= 1:
                    active.remove((ny, nx))
                    stack.append((ny, nx))
    return comps


def _n4_count(win: np.ndarray) -> int:
    return int(win[0, 1]) + int(win[1, 0]) + int(win[1, 2]) + int(win[2, 1])


def _is_true_junction_3x3(win: np.ndarray) -> bool:
    """Return True if center cell is a real 3-way or 4-way junction."""
    if _n4_count(win) >= 3:
        return True
    return _n8_components_count(win) >= 3


def enforce_strict_1px(mask: np.ndarray, connectivity: int = 8) -> np.ndarray:
    """Enforce R1 & R3: remove redundant L-corners / 2x2 thick clusters, then apply 8 or 4 connectivity."""
    nat = native_enforce_strict_1px(mask, connectivity=connectivity)
    if nat is not None:
        return nat
    work = np.pad((mask > 0).astype(np.uint8), 1, mode="constant", constant_values=0)
    h, w = work.shape

    # Step 1: Strip redundant 8-simple pixels inside 2x2 blocks of sum >= 3 (R1)
    changed = True
    while changed:
        changed = False
        b2 = work[:-1, :-1] + work[:-1, 1:] + work[1:, :-1] + work[1:, 1:]
        bad_tl = b2 >= 3
        if not np.any(bad_tl):
            break
        cand = np.zeros_like(work, dtype=bool)
        cand[:-1, :-1] |= bad_tl
        cand[:-1, 1:] |= bad_tl
        cand[1:, :-1] |= bad_tl
        cand[1:, 1:] |= bad_tl
        cand &= work == 1
        cand[0, :] = cand[-1, :] = cand[:, 0] = cand[:, -1] = False

        ys, xs = np.nonzero(cand)
        for y, x in zip(ys.tolist(), xs.tolist()):
            # Confirm pixel is STILL part of a >=3 2x2 cluster
            max_b = max(
                int(work[y - 1 : y + 1, x - 1 : x + 1].sum()),
                int(work[y - 1 : y + 1, x : x + 2].sum()),
                int(work[y : y + 2, x - 1 : x + 1].sum()),
                int(work[y : y + 2, x : x + 2].sum()),
            )
            if max_b < 3:
                continue
            win = work[y - 1 : y + 2, x - 1 : x + 2]
            deg8 = int(win.sum()) - 1
            if deg8 < 2:
                continue
            if _n4_count(win) >= 3 and max_b < 4:
                continue
            if _n8_components_count(win) == 1:
                work[y, x] = 0
                changed = True

    out = work[1:-1, 1:-1]

    # Step 2: If 4-connected mode is selected, bridge diagonal-only jumps with 1 staircase pixel (R3)
    if connectivity == 4:
        # Check diagonal pairs (TL<->BR) and (TR<->BL) where both orthogonal bridges are 0
        tl_br = (out[:-1, :-1] == 1) & (out[1:, 1:] == 1) & (out[:-1, 1:] == 0) & (out[1:, :-1] == 0)
        ys, xs = np.nonzero(tl_br)
        for y, x in zip(ys.tolist(), xs.tolist()):
            # Prefer filling upper-right corner unless that touches an adjacent line unnecessarily
            out[y, x + 1] = 1

        tr_bl = (out[:-1, 1:] == 1) & (out[1:, :-1] == 1) & (out[:-1, :-1] == 0) & (out[1:, 1:] == 0)
        ys, xs = np.nonzero(tr_bl)
        for y, x in zip(ys.tolist(), xs.tolist()):
            out[y, x] = 1

    return out > 0


def prune_spurs(mask: np.ndarray, max_spur_len: int = 4) -> np.ndarray:
    """Remove spurs/hairs shorter than `max_spur_len` attached to junctions (R4)."""
    if max_spur_len <= 0 or not np.any(mask):
        return mask > 0
    work = (mask > 0).astype(np.uint8)
    h, w = work.shape
    neighbors = [(-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (-1, 1), (1, -1), (1, 1)]

    for _ in range(max_spur_len + 2):
        deg = _neighbor_degree(work)
        ep_ys, ep_xs = np.nonzero((work == 1) & (deg == 1))
        if ep_ys.size == 0:
            break
        removed_any = False
        for sy, sx in zip(ep_ys.tolist(), ep_xs.tolist()):
            if work[sy, sx] == 0:
                continue
            branch: List[Tuple[int, int]] = [(sy, sx)]
            cy, cx = sy, sx
            hit_junction = False
            while len(branch) < max_spur_len:
                nxt = None
                for dy, dx in neighbors:
                    ny, nx = cy + dy, cx + dx
                    if 0 <= ny < h and 0 <= nx < w and work[ny, nx] == 1 and (ny, nx) not in branch:
                        nxt = (ny, nx)
                        break
                if nxt is None:
                    break
                ny, nx = nxt
                if deg[ny, nx] >= 3:
                    hit_junction = True
                    break
                branch.append((ny, nx))
                if deg[ny, nx] == 1:
                    break
                cy, cx = ny, nx
            if hit_junction and len(branch) < max_spur_len:
                for by, bx in branch:
                    work[by, bx] = 0
                removed_any = True
        if not removed_any:
            break
    return work > 0


def remove_orphan_fragments(mask: np.ndarray, min_len: int = 3, connectivity: int = 8) -> np.ndarray:
    """Drop orphan pixels and fragments strictly shorter than `min_len` pixels (R4)."""
    if min_len <= 1 or not np.any(mask):
        return mask > 0
    num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(
        (mask > 0).astype(np.uint8), connectivity=8 if connectivity == 8 else 4
    )
    if num_labels <= 1:
        return mask > 0
    keep = stats[:, cv2.CC_STAT_AREA] >= min_len
    keep[0] = False
    return keep[labels]


def _endpoint_tangent(work: np.ndarray, sy: int, sx: int, steps: int = 5) -> Tuple[float, float]:
    h, w = work.shape
    path = [(sy, sx)]
    visited = {(sy, sx)}
    cur = (sy, sx)
    neighbors = [(-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (-1, 1), (1, -1), (1, 1)]
    for _ in range(steps):
        cy, cx = cur
        nxt = None
        for dy, dx in neighbors:
            ny, nx = cy + dy, cx + dx
            if 0 <= ny < h and 0 <= nx < w and work[ny, nx] == 1 and (ny, nx) not in visited:
                nxt = (ny, nx)
                break
        if nxt is None:
            break
        visited.add(nxt)
        path.append(nxt)
        cur = nxt
    if len(path) < 2:
        return 0.0, 0.0
    dy = float(path[0][0] - path[-1][0])
    dx = float(path[0][1] - path[-1][1])
    norm = math.hypot(dy, dx)
    return (dy / norm, dx / norm) if norm > 1e-6 else (0.0, 0.0)


def bridge_endpoint_gaps(mask: np.ndarray, max_gap_px: int = 2, seamless: bool = False) -> np.ndarray:
    """Close small gaps of up to `max_gap_px` empty pixels between facing endpoints (R5)."""
    if max_gap_px <= 0 or not np.any(mask):
        return mask > 0
    h, w = mask.shape
    if seamless:
        pad = max(8, max_gap_px + 4)
        if h >= pad and w >= pad:
            padded = np.pad(mask, pad, mode="wrap")
            bridged = bridge_endpoint_gaps(padded, max_gap_px=max_gap_px, seamless=False)
            return bridged[pad : pad + h, pad : pad + w]

    work = (mask > 0).astype(np.uint8)
    deg = _neighbor_degree(work)
    eps = list(zip(*np.nonzero((work == 1) & (deg == 1))))
    if len(eps) < 2:
        return work > 0

    tangents = {(int(y), int(x)): _endpoint_tangent(work, int(y), int(x)) for y, x in eps}
    # Diagonal G-pixel empty gap can span up to (G + 1) * sqrt(2) between pixel centers
    max_center_dist = float(max_gap_px + 1) * 1.45
    candidates: List[Tuple[float, Tuple[int, int], Tuple[int, int]]] = []

    n = len(eps)
    for i in range(n):
        y0, x0 = int(eps[i][0]), int(eps[i][1])
        v0 = tangents[(y0, x0)]
        for j in range(i + 1, n):
            y1, x1 = int(eps[j][0]), int(eps[j][1])
            dy, dx = float(y1 - y0), float(x1 - x0)
            dist = math.hypot(dy, dx)
            if dist < 1.2 or dist > max_center_dist:
                continue
            line_pts = rasterize_bresenham(x0, y0, x1, y1)
            empty_cells = sum(1 for bx, by in line_pts[1:-1] if work[by, bx] == 0)
            if empty_cells < 1 or empty_cells > max_gap_px:
                continue
            uy, ux = dy / dist, dx / dist
            v1 = tangents[(y1, x1)]
            # For tiny 1-px gap allow near-orthogonal corner meets; for larger gaps require facing tangents
            c0 = (v0[0] * uy + v0[1] * ux) if v0 != (0.0, 0.0) else 0.5
            c1 = (v1[0] * (-uy) + v1[1] * (-ux)) if v1 != (0.0, 0.0) else 0.5
            min_cos = 0.0 if empty_cells <= 1 else 0.25
            if c0 < min_cos or c1 < min_cos:
                continue
            score = (c0 + c1) - 0.15 * dist
            candidates.append((score, (y0, x0), (y1, x1)))

    candidates.sort(key=lambda item: -item[0])
    used = set()
    for _, p0, p1 in candidates:
        if p0 in used or p1 in used:
            continue
        for bx, by in rasterize_bresenham(p0[1], p0[0], p1[1], p1[0]):
            work[by, bx] = 1
        used.add(p0)
        used.add(p1)

    return work > 0


def separate_close_parallel_lines(mask: np.ndarray, min_spacing: int = 1) -> np.ndarray:
    """Nudge non-junction parallel lines by 1 px when they crowd within `min_spacing` empty pixels (R6)."""
    if min_spacing <= 0 or not np.any(mask):
        return mask > 0
    work = (mask > 0).astype(np.uint8)
    h, w = work.shape
    num_comp, comp_labels = cv2.connectedComponents(work, connectivity=8)
    if num_comp <= 2:
        # Only 1 component: nothing disconnected to separate
        return work > 0

    deg = _neighbor_degree(work)
    rad = min_spacing
    ys, xs = np.nonzero(work == 1)
    for y, x in zip(ys.tolist(), xs.tolist()):
        if deg[y, x] >= 3:
            continue
        c_id = comp_labels[y, x]
        y0, y1 = max(0, y - rad), min(h, y + rad + 1)
        x0, x1 = max(0, x - rad), min(w, x + rad + 1)
        sub_c = comp_labels[y0:y1, x0:x1]
        other = (sub_c > 0) & (sub_c != c_id)
        if not np.any(other):
            continue
        oys, oxs = np.nonzero(other)
        oy = y0 + int(oys[0])
        ox = x0 + int(oxs[0])
        # Try nudging (y, x) 1 px away from (oy, ox) if it keeps local connectivity
        ny = y + (1 if y > oy else (-1 if y < oy else 0))
        nx = x + (1 if x > ox else (-1 if x < ox else 0))
        if 0 <= ny < h and 0 <= nx < w and work[ny, nx] == 0:
            # Ensure destination stays clear of other component
            dy0, dy1 = max(0, ny - rad), min(h, ny + rad + 1)
            dx0, dx1 = max(0, nx - rad), min(w, nx + rad + 1)
            dest_other = (comp_labels[dy0:dy1, dx0:dx1] > 0) & (comp_labels[dy0:dy1, dx0:dx1] != c_id)
            if not np.any(dest_other):
                work[y, x] = 0
                work[ny, nx] = 1
                comp_labels[y, x] = 0
                comp_labels[ny, nx] = c_id
    return work > 0


def straighten_and_smooth_lines(mask: np.ndarray, sensitivity: float = 0.35) -> np.ndarray:
    """Straighten near-H/V/45° segments and regularize curve steps via Bresenham (R8)."""
    if sensitivity <= 0.02 or not np.any(mask):
        return mask > 0
    h, w = mask.shape
    chains = trace_binary_paths(mask, mode="centerline")
    out = np.zeros((h, w), dtype=bool)
    max_dev_tol = 0.45 + sensitivity * 0.95
    snap_angle_rad = math.radians(4.5 * sensitivity)

    for pts, closed in chains:
        if len(pts) < 2:
            if len(pts) == 1:
                px, py = int(round(pts[0][0])), int(round(pts[0][1]))
                if 0 <= py < h and 0 <= px < w:
                    out[py, px] = True
            continue

        if not closed and len(pts) >= 6:
            x0, y0 = pts[0]
            x1, y1 = pts[-1]
            dx, dy = x1 - x0, y1 - y0
            seg_len = math.hypot(dx, dy)
            if seg_len >= 6.0:
                dev = max(
                    abs(dy * px - dx * py + x1 * y0 - y1 * x0) / seg_len
                    for px, py in pts
                )
                if dev <= max_dev_tol:
                    ang = math.atan2(dy, dx)
                    nearest_45 = round(ang / (math.pi / 4.0)) * (math.pi / 4.0)
                    if abs(ang - nearest_45) <= snap_angle_rad:
                        x1 = x0 + math.cos(nearest_45) * seg_len
                        y1 = y0 + math.sin(nearest_45) * seg_len
                    for bx, by in rasterize_bresenham(int(round(x0)), int(round(y0)), int(round(x1)), int(round(y1))):
                        if 0 <= by < h and 0 <= bx < w:
                            out[by, bx] = True
                    continue

        # Smooth minor wobbles via mild Douglas-Peucker + Bresenham
        tol = 0.4 + sensitivity * 0.85
        simp = douglas_peucker(pts, tolerance=tol)
        if closed and len(simp) >= 3 and simp[0] != simp[-1]:
            simp.append(simp[0])
        for i in range(len(simp) - 1):
            for bx, by in rasterize_bresenham(
                int(round(simp[i][0])), int(round(simp[i][1])),
                int(round(simp[i + 1][0])), int(round(simp[i + 1][1])),
            ):
                if 0 <= by < h and 0 <= bx < w:
                    out[by, bx] = True

    return out


def post_clean_1px(
    mask: np.ndarray,
    cfg: PipelineConfig,
    seamless: bool = False,
) -> np.ndarray:
    """Apply full P4 cleanup enforcing R1, R3, R4, R5, R6, R8."""
    work = mask > 0
    if not np.any(work):
        return np.zeros_like(work, dtype=np.uint8)

    if seamless:
        h, w = work.shape
        pad = min(32, h, w)
        if pad >= 4:
            padded = np.pad(work, pad, mode="wrap")
            cleaned = post_clean_1px(padded, cfg, seamless=False)[pad : pad + h, pad : pad + w]
            cleaned = enforce_strict_1px(cleaned > 0, connectivity=cfg.connectivity)
            return np.where(cleaned, np.uint8(1), np.uint8(0))

    if cfg.enable_postclean:
        work = enforce_strict_1px(work, connectivity=8)
        if cfg.enable_spur_prune and cfg.max_spur_len > 0:
            work = prune_spurs(work, max_spur_len=cfg.max_spur_len)
        if cfg.min_fragment_len > 1:
            work = remove_orphan_fragments(work, min_len=cfg.min_fragment_len, connectivity=8)
        if cfg.enable_gap_bridge and cfg.gap_bridge_px > 0:
            work = bridge_endpoint_gaps(work, max_gap_px=cfg.gap_bridge_px, seamless=False)
            work = enforce_strict_1px(work, connectivity=8)
        if cfg.separate_touching_lines and cfg.min_spacing_px >= 1:
            work = separate_close_parallel_lines(work, min_spacing=cfg.min_spacing_px)
            work = enforce_strict_1px(work, connectivity=8)
        if cfg.enable_straighten and cfg.straighten_sensitivity > 0.02:
            work = straighten_and_smooth_lines(work, sensitivity=cfg.straighten_sensitivity)

    # Final connectivity & strict 1-px guarantee (R1 + R3)
    work = enforce_strict_1px(work, connectivity=cfg.connectivity)
    return np.where(work, np.uint8(1), np.uint8(0))


def _preprocess_gray(rgb: np.ndarray, cfg: PipelineConfig) -> np.ndarray:
    """Convert to grayscale and apply brightness, contrast, denoise, bg removal, invert (P2)."""
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY) if rgb.ndim == 3 else rgb.copy()
    if not cfg.enable_preprocess:
        return (255 - gray) if cfg.invert else gray

    # Contrast & brightness (skip float allocation on identity)
    if abs(cfg.contrast - 1.0) > 1e-3 or abs(cfg.brightness) > 1e-3:
        arr = gray.astype(np.float32) * cfg.contrast + cfg.brightness
        gray = np.clip(arr, 0, 255).astype(np.uint8)

    n_px = gray.shape[0] * gray.shape[1]
    if cfg.denoise_mode == "bilateral" and cfg.denoise_strength > 0.02:
        if n_px <= 2_500_000:
            sc = 12 + cfg.denoise_strength * 40
            gray = cv2.bilateralFilter(gray, d=5, sigmaColor=sc, sigmaSpace=4)
        else:
            # Fast smoothing on multi-megapixel grids so 4000x12000+ never stalls (Q1)
            gray = cv2.GaussianBlur(gray, (3, 3), 0.7)
    elif cfg.denoise_mode == "median" and cfg.denoise_strength > 0.02:
        k = 3 if (cfg.denoise_strength < 0.6 or n_px > 2_500_000) else 5
        gray = cv2.medianBlur(gray, k)

    if cfg.remove_background:
        k = max(15, (min(gray.shape[:2]) // 16) | 1)
        k = min(k, 65)
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
        bg = cv2.morphologyEx(gray, cv2.MORPH_CLOSE, kernel)
        gray = np.clip((gray.astype(np.float32) / np.maximum(bg.astype(np.float32), 18.0)) * 255.0, 0, 255).astype(np.uint8)

    if cfg.invert:
        gray = 255 - gray
    return gray


def _is_lighting_uneven(gray: np.ndarray) -> bool:
    """Detect uneven background illumination across tiles without triggering on solid motifs (F1.1)."""
    h, w = gray.shape[:2]
    small = cv2.resize(gray, (min(w, 256), min(h, 256)), interpolation=cv2.INTER_AREA) if max(h, w) > 256 else gray
    sh, sw = small.shape[:2]
    lo, hi = float(small.min()), float(small.max())
    if hi - lo < 32.0:
        return False
    # Floor above dark foreground ink/fills so tiles inside solid motifs are excluded
    bg_floor = lo + 0.35 * (hi - lo)
    tile_bgs: List[float] = []
    for r in range(4):
        y0, y1 = (r * sh) // 4, ((r + 1) * sh) // 4
        for c in range(4):
            x0, x1 = (c * sw) // 4, ((c + 1) * sw) // 4
            patch = small[y0:y1, x0:x1]
            if patch.size == 0:
                continue
            p90 = float(np.percentile(patch, 90))
            if p90 > bg_floor:
                vals = patch[patch > bg_floor]
                if vals.size > 0:
                    tile_bgs.append(float(np.percentile(vals, 85)))
    if len(tile_bgs) < 4:
        return False
    return (max(tile_bgs) - min(tile_bgs)) > 28.0


def _dark_ridge_map(norm_gray: np.ndarray, sigma: float = 1.2) -> np.ndarray:
    """Compute positive Hessian ridge response for thin dark strokes on lighter paper (L1)."""
    k = max(3, int(round(sigma * 6)) | 1)
    sm = cv2.GaussianBlur(norm_gray.astype(np.float32), (k, k), sigmaX=sigma, sigmaY=sigma)
    ixx = cv2.Sobel(sm, cv2.CV_32F, 2, 0, ksize=3) * (sigma * sigma)
    iyy = cv2.Sobel(sm, cv2.CV_32F, 0, 2, ksize=3) * (sigma * sigma)
    ixy = cv2.Sobel(sm, cv2.CV_32F, 1, 1, ksize=3) * (sigma * sigma)
    tr = ixx + iyy
    disc = np.sqrt(np.maximum(0.0, (ixx - iyy) ** 2 + 4.0 * ixy * ixy))
    # Dark trough has positive maximum second-derivative curvature lambda1
    l1 = 0.5 * (tr + disc)
    l2 = 0.5 * (tr - disc)
    # Tubular anisotropy suppresses isotropic noise blobs while enhancing filaments
    tubular = np.where(l1 > 0.0, l1 - 0.35 * np.abs(l2), 0.0)
    return np.maximum(0.0, tubular)


def _color_target_mask(rgb: Optional[np.ndarray], cfg: PipelineConfig) -> np.ndarray:
    """Extract colored strokes matching user-picked swatches within Lab tolerance (L2)."""
    if rgb is None or not cfg.color_extract_enabled or not cfg.extract_colors:
        return np.zeros((0, 0), dtype=bool)
    lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB).astype(np.float32)
    h, w = lab.shape[:2]
    hit = np.zeros((h, w), dtype=bool)
    tol = float(cfg.color_tolerance)
    for c in cfg.extract_colors:
        swatch = np.array([[[c[0], c[1], c[2]]]], dtype=np.uint8)
        target_lab = cv2.cvtColor(swatch, cv2.COLOR_RGB2LAB)[0, 0].astype(np.float32)
        d = np.linalg.norm(lab - target_lab[None, None, :], axis=2)
        hit |= d <= tol
    return hit


def _binarize(gray: np.ndarray, cfg: PipelineConfig, rgb: Optional[np.ndarray] = None) -> np.ndarray:
    """Extract binary foreground mask using uneven-bg normalization, Sauvola + hysteresis, ridge filter & colors."""
    h, w = gray.shape[:2]
    mode = cfg.threshold_mode
    uneven = _is_lighting_uneven(gray)
    if mode == "auto":
        mode = "adaptive" if uneven else "otsu"

    # Estimate local paper envelope cleanly (downsampled on large grids for 20x speedup)
    n_px = h * w
    if max(h, w) > 1024:
        ds_w, ds_h = min(w, 768), min(h, 768)
        small_g = cv2.resize(gray, (ds_w, ds_h), interpolation=cv2.INTER_AREA)
        bg_small = cv2.dilate(small_g, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7)))
        bg_small = cv2.GaussianBlur(bg_small.astype(np.float32), (21, 21), 7.0)
        bg_env = cv2.resize(np.clip(bg_small, 0, 255).astype(np.uint8), (w, h), interpolation=cv2.INTER_LINEAR).astype(np.float32)
    else:
        bg_dil = cv2.dilate(gray, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9)))
        k_env = max(15, min(61, (min(h, w) // 8) | 1))
        bg_env = cv2.GaussianBlur(bg_dil.astype(np.float32), (k_env, k_env), k_env * 0.35)

    # Fast paper noise MAD on bounded sample (takes <2ms even on 6000x20000)
    sy = max(1, h // 512)
    sx = max(1, w // 512)
    samp = gray[::sy, ::sx]
    med5_s = cv2.medianBlur(samp, 5)
    hf_s = np.abs(samp.astype(np.float32) - med5_s.astype(np.float32))
    p80 = np.percentile(hf_s, 80)
    noise_mad = float(np.median(hf_s[hf_s <= p80])) * 1.4826 if np.any(hf_s <= p80) else 0.0
    noise_floor = max(4.0, 3.4 * noise_mad + 3.5)

    use_norm_otsu = cfg.remove_uneven_bg and uneven
    if n_px > 2_500_000 and not use_norm_otsu and mode not in ("adaptive", "sauvola_hysteresis"):
        norm_gray = gray
    else:
        norm_gray = np.clip((gray.astype(np.float32) / np.maximum(bg_env, 24.0)) * 245.0, 0, 255).astype(np.uint8)
    norm_drop = np.clip(245.0 - norm_gray.astype(np.float32), 0.0, 255.0) if n_px <= 2_500_000 else np.maximum(0, np.int16(245) - norm_gray.astype(np.int16))

    # 1. Strong primary seed mask
    sep = 255.0
    if mode == "manual":
        strong = gray <= cfg.manual_threshold
    elif mode in ("adaptive", "sauvola_hysteresis"):
        src_for_thresh = norm_gray if (cfg.remove_uneven_bg or uneven) else gray
        block = max(11, min(61, (min(h, w) // 24) | 1))
        c_val = int(max(noise_floor, 10 - (cfg.simplicity_detail - 0.5) * 8))
        strong = cv2.adaptiveThreshold(
            src_for_thresh, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, block, max(3, c_val)
        ) > 0
    else:
        otsu_src = norm_gray if use_norm_otsu else gray
        otsu_t, _ = cv2.threshold(otsu_src, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
        base_t = float(otsu_t)
        above = otsu_src[otsu_src > otsu_t]
        below = otsu_src[otsu_src <= otsu_t]
        if above.size > 0 and below.size > 0 and float(below.std()) < 1.0:
            base_t = 0.5 * (float(below.max()) + float(above.min()))
        adj_t = base_t + (cfg.simplicity_detail - 0.5) * 28.0
        strong = otsu_src <= max(1.0, min(254.0, adj_t))
        if above.size > 0 and below.size > 0:
            sep = float(np.median(above)) - float(np.median(below))
            if sep < 48.0:
                strong &= norm_drop >= max(noise_floor + 4.0, 22.0 - 0.1 * float(cfg.light_line_sensitivity))

    color_hits = _color_target_mask(rgb, cfg)
    if color_hits.shape == strong.shape:
        strong |= color_hits

    # Reject isolated short speckles from acting as hysteresis seeds (T2)
    strong_u8 = strong.astype(np.uint8)
    n_s, s_lab, s_stats, _ = cv2.connectedComponentsWithStats(strong_u8, connectivity=8)
    if n_s > 1:
        min_seed = max(cfg.min_faint_len, 4) if noise_mad > 0.8 else (3 if cfg.morph_clean >= 1 else 1)
        keep_s = s_stats[:, cv2.CC_STAT_AREA] >= min_seed
        keep_s[0] = False
        strong = keep_s[s_lab]

    sens = float(cfg.light_line_sensitivity)
    skip_heavy_faint = (n_px > 2_500_000 and sep >= 90.0 and noise_mad < 0.8 and mode != "sauvola_hysteresis")
    if sens > 0.0 and mode != "manual" and not skip_heavy_faint:
        s_norm = sens / 100.0
        win = max(15, min(41, (min(h, w) // 16) | 1))
        nf = norm_gray.astype(np.float32)
        mean = cv2.boxFilter(nf, cv2.CV_32F, (win, win))
        sq_mean = cv2.boxFilter(nf * nf, cv2.CV_32F, (win, win))
        std = np.sqrt(np.maximum(0.0, sq_mean - mean * mean))
        sauvola_k = 0.22 - 0.17 * s_norm
        t_sauv = mean * (1.0 + sauvola_k * (std / 128.0 - 1.0))

        min_drop = max(noise_floor, 20.0 - s_norm * 14.0)
        sauvola_hit = (nf <= t_sauv) & (norm_drop >= min_drop)

        if cfg.enable_ridge_filter:
            r1 = _dark_ridge_map(norm_gray, sigma=1.0)
            r2 = _dark_ridge_map(norm_gray, sigma=1.8)
            ridge = np.maximum(r1, r2)
            ridge_thr = max(3.5 + noise_mad * 1.2, 13.5 - s_norm * 9.5)
            weak_faint = (sauvola_hit | (ridge >= ridge_thr)) & (norm_drop >= max(noise_floor * 0.8, min_drop * 0.65))
            # Continuous clean high-ridge faint strokes act as seeds when faint-line mode is active
            faint_core = (ridge >= max(ridge_thr * 1.25, 6.0 + noise_mad * 1.5)) & (norm_drop >= min_drop)
            n_fc, fc_lab, fc_stats, _ = cv2.connectedComponentsWithStats(faint_core.astype(np.uint8), connectivity=8)
            if n_fc > 1:
                keep_fc = fc_stats[:, cv2.CC_STAT_AREA] >= max(cfg.min_faint_len, 6)
                keep_fc[0] = False
                # Only treat as standalone seed on textured/continuous pencil work when keep_faint_connected_only is OFF OR global strong had sparse coverage
                if (not cfg.keep_faint_connected_only) or (int(np.count_nonzero(strong)) == 0):
                    strong |= keep_fc[fc_lab]
        else:
            weak_faint = sauvola_hit

        combined = strong | weak_faint
        n_c, c_lab, c_stats, _ = cv2.connectedComponentsWithStats(combined.astype(np.uint8), connectivity=8)
        if n_c > 1:
            seeded_labels = set(np.unique(c_lab[strong]).tolist())
            seeded_labels.discard(0)
            keep_c = np.zeros(n_c, dtype=bool)
            for lbl in range(1, n_c):
                if lbl in seeded_labels:
                    keep_c[lbl] = True
                elif not cfg.keep_faint_connected_only and int(c_stats[lbl, cv2.CC_STAT_AREA]) >= cfg.min_faint_len:
                    keep_c[lbl] = True
            fg = keep_c[c_lab].astype(np.uint8)
        else:
            fg = strong.astype(np.uint8)
    else:
        fg = strong.astype(np.uint8)

    if cfg.morph_clean > 0:
        num_l, labels, stats, _ = cv2.connectedComponentsWithStats(fg, connectivity=8)
        if num_l > 1:
            min_a = 2 if cfg.morph_clean == 1 else 3
            keep = stats[:, cv2.CC_STAT_AREA] >= min_a
            keep[0] = False
            fg = keep[labels].astype(np.uint8)
        if cfg.morph_clean >= 2:
            k = np.ones((2, 2), np.uint8)
            fg = cv2.morphologyEx(fg, cv2.MORPH_CLOSE, k, iterations=1)
    return fg > 0


def compute_missed_lines_mask(
    raw_bytes: bytes,
    grid: np.ndarray,
    calibration: OnePxCalibration,
    config: PipelineConfig,
    file_ext: str = ".png",
) -> np.ndarray:
    """Detect original strokes (dark or faint) with no output 1-px line within 2 px (L3 Blue highlight)."""
    h, w = grid.shape
    if file_ext.lower() == ".svg":
        return np.zeros((h, w), dtype=np.uint8)
    rgb, _, _ = decode_image_bytes(raw_bytes)
    scaled_rgb = prescale_image_for_loom(rgb, calibration, auto_fit_height=False)
    if scaled_rgb.shape[:2] != (h, w):
        scaled_rgb = cv2.resize(scaled_rgb, (w, h), interpolation=cv2.INTER_AREA)

    high_cfg = PipelineConfig.from_dict({
        **config.to_dict(),
        "light_line_sensitivity": max(88, config.light_line_sensitivity + 28),
        "keep_faint_connected_only": False,
        "min_faint_len": max(3, config.min_faint_len),
        "enable_ridge_filter": True,
        "use_detail_macro": False,
    })
    gray = _preprocess_gray(scaled_rgb, high_cfg)
    ref_fg = _binarize(gray, high_cfg, rgb=scaled_rgb)
    covered = cv2.dilate((grid > 0).astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    missed = ref_fg & (~covered)
    # Remove tiny 1-2 px noise from diagnostic overlay
    n_m, m_lab, m_stats, _ = cv2.connectedComponentsWithStats(missed.astype(np.uint8), connectivity=8)
    if n_m > 1:
        keep = m_stats[:, cv2.CC_STAT_AREA] >= 3
        keep[0] = False
        missed = keep[m_lab]
    return np.where(missed, np.uint8(1), np.uint8(0))


def recover_brush_region(
    raw_bytes: bytes,
    grid: np.ndarray,
    points: List[Tuple[int, int]],
    calibration: OnePxCalibration,
    config: PipelineConfig,
    brush_radius: int = 10,
    file_ext: str = ".png",
) -> np.ndarray:
    """Re-extract painted faint-line area from original art at boosted sensitivity and snap to 1-px lines (L4)."""
    if not points or file_ext.lower() == ".svg":
        return grid.copy()
    h, w = grid.shape
    rgb, _, _ = decode_image_bytes(raw_bytes)
    scaled_rgb = prescale_image_for_loom(rgb, calibration, auto_fit_height=False)
    if scaled_rgb.shape[:2] != (h, w):
        scaled_rgb = cv2.resize(scaled_rgb, (w, h), interpolation=cv2.INTER_AREA)

    xs = [int(p[0]) for p in points]
    ys = [int(p[1]) for p in points]
    pad = max(16, brush_radius + 12)
    x0, x1 = max(0, min(xs) - pad), min(w, max(xs) + pad + 1)
    y0, y1 = max(0, min(ys) - pad), min(h, max(ys) + pad + 1)

    brush_mask = np.zeros((y1 - y0, x1 - x0), dtype=np.uint8)
    for px, py in points:
        cv2.circle(brush_mask, (int(px) - x0, int(py) - y0), max(2, brush_radius), 1, thickness=-1)
    roi_mask = brush_mask > 0

    sub_rgb = scaled_rgb[y0:y1, x0:x1]
    boost_cfg = PipelineConfig.from_dict({
        **config.to_dict(),
        "light_line_sensitivity": min(100, max(82, config.light_line_sensitivity + 28)),
        "keep_faint_connected_only": False,
        "min_faint_len": max(2, min(4, config.min_faint_len)),
        "enable_ridge_filter": True,
        "morph_clean": 0,
        "use_detail_macro": False,
    })
    sub_gray = _preprocess_gray(sub_rgb, boost_cfg)
    sub_fg = _binarize(sub_gray, boost_cfg, rgb=sub_rgb)
    sub_skel = thin_mask_tiled(sub_fg, algorithm=boost_cfg.thin_algorithm)
    sub_skel = enforce_strict_1px(sub_skel, connectivity=boost_cfg.connectivity)

    out = np.where(grid > 0, np.uint8(1), np.uint8(0))
    patch_cur = out[y0:y1, x0:x1] > 0
    merged = patch_cur | (sub_skel & roi_mask)
    merged = bridge_endpoint_gaps(merged, max_gap_px=max(3, boost_cfg.gap_bridge_px + 1))
    merged = enforce_strict_1px(merged, connectivity=boost_cfg.connectivity)
    # Apply only inside dilated brush zone + bridge rim so untouched outside regions remain verbatim
    rim_mask = cv2.dilate(brush_mask, np.ones((5, 5), np.uint8)) > 0
    final_patch = np.where(rim_mask, merged, patch_cur)
    out[y0:y1, x0:x1] = np.where(final_patch, np.uint8(1), np.uint8(0))
    return out


def detect_art_line_mode(fg: np.ndarray) -> str:
    """Auto-choose 'centerline' (thin strokes/sketches) vs 'outline' (filled silhouettes/logos) (F1.3)."""
    if not np.any(fg):
        return "centerline"
    h, w = fg.shape
    sample = (
        cv2.resize(fg.astype(np.uint8), (min(w, 512), min(h, 512)), interpolation=cv2.INTER_NEAREST) > 0
        if max(h, w) > 512
        else (fg > 0)
    )
    fg_u8 = sample.astype(np.uint8)
    area = int(np.count_nonzero(fg_u8))
    if area < 16:
        return "centerline"
    eroded = cv2.erode(fg_u8, np.ones((3, 3), np.uint8), borderType=cv2.BORDER_CONSTANT, borderValue=0)
    solid_ratio = float(np.count_nonzero(eroded)) / float(area)
    dist = cv2.distanceTransform(fg_u8, cv2.DIST_L2, 3)
    med_r = float(np.median(dist[fg_u8 > 0]))
    if solid_ratio >= 0.52 and med_r >= 2.2:
        return "outline"
    return "centerline"


def thicken_consistent_2px(mask: np.ndarray) -> np.ndarray:
    """Thicken a 1-px line mask cleanly to uniform 2-px thickness along local tangent normals."""
    return thicken_symmetric_n(mask, line_width=2)


def thicken_symmetric_n(mask: np.ndarray, line_width: int = 1) -> np.ndarray:
    """Generate strict 1 px, uniform 2 px normal-offset, or symmetric 3 px CAD lines without blurring."""
    lw = max(1, min(3, int(line_width)))
    if lw <= 1:
        return mask > 0
    nat = native_symmetric_thick_n(mask, line_width=lw)
    if nat is not None:
        return nat

    fg = mask > 0
    out = fg.copy()
    h, w = fg.shape
    if lw == 2:
        if w > 1:
            out[:, 1:] |= fg[:, :-1]
        if h > 1:
            out[1:, :] |= fg[:-1, :]
        return out

    # Symmetric 3-px cross fallback
    if w > 1:
        out[:, 1:] |= fg[:, :-1]
        out[:, :-1] |= fg[:, 1:]
    if h > 1:
        out[1:, :] |= fg[:-1, :]
        out[:-1, :] |= fg[1:, :]
    return out


def _extract_outline_contours(fg: np.ndarray) -> np.ndarray:
    """Extract clean non-touching outer & inner 1-px contours of filled shapes (P3b / T4)."""
    fg_u8 = (fg > 0).astype(np.uint8)
    eroded = cv2.erode(fg_u8, np.ones((3, 3), np.uint8), borderType=cv2.BORDER_CONSTANT, borderValue=0)
    return (fg_u8 > 0) & (eroded == 0)


def run_onepx_pipeline(
    raw_bytes: Optional[bytes],
    calibration: OnePxCalibration,
    config: PipelineConfig,
    file_ext: str = ".png",
    auto_fit_height: bool = False,
    preview_max_dim: Optional[int] = None,
    progress_cb: ProgressCb = None,
) -> Dict[str, Any]:
    """Run the full deterministic P1-P5 pipeline on raster or SVG input."""
    cfg = config.resolved()
    cal = calibration

    # Optional reduced-resolution live preview for interactive slider moves (Q2)
    work_cal = OnePxCalibration.from_dict(cal.to_dict())
    scale_factor = 1.0
    if preview_max_dim and max(cal.target_ends, cal.target_picks) > preview_max_dim:
        scale_factor = preview_max_dim / max(cal.target_ends, cal.target_picks)
        work_cal.target_ends = max(16, int(round(cal.target_ends * scale_factor)))
        work_cal.target_picks = max(16, int(round(cal.target_picks * scale_factor)))

    if progress_cb:
        progress_cb(5, "Decoding & calibrating to loom grid…")

    vector_paths: List[List[Tuple[float, float]]] = []

    if raw_bytes is None:
        ends, picks = work_cal.target_ends, work_cal.target_picks
        return {
            "grid": np.zeros((picks, ends), dtype=np.uint8),
            "vector_paths": [],
            "ends": ends,
            "picks": picks,
            "scale_factor": scale_factor,
        }

    ext = file_ext.lower()
    detected_mode = cfg.line_mode
    if ext == ".svg":
        # Direct vector rasterization onto exact calibrated ends x picks (P1, P3d, L2, L3)
        ends, picks = compute_calibrated_grid_size(100, 100, work_cal, auto_fit_height=False)
        raw_grid, vector_paths = rasterize_svg_to_grid(
            raw_bytes,
            ends=ends,
            picks=picks,
            aspect_correction=work_cal.aspect_correction,
            epi=work_cal.epi,
            ppi=work_cal.ppi,
        )
        raw_mask = raw_grid > 0
        if cfg.line_mode == "vector" and vector_paths:
            _, vector_paths = vectorize_and_rasterize(
                raw_mask,
                tolerance=cfg.vector_tolerance * 0.4,
                smooth_strength=cfg.vector_smooth,
                trace_mode="centerline",
            )
    else:
        rgb, indexed_grid, _ = decode_image_bytes(raw_bytes)
        # Keep exact WxH unless unlocked/explicit resize requested (S1, S3)
        scaled_rgb = prescale_image_for_loom(rgb, work_cal, auto_fit_height=auto_fit_height)
        picks, ends = scaled_rgb.shape[:2]

        if progress_cb:
            progress_cb(15, "Pre-processing image…")
        gray = _preprocess_gray(scaled_rgb, cfg)

        if cfg.line_mode == "edge":
            if progress_cb:
                progress_cb(25, "Running edge detection & thinning…")
            edges = cv2.Canny(gray, cfg.canny_low, cfg.canny_high) > 0
            raw_mask = thin_mask_tiled(edges, algorithm=cfg.thin_algorithm, seamless=work_cal.seamless_repeat, progress_cb=progress_cb)
        elif cfg.line_mode == "vector":
            if progress_cb:
                progress_cb(25, "Tracing vector contours & rasterizing without AA…")
            fg = _binarize(gray, cfg, rgb=scaled_rgb)
            skel = thin_mask_tiled(fg, algorithm=cfg.thin_algorithm, seamless=work_cal.seamless_repeat, progress_cb=progress_cb)
            vec_grid, vector_paths = vectorize_and_rasterize(
                skel,
                tolerance=cfg.vector_tolerance,
                smooth_strength=cfg.vector_smooth,
                trace_mode="centerline",
            )
            raw_mask = vec_grid > 0
        else:
            fg = _binarize(gray, cfg, rgb=scaled_rgb)
            if cfg.auto_line_mode:
                detected_mode = detect_art_line_mode(fg)
                cfg = PipelineConfig.from_dict({**cfg.to_dict(), "line_mode": detected_mode})
            else:
                detected_mode = cfg.line_mode

            if detected_mode == "outline":
                if progress_cb:
                    progress_cb(25, "Extracting 1-px shape outlines…")
                raw_mask = _extract_outline_contours(fg)
            else:
                if progress_cb:
                    progress_cb(25, "Binarizing & thinning to 1-px centreline…")
                # Thick strokes retract slightly at free ends during thinning; compensate gap bridge cleanly
                if cfg.enable_gap_bridge and cfg.gap_bridge_px > 0 and np.any(fg):
                    ys_nz, xs_nz = np.nonzero(fg)
                    cy, cx = int(ys_nz[0]), int(xs_nz[0])
                    sub_fg = fg[max(0, cy - 256) : min(fg.shape[0], cy + 256), max(0, cx - 256) : min(fg.shape[1], cx + 256)]
                    has_thick = sub_fg.shape[0] >= 2 and sub_fg.shape[1] >= 2 and bool(
                        np.any(sub_fg[:-1, :-1] & sub_fg[:-1, 1:] & sub_fg[1:, :-1] & sub_fg[1:, 1:])
                    )
                    if has_thick:
                        dist = cv2.distanceTransform(sub_fg.astype(np.uint8), cv2.DIST_L2, 3)
                        med_r = float(np.median(dist[sub_fg])) if np.any(sub_fg) else 1.0
                        retract_comp = min(4, max(2, int(round(2.0 * med_r))))
                        cfg = PipelineConfig.from_dict(cfg.to_dict())
                        cfg.gap_bridge_px = min(20, cfg.gap_bridge_px + retract_comp)
                raw_mask = thin_mask_tiled(fg, algorithm=cfg.thin_algorithm, seamless=work_cal.seamless_repeat, progress_cb=progress_cb)

    if progress_cb:
        progress_cb(82, "Enforcing strict 1-px rules & cleanup…")

    final_grid = post_clean_1px(raw_mask, cfg, seamless=work_cal.seamless_repeat)

    if work_cal.mirror_mode != "none":
        final_grid = apply_mirror_symmetry(final_grid, mirror_mode=work_cal.mirror_mode)
        final_grid = np.where(enforce_strict_1px(final_grid > 0, connectivity=cfg.connectivity), np.uint8(1), np.uint8(0))

    if cfg.line_width in (2, 3):
        final_grid = np.where(thicken_symmetric_n(final_grid > 0, line_width=cfg.line_width), np.uint8(1), np.uint8(0))

    if not vector_paths:
        # Populate vector paths lazily or cleanly from final skeleton for optional SVG export
        vector_paths = [pts for pts, _ in trace_binary_paths(final_grid > 0, mode="centerline")]

    if progress_cb:
        progress_cb(100, "Complete")

    return {
        "grid": final_grid,
        "vector_paths": vector_paths,
        "ends": int(final_grid.shape[1]),
        "picks": int(final_grid.shape[0]),
        "scale_factor": scale_factor,
        "auto_detected_mode": detected_mode,
    }
