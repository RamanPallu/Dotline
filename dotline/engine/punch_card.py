"""Single-Line CAD Punch Card Converter.

Dedicated engine for converting dense saree sketches, paper drawings, and
scanned motifs into crisp 1-cell continuous or dotted single-line Jacquard
punch card grids fitted to exact Hook × Pick loom dimensions.
"""

from __future__ import annotations

from collections import deque
from typing import Dict, Any, Tuple

import cv2
import numpy as np

from dotline.ai.shape_fitter import ShapeFitConfig, SmartCurveShapeFitter
from dotline.core.loom import LoomSpec
from dotline.core.project import DotlineProject
from dotline.engine.line_cleaner import _neighbor_degree, thin_binary_mask

_DEFAULT_SHAPE_FITTER = SmartCurveShapeFitter()


def _normalize_paper_lighting(gray: np.ndarray, radius_px: int) -> np.ndarray:
    """Remove uneven paper shadows & scan shading while keeping ink strokes sharp."""
    k = max(15, (radius_px * 2) | 1)
    # Morphological closing estimates paper background without eroding into wide motifs
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
    bg_est = cv2.morphologyEx(gray, cv2.MORPH_CLOSE, kernel)
    bg_smooth = cv2.GaussianBlur(bg_est.astype(np.float32), (k, k), radius_px * 0.6)
    # Paper-normalized contrast: 255 = pure white paper, 0 = darkest ink
    norm = np.clip((gray.astype(np.float32) / np.maximum(bg_smooth, 18.0)) * 255.0, 0, 255).astype(np.uint8)
    return norm


def _trace_and_dot_skeleton(skel: np.ndarray, stride: int = 2) -> np.ndarray:
    """Convert a 1-px skeleton into an evenly spaced dotted single-line mask.

    Walks connected curve paths in topological order so horizontal, vertical,
    45-degree diagonal, and curved floral outlines all receive uniform dot
    spacing (unlike checkerboard parity masks which erase or solidify diagonals).
    """
    if stride <= 1:
        return skel.copy()

    h, w = skel.shape
    work = (skel > 0).astype(np.uint8)
    out = np.zeros((h, w), dtype=bool)
    visited = np.zeros((h, w), dtype=bool)

    deg = _neighbor_degree(work)
    num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(work, connectivity=8)

    # Preserve tiny isolated dots/pearls (<= 5 pixels) as single centered punch dots
    for lbl in range(1, num_labels):
        if stats[lbl, cv2.CC_STAT_AREA] <= 5:
            ys, xs = np.nonzero(labels == lbl)
            cy = int(round(float(ys.mean())))
            cx = int(round(float(xs.mean())))
            out[cy, cx] = True
            visited[labels == lbl] = True

    # Order starting seeds: endpoints (deg == 1) first, then any remaining curve pixels
    ep_ys, ep_xs = np.nonzero((work == 1) & (deg == 1) & (~visited))
    rem_ys, rem_xs = np.nonzero((work == 1) & (~visited))
    seeds = list(zip(ep_ys.tolist(), ep_xs.tolist())) + list(zip(rem_ys.tolist(), rem_xs.tolist()))

    # 8-connected neighbor offsets (cardinal first for clean traversal)
    neighbors = [(-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (-1, 1), (1, -1), (1, 1)]

    for sy, sx in seeds:
        if visited[sy, sx]:
            continue
        # DFS curve trace keeps step distance coherent along each branch
        stack: list[tuple[int, int, int]] = [(sy, sx, 0)]
        while stack:
            y, x, dist = stack.pop()
            if visited[y, x]:
                continue
            visited[y, x] = True
            if dist % stride == 0:
                out[y, x] = True

            # Push unvisited 8-neighbors
            next_dist = dist + 1
            for dy, dx in neighbors:
                ny, nx = y + dy, x + dx
                if 0 <= ny < h and 0 <= nx < w and work[ny, nx] == 1 and not visited[ny, nx]:
                    stack.append((ny, nx, next_dist))

    return out


def enforce_mirror_symmetry(mask: np.ndarray, axis: str = "h") -> np.ndarray:
    """Symmetrize a binary sketch along center vertical (`h`), horizontal (`v`), or 4-way (`quad`) axis."""
    if axis not in ("h", "v", "quad"):
        return mask > 0
    work = np.asarray(mask) > 0
    if axis in ("h", "quad"):
        work = work | np.fliplr(work)
    if axis in ("v", "quad"):
        work = work | np.flipud(work)
    return thin_binary_mask(work, heal_gaps=False, prune_spurs=1, min_component_size=2)


def convert_outline_to_silhouette_cuts(
    outline_mask: np.ndarray,
    fill_val: int = 1,
    cut_width: int = 1,
) -> np.ndarray:
    """Fill all enclosed motif regions inside a closed 1-px outline while keeping 1-px Ground (0) separation cuts.

    Mirrors the reference workflow (00:19–00:25): closed petals become solid fillable regions
    separated by crisp non-bleeding 1-px Ground channels ready for multi-color or weave filling.
    """
    fg = np.asarray(outline_mask) > 0
    h, w = fg.shape
    if h == 0 or w == 0 or not np.any(fg):
        return np.where(fg, np.uint8(fill_val), np.uint8(0))

    # 4-connected background test guarantees 8-connected outlines seal enclosed petals cleanly
    n_reg, labels = cv2.connectedComponents((~fg).astype(np.uint8), connectivity=4)
    if n_reg <= 2:
        # No enclosed interior found — keep original outline
        return np.where(fg, np.uint8(fill_val), np.uint8(0))

    border_labels = set()
    border_labels.update(np.unique(labels[0, :]).tolist())
    border_labels.update(np.unique(labels[-1, :]).tolist())
    border_labels.update(np.unique(labels[:, 0]).tolist())
    border_labels.update(np.unique(labels[:, -1]).tolist())
    border_labels.discard(0)

    interior = (labels > 0) & (~np.isin(labels, list(border_labels)))
    if not np.any(interior):
        return np.where(fg, np.uint8(fill_val), np.uint8(0))

    cuts = fg
    if int(cut_width) > 1:
        k = np.ones((int(cut_width), int(cut_width)), np.uint8)
        cuts = cv2.dilate(fg.astype(np.uint8), k) > 0

    out = np.zeros((h, w), dtype=np.uint8)
    out[interior & (~cuts)] = np.uint8(fill_val)
    return out


def extract_single_line_punch_card(
    image_rgb: np.ndarray,
    target_width: int,
    target_height: int,
    dot_mode: str = "dotted_2",        # "continuous" | "dotted_2" | "dotted_3" | "silhouette_cuts"
    clarity: float = 0.62,             # 0.0..1.0 line sensitivity
    cleanliness: float = 0.55,         # 0.0..1.0 paper grain & dust removal
    reduce_hatching: bool = False,     # suppress lighter secondary shading/hatching
    invert: bool = False,
    auto_shape_fit: bool = True,       # AI/ML gap-healing & geometric shape fitting
    max_gap_px: int = 8,               # max gap distance bridged along curve tangents
    shape_fit_strength: float = 0.65,  # 0.0..1.0 smooth curve & circle/line fitting
    mirror_axis: str = "none",         # "none" | "h" | "v" | "quad"
    fill_closed_motifs: bool = False,  # convert enclosed 1-px outline regions to solid fills + 1-px cuts
    polish_dotted: bool = False,       # reconstruct 1-on/1-off or micro-dotted input into smooth 1-px line
    dot_smooth_strength: float = 0.45, # 0.0..1.0 Laplacian curve relaxation strength
    strip_l_corners: bool = True,      # remove redundant 90-deg L-corners & 2x2 clumps
    dot_connectivity: int = 8,         # 8 (thinnest) | 4 (CAD flood-seal)
) -> Tuple[np.ndarray, Dict[str, Any]]:
    """Convert a drawing/photo into a binary 1-cell single-line Jacquard punch card grid.

    Returns ``(grid_uint8, diagnostics)`` of exact shape ``(target_height, target_width)``
    where ``1`` = punched hole / needle lift and ``0`` = unpunched ground.
    """
    rgb = np.asarray(image_rgb, dtype=np.uint8)
    if rgb.ndim == 2:
        gray = rgb
    elif rgb.shape[2] == 4:
        gray = cv2.cvtColor(rgb[:, :, :3], cv2.COLOR_RGB2GRAY)
    else:
        gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)

    if invert:
        gray = 255 - gray

    tw = max(16, int(target_width))
    th = max(16, int(target_height))
    src_h, src_w = gray.shape

    clarity_c = float(np.clip(clarity, 0.0, 1.0))
    clean_c = float(np.clip(cleanliness, 0.0, 1.0))

    gaps_bridged = 0
    shapes_refined = 0
    shape_model_id = "none"
    polish_report: Dict[str, Any] | None = None
    polish_warning: str | None = None
    used_polish = False

    if polish_dotted:
        from dotline.onepx.dot2line import polish_dotted_to_smooth_1px

        p_res = polish_dotted_to_smooth_1px(
            gray,
            target_width=tw,
            target_height=th,
            smooth_strength=float(np.clip(dot_smooth_strength, 0.0, 1.0)),
            strip_l_corners=bool(strip_l_corners),
            connectivity=4 if int(dot_connectivity) == 4 else 8,
        )
        if p_res.get("ok"):
            skel = p_res["grid"] > 0
            polish_report = p_res["report"]
            shape_model_id = "dot2line_polish_1px"
            used_polish = True
        else:
            polish_warning = str(p_res.get("warning") or "Not a dotted line input.")

    if not used_polish:
        # Work at super-sampled resolution (>= target and >= 2x small inputs) so narrow gaps stay open
        work_w = max(tw, min(1800, src_w * 2))
        work_h = max(th, int(round(work_w * (th / tw))))
        if work_w != src_w or work_h != src_h:
            interp = cv2.INTER_LANCZOS4 if work_w >= src_w else cv2.INTER_AREA
            work_gray = cv2.resize(gray, (work_w, work_h), interpolation=interp)
        else:
            work_gray = gray.copy()

        # 1. Gentle edge-preserving denoising to calm paper fiber grain without blurring lines
        sigma_c = 14 + clean_c * 22
        smooth = cv2.bilateralFilter(work_gray, d=5, sigmaColor=sigma_c, sigmaSpace=4)

        # 2. Normalize uneven paper illumination
        bg_radius = max(9, min(work_w, work_h) // 18)
        norm_paper = _normalize_paper_lighting(smooth, radius_px=bg_radius)

        # 3. Extract dark ink strokes cleanly using local ridge contrast + adaptive threshold
        local_k = max(9, (min(work_w, work_h) // 32) | 1)
        local_bg = cv2.GaussianBlur(norm_paper.astype(np.float32), (local_k, local_k), local_k * 0.4)
        ink_depth = np.clip(local_bg - norm_paper.astype(np.float32), 0, 255)

        c_val = int(16 - clarity_c * 11) if not reduce_hatching else int(24 - clarity_c * 10)
        adapt = cv2.adaptiveThreshold(
            norm_paper,
            255,
            cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
            cv2.THRESH_BINARY_INV,
            blockSize=local_k,
            C=max(3, c_val),
        )

        depth_cutoff = (34.0 - clarity_c * 20.0) if not reduce_hatching else (52.0 - clarity_c * 18.0)
        dark_global = (norm_paper < (208 if not reduce_hatching else 172)).astype(np.uint8) * 255
        strong_ink = ((ink_depth >= depth_cutoff) & (norm_paper < 228)).astype(np.uint8) * 255

        raw_ink = cv2.bitwise_and(adapt, dark_global)
        raw_ink = cv2.bitwise_or(raw_ink, strong_ink)

        # 4. Suppress tiny paper speckles at working resolution
        min_work_area = max(3, int(3 + clean_c * (max(work_w, work_h) * 0.018)))
        num_l, labels, stats, _ = cv2.connectedComponentsWithStats((raw_ink > 0).astype(np.uint8), connectivity=8)
        if num_l > 1:
            keep = stats[:, cv2.CC_STAT_AREA] >= min_work_area
            keep[0] = False
            raw_ink = np.where(keep[labels], np.uint8(255), np.uint8(0))

        # 5. Thin to 1-px skeleton at working resolution OR project cleanly to target card size
        if work_w == tw and work_h == th:
            skel = thin_binary_mask(raw_ink > 0, heal_gaps=False, prune_spurs=1, min_component_size=2)
            target_norm_paper = norm_paper
        else:
            work_skel = thin_binary_mask(raw_ink > 0, heal_gaps=False, prune_spurs=1, min_component_size=2)
            ys, xs = np.nonzero(work_skel)
            if ys.size == 0:
                skel = np.zeros((th, tw), dtype=bool)
            else:
                ty = np.clip(np.round(ys * (th - 1) / max(1, work_h - 1)).astype(np.int32), 0, th - 1)
                tx = np.clip(np.round(xs * (tw - 1) / max(1, work_w - 1)).astype(np.int32), 0, tw - 1)
                proj = np.zeros((th, tw), dtype=bool)
                proj[ty, tx] = True
                skel = thin_binary_mask(proj, heal_gaps=False, prune_spurs=1, min_component_size=1)
            target_norm_paper = cv2.resize(norm_paper, (tw, th), interpolation=cv2.INTER_AREA)

        # 6. AI/ML Gap-Healing & Geometric Shape Fitting (Single-Line Punch Card specific)
        if auto_shape_fit and np.any(skel):
            fit_cfg = ShapeFitConfig(
                enabled=True,
                max_gap_px=max(2, int(max_gap_px)),
                fit_strength=float(np.clip(shape_fit_strength, 0.0, 1.0)),
                snap_circles=True,
                snap_lines=True,
            )
            fit_res = _DEFAULT_SHAPE_FITTER.fit(skel, norm_paper=target_norm_paper, config=fit_cfg)
            skel = fit_res.skeleton
            gaps_bridged = fit_res.gaps_bridged
            shapes_refined = fit_res.shapes_refined
            shape_model_id = fit_res.model_id

    if mirror_axis in ("h", "v", "quad") and np.any(skel):
        skel = enforce_mirror_symmetry(skel, axis=mirror_axis)

    continuous_count = int(np.count_nonzero(skel))

    # 7. Apply Silhouette Cuts or Dotted Single-Line perforation mode
    if dot_mode == "silhouette_cuts" or fill_closed_motifs:
        grid = convert_outline_to_silhouette_cuts(skel, fill_val=1, cut_width=1)
        final_mask = grid > 0
    elif dot_mode == "dotted_2":
        final_mask = _trace_and_dot_skeleton(skel, stride=2)
        grid = np.where(final_mask, np.uint8(1), np.uint8(0))
    elif dot_mode == "dotted_3":
        final_mask = _trace_and_dot_skeleton(skel, stride=3)
        grid = np.where(final_mask, np.uint8(1), np.uint8(0))
    else:
        final_mask = skel
        grid = np.where(final_mask, np.uint8(1), np.uint8(0))

    punched_count = int(np.count_nonzero(grid))

    return grid, {
        "target_width": tw,
        "target_height": th,
        "dot_mode": dot_mode,
        "continuous_line_cells": continuous_count,
        "punched_dots": punched_count,
        "punch_density_pct": round((punched_count / max(1, tw * th)) * 100.0, 2),
        "gaps_bridged": gaps_bridged,
        "shapes_refined": shapes_refined,
        "shape_model_id": shape_model_id,
        "mirror_axis": mirror_axis,
        "fill_closed_motifs": bool(fill_closed_motifs or dot_mode == "silhouette_cuts"),
        "polish_dotted": used_polish,
        "polish_report": polish_report,
        "polish_warning": polish_warning,
    }


def build_punch_card_project(
    image_rgb: np.ndarray,
    name: str,
    loom: LoomSpec,
    target_width: int,
    target_height: int,
    dot_mode: str = "dotted_2",
    clarity: float = 0.62,
    cleanliness: float = 0.55,
    reduce_hatching: bool = False,
    invert: bool = False,
    ink_color: str = "#111315",
    auto_shape_fit: bool = True,
    max_gap_px: int = 8,
    shape_fit_strength: float = 0.65,
    mirror_axis: str = "none",
    fill_closed_motifs: bool = False,
    polish_dotted: bool = False,
    dot_smooth_strength: float = 0.45,
    strip_l_corners: bool = True,
    dot_connectivity: int = 8,
) -> Tuple[DotlineProject, Dict[str, Any]]:
    """Build a binary Single-Line CAD Punch Card DotlineProject."""
    grid, diag = extract_single_line_punch_card(
        image_rgb=image_rgb,
        target_width=target_width,
        target_height=target_height,
        dot_mode=dot_mode,
        clarity=clarity,
        cleanliness=cleanliness,
        reduce_hatching=reduce_hatching,
        invert=invert,
        auto_shape_fit=auto_shape_fit,
        max_gap_px=max_gap_px,
        shape_fit_strength=shape_fit_strength,
        mirror_axis=mirror_axis,
        fill_closed_motifs=fill_closed_motifs,
        polish_dotted=polish_dotted,
        dot_smooth_strength=dot_smooth_strength,
        strip_l_corners=strip_l_corners,
        dot_connectivity=dot_connectivity,
    )
    palette = ["#FFFFFF", ink_color]
    updated_loom = LoomSpec(
        epi=loom.epi,
        ppi=loom.ppi,
        cloth_width_in=round(target_width / loom.epi, 3),
        preset_id=loom.preset_id,
        hooks=max(loom.hooks, target_width),
    )
    project = DotlineProject(
        name=name,
        grid=grid,
        palette=palette,
        loom=updated_loom,
        source_kind="punch_card",
        notes=f"Single-Line Punch Card ({dot_mode})",
    )
    return project, diag
