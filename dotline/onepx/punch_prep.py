"""Silk Saree Handloom Graph Printing & Jacquard Punch-Card Auto-Preparation Engine.

Informed by Indian Silk Saree CAD/CAM punched-card research (Banarasi, Kanjivaram,
DigiBunai / WSC workflows):
- Auto-improves 1-px CAD patterns for clean graph printing & trouble-free card punching
  (speck/spur pruning, <=2px motif closure, monotonic step regularization, float integrity).
- Infers standard Indian Jacquard card layouts (120/200/240/400/600/800/1344 hooks with
  8, 12, or 16 rows per card, Peg holes, and Lacer stitching holes).
- Renders Weaver Block Graph Sheets (B1, B2.. hook blocks + Card #) and physical
  Punched Card Plate sheets (PDF/SVG) plus Piano Card-Cutter Key Sequences (CSV).
"""

from __future__ import annotations

import csv
import io
import math
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np
from PIL import Image, ImageDraw

from dotline.engine.float_guard import analyze_floats, bind_long_floats
from dotline.onepx.hooks import analyze_hook_optimization
from dotline.onepx.models import OnePxCalibration, PipelineConfig
from dotline.onepx.pipeline import (
    bridge_endpoint_gaps,
    enforce_strict_1px,
    prune_spurs,
    remove_orphan_fragments,
)
from dotline.onepx.validator import validate_onepx_grid

# Standard figured saree & damask weave structures (inspired by ResearchGate 287534005 & CAFGD)
WEAVE_PRESETS: Dict[str, Dict[str, Any]] = {
    "outline_1px": {
        "name": "Direct 1-Px Outline Punch",
        "figure": "solid",
        "ground": "blank",
        "keep_outline_solid": True,
        "description": "Punches exact 1-px CAD line pixels directly without ground filling.",
    },
    "damask_twill_3_1": {
        "name": "Damask 3/1 Twill vs 1/3 Ground (SSS Fig. 3)",
        "figure": "twill_3_1",
        "ground": "twill_1_3",
        "keep_outline_solid": False,
        "description": "Warp-faced 3/1 twill figure on weft-faced 1/3 twill ground with sharp boundary cut.",
    },
    "saree_brocade_5": {
        "name": "1-Px Outline + 5-End Satin on 1/1 Plain",
        "figure": "satin_5",
        "ground": "plain_1_1",
        "keep_outline_solid": True,
        "description": "Keeps 1-px border solid, fills closed motif interiors with 5-end satin & plain ground.",
    },
    "kanjivaram_satin_8": {
        "name": "1-Px Outline + 8-End Silk Satin on 1/1 Plain",
        "figure": "satin_8",
        "ground": "plain_1_1",
        "keep_outline_solid": True,
        "description": "Kanjivaram 8-end silk satin motifs enclosed by 1-px contour on crisp 1/1 plain ground.",
    },
    "twill_2x2_plain": {
        "name": "2/2 Balanced Twill Figure on 1/1 Plain",
        "figure": "twill_2_2",
        "ground": "plain_1_1",
        "keep_outline_solid": True,
        "description": "Balanced 2/2 twill motifs with bounded floats and continuous 1-px motif border.",
    },
}


def _weave_pattern_mask(h: int, w: int, weave_kind: str) -> np.ndarray:
    """Return boolean lift matrix (`True` = warp over weft / punch hole) for a weave structure."""
    if weave_kind == "solid":
        return np.ones((h, w), dtype=bool)
    if weave_kind == "blank":
        return np.zeros((h, w), dtype=bool)
    ys = np.arange(h, dtype=np.int32)[:, None]
    xs = np.arange(w, dtype=np.int32)[None, :]
    if weave_kind == "plain_1_1":
        return ((ys + xs) % 2) == 0
    if weave_kind == "twill_3_1":
        return ((ys - xs) % 4) != 0
    if weave_kind == "twill_1_3":
        return ((ys - xs) % 4) == 0
    if weave_kind == "twill_2_2":
        return ((ys - xs) % 4) < 2
    if weave_kind == "satin_5":
        return ((ys * 2 + xs) % 5) != 0
    if weave_kind == "satin_8":
        return ((ys * 3 + xs) % 8) != 0
    return ((ys + xs) % 2) == 0


def extract_guide_masks(grid: np.ndarray, cad_fill_mode: str = "4-way") -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Decompose a Guide Graph into `(outline_mask, closed_interior_mask, figure_mask)`."""
    outline = np.asarray(grid) > 0
    h, w = outline.shape
    if h == 0 or w == 0:
        empty = np.zeros((h, w), dtype=bool)
        return outline, empty, outline

    fill_conn = 8 if cad_fill_mode == "8-way" else 4
    n_reg, labels = cv2.connectedComponents((~outline).astype(np.uint8), connectivity=fill_conn)
    if n_reg <= 2:
        empty = np.zeros((h, w), dtype=bool)
        return outline, empty, outline

    border_labels = set()
    border_labels.update(np.unique(labels[0, :]).tolist())
    border_labels.update(np.unique(labels[-1, :]).tolist())
    border_labels.update(np.unique(labels[:, 0]).tolist())
    border_labels.update(np.unique(labels[:, -1]).tolist())
    border_labels.discard(0)

    is_interior = (labels > 0) & (~np.isin(labels, list(border_labels)))
    figure = outline | is_interior
    return outline, is_interior, figure


def guide_to_punching_graph(
    guide_grid: np.ndarray,
    weave_id: str = "damask_twill_3_1",
    scale_ends: int = 1,
    scale_picks: int = 1,
    cad_fill_mode: str = "4-way",
) -> Tuple[np.ndarray, Dict[str, Any]]:
    """Convert `(a) Guide Graph` -> `(b) Punching Graph` using weave mapping + optional SSS harness scaling."""
    spec = WEAVE_PRESETS.get(weave_id, WEAVE_PRESETS["outline_1px"])
    actual_id = weave_id if weave_id in WEAVE_PRESETS else "outline_1px"
    se = max(1, min(8, int(scale_ends or 1)))
    sp = max(1, min(8, int(scale_picks or 1)))

    outline_m, interior_m, figure_m = extract_guide_masks(guide_grid, cad_fill_mode=cad_fill_mode)
    gh, gw = outline_m.shape

    outline_s = np.repeat(np.repeat(outline_m, sp, axis=0), se, axis=1)
    figure_s = np.repeat(np.repeat(figure_m, sp, axis=0), se, axis=1)
    ph, pw = figure_s.shape

    if actual_id == "outline_1px":
        punch = outline_s.astype(np.uint8)
        cuts_fixed = 0
    else:
        fig_pat = _weave_pattern_mask(ph, pw, spec["figure"])
        gnd_pat = _weave_pattern_mask(ph, pw, spec["ground"])
        punch_bool = np.where(figure_s, fig_pat, gnd_pat)
        if spec.get("keep_outline_solid", False):
            punch_bool[outline_s] = True
            cuts_fixed = 0
        else:
            # Antagonistic clean-cut check at figure/ground boundary to eliminate >4-thread boundary floats
            cuts_fixed = 0
            padded_fig = np.pad(figure_s, 1, mode="edge")
            bnd = (
                (figure_s != padded_fig[0:ph, 1 : pw + 1])
                | (figure_s != padded_fig[2 : ph + 2, 1 : pw + 1])
                | (figure_s != padded_fig[1 : ph + 1, 0:pw])
                | (figure_s != padded_fig[1 : ph + 1, 2 : pw + 2])
            )
            by, bx = np.nonzero(bnd & figure_s)
            for y, x in zip(by.tolist(), bx.tolist()):
                row_run = 1
                lx = x - 1
                while lx >= 0 and punch_bool[y, lx] == punch_bool[y, x] and row_run < 6:
                    row_run += 1
                    lx -= 1
                rx = x + 1
                while rx < pw and punch_bool[y, rx] == punch_bool[y, x] and row_run < 6:
                    row_run += 1
                    rx += 1
                if row_run > 4:
                    punch_bool[y, x] = not punch_bool[y, x]
                    cuts_fixed += 1
        punch = np.where(punch_bool, np.uint8(1), np.uint8(0))

    fl = analyze_floats(punch, max_float=8, bg_index=0, include_ground=False)
    total_holes = int(np.count_nonzero(punch > 0))
    return punch, {
        "weave_id": actual_id,
        "weave_name": spec["name"],
        "guide_ends": int(gw),
        "guide_picks": int(gh),
        "punch_ends": int(pw),
        "punch_picks": int(ph),
        "scale_ends": se,
        "scale_picks": sp,
        "closed_interior_pixels": int(np.count_nonzero(interior_m)),
        "boundary_cuts_fixed": cuts_fixed,
        "total_holes": total_holes,
        "punch_density_pct": round((total_holes / max(1, pw * ph)) * 100.0, 2),
        "max_warp_float": int(fl["max_warp_float"]),
        "max_weft_float": int(fl["max_weft_float"]),
        "float_risk_pixels": int(fl["risk_pixels"]),
    }


def _select_interweave_window(grid: np.ndarray, max_ends: int, max_picks: int) -> Tuple[np.ndarray, int, int]:
    """Select an informative `(<=max_picks, <=max_ends)` window centered on motif activity."""
    h, w = grid.shape
    tw = min(w, max(1, int(max_ends)))
    th = min(h, max(1, int(max_picks)))
    if w <= tw and h <= th:
        return grid, 0, 0
    ys, xs = np.nonzero(grid > 0)
    if xs.size == 0:
        return grid[:th, :tw], 0, 0
    cx = int(np.median(xs))
    cy = int(np.median(ys))
    x0 = max(0, min(w - tw, cx - tw // 2))
    y0 = max(0, min(h - th, cy - th // 2))
    return grid[y0 : y0 + th, x0 : x0 + tw], x0, y0


def _draw_interweaving_image(
    punch_grid: np.ndarray,
    max_ends: int = 48,
    max_picks: int = 48,
    pick_origin: str = "bottom",
    end_origin: str = "left",
    warp_rgb: Tuple[int, int, int] = (238, 198, 108),
    weft_rgb: Tuple[int, int, int] = (132, 32, 56),
    highlight_floats_over: int = 8,
    title: str = "Interweaving Simulation (Warp Over Weft)",
) -> Image.Image:
    """Render Panel (d): interlaced warp & weft threads with float-risk warning markers."""
    bin_full = np.where(np.asarray(punch_grid) > 0, np.uint8(1), np.uint8(0))
    fh, fw = bin_full.shape
    sub, x0, y0 = _select_interweave_window(bin_full, max_ends=max_ends, max_picks=max_picks)
    sh, sw = sub.shape
    fl = analyze_floats(sub, max_float=highlight_floats_over, bg_index=0, include_ground=False)
    risk = fl["risk_mask"]

    cell = 16 if max(sw, sh) <= 32 else (13 if max(sw, sh) <= 48 else 10)
    ml, mt, mr, mb = 64, 54, 24, 46
    bw, bh = sw * cell, sh * cell
    im = Image.new("RGB", (ml + bw + mr, mt + bh + mb), (255, 255, 255))
    dr = ImageDraw.Draw(im)

    dr.text((ml, 10), f"{title} ({sw}×{sh} ends×picks window)", fill=(15, 81, 50))
    dr.text(
        (ml, 28),
        f"Gold Vertical = Warp Up (1) | Maroon Horizontal = Weft Up (0) | Max Float W/Wf: {fl['max_warp_float']}/{fl['max_weft_float']}",
        fill=(70, 78, 74),
    )

    # Dark cloth bed underneath yarn intersections
    dr.rectangle([ml, mt, ml + bw, mt + bh], fill=(28, 32, 30))

    warp_hi = tuple(min(255, c + 28) for c in warp_rgb)
    warp_lo = tuple(max(0, c - 36) for c in warp_rgb)
    weft_hi = tuple(min(255, c + 28) for c in weft_rgb)
    weft_lo = tuple(max(0, c - 30) for c in weft_rgb)
    pad = max(1, cell // 6)

    for r in range(sh):
        py0 = mt + r * cell
        py1 = py0 + cell - 1
        ty0, ty1 = py0 + pad, max(py0 + pad + 1, py1 - pad)
        for c in range(sw):
            px0 = ml + c * cell
            px1 = px0 + cell - 1
            tx0, tx1 = px0 + pad, max(px0 + pad + 1, px1 - pad)
            if sub[r, c] > 0:
                # Weft passes behind, Warp passes over vertically
                dr.rectangle([px0, ty0 + 1, px1, ty1 - 1], fill=weft_lo)
                dr.rectangle([tx0, py0, tx1, py1], fill=warp_rgb, outline=warp_lo)
                dr.line([(tx0 + 1, py0), (tx0 + 1, py1)], fill=warp_hi, width=1)
                if risk[r, c]:
                    dr.rectangle([tx0, py0, tx1, py1], outline=(239, 68, 68))
            else:
                # Warp passes behind, Weft passes over horizontally
                dr.rectangle([tx0 + 1, py0, tx1 - 1, py1], fill=warp_lo)
                dr.rectangle([px0, ty0, px1, ty1], fill=weft_rgb, outline=weft_lo)
                dr.line([(px0, ty0 + 1), (px1, ty0 + 1)], fill=weft_hi, width=1)

    step_lbl = 4 if max(sw, sh) <= 32 else 8
    for c in range(0, sw, step_lbl):
        gx = x0 + c
        end_num = (fw - gx) if end_origin == "right" else (gx + 1)
        dr.text((ml + c * cell + 1, mt + bh + 6), str(end_num), fill=(15, 81, 50))
    for r in range(0, sh, step_lbl):
        gy = y0 + r
        pick_num = (fh - gy) if pick_origin == "bottom" else (gy + 1)
        dr.text((10, mt + r * cell + 1), f"P{pick_num}", fill=(15, 81, 50))

    return im


def render_interweaving_simulation(
    punch_grid: np.ndarray,
    calibration: OnePxCalibration,
    max_ends: int = 48,
    max_picks: int = 48,
    fmt: str = "png",
    title: str = "Interweaving Simulation (Warp Over Weft)",
) -> bytes:
    """Render Panel (d) Warp×Weft yarn interlacing simulation in PNG or PDF format."""
    im = _draw_interweaving_image(
        punch_grid,
        max_ends=max_ends,
        max_picks=max_picks,
        pick_origin=calibration.pick_origin,
        end_origin=calibration.end_origin,
        title=title,
    )
    buf = io.BytesIO()
    if fmt == "pdf":
        im.save(buf, format="PDF", resolution=150.0)
    else:
        im.save(buf, format="PNG")
    return buf.getvalue()


CARD_SPECS: List[Dict[str, Any]] = [
    {"hooks": 120, "rows": 8, "cols": 15, "name": "120-Hook Handloom Border (8×15)"},
    {"hooks": 200, "rows": 8, "cols": 25, "name": "200-Hook Narrow Jacquard (8×25)"},
    {"hooks": 240, "rows": 8, "cols": 30, "name": "240-Hook Fine Border (8×30)"},
    {"hooks": 256, "rows": 8, "cols": 32, "name": "256-Hook Mini Buta (8×32)"},
    {"hooks": 400, "rows": 8, "cols": 50, "name": "400-Hook Medium Banarasi/Kanjivaram (8×50)"},
    {"hooks": 600, "rows": 12, "cols": 50, "name": "600-Hook Full Silk Border/Butti (12×50)"},
    {"hooks": 800, "rows": 16, "cols": 50, "name": "800-Hook Twin 400-Bank (16×50)"},
    {"hooks": 1344, "rows": 16, "cols": 84, "name": "1344-Hook Fine Silk Pallu (16×84)"},
    {"hooks": 2400, "rows": 16, "cols": 150, "name": "2400-Hook Heavy Bridal Silk (16×150)"},
]


def recommend_card_spec(ends: int, total_hooks: int = 0) -> Dict[str, Any]:
    """Select the tightest fitting standard Indian Jacquard punched card geometry."""
    target = max(int(ends), int(total_hooks or 0))
    for spec in CARD_SPECS:
        if spec["hooks"] >= ends and (total_hooks <= 0 or spec["hooks"] >= total_hooks):
            return dict(spec)
    for spec in CARD_SPECS:
        if spec["hooks"] >= ends:
            return dict(spec)
    cols = max(1, (ends + 15) // 16)
    return {
        "hooks": cols * 16,
        "rows": 16,
        "cols": cols,
        "name": f"{cols * 16}-Hook Electronic / Modular Card (16×{cols})",
    }


def regularize_punch_steps(mask: np.ndarray, connectivity: int = 8) -> Tuple[np.ndarray, int]:
    """Eliminate isolated 1-px micro-wobble teeth on straight spans without moving motifs > 1 px.

    Specifically checks 1-px single-cell detours along orthogonal horizontal/vertical spans:
    `###` where middle cell bulged 1 px orthogonally `[. # .]` with clear background on opposite side,
    snapping the protruding notch inline so punched cards trace smooth card-cutter runs.
    """
    work = np.asarray(mask > 0, dtype=np.uint8).copy()
    h, w = work.shape
    smoothed = 0
    if h < 5 or w < 5:
        return work > 0, 0

    # Horizontal segment notch smoothing (e.g. a single pixel popped up/down off a flat row)
    for y in range(2, h - 2):
        for x in range(2, w - 2):
            if work[y, x] == 0 and work[y, x - 1] == 1 and work[y, x + 1] == 1:
                # Check 1-px bump above
                if (
                    work[y - 1, x] == 1
                    and work[y - 1, x - 1] == 0
                    and work[y - 1, x + 1] == 0
                    and work[y - 2, x] == 0
                    and work[y + 1, x] == 0
                ):
                    work[y - 1, x] = 0
                    work[y, x] = 1
                    smoothed += 1
                # Check 1-px bump below
                elif (
                    work[y + 1, x] == 1
                    and work[y + 1, x - 1] == 0
                    and work[y + 1, x + 1] == 0
                    and work[y + 2, x] == 0
                    and work[y - 1, x] == 0
                ):
                    work[y + 1, x] = 0
                    work[y, x] = 1
                    smoothed += 1

    # Vertical segment notch smoothing
    for y in range(2, h - 2):
        for x in range(2, w - 2):
            if work[y, x] == 0 and work[y - 1, x] == 1 and work[y + 1, x] == 1:
                if (
                    work[y, x - 1] == 1
                    and work[y - 1, x - 1] == 0
                    and work[y + 1, x - 1] == 0
                    and work[y, x - 2] == 0
                    and work[y, x + 1] == 0
                ):
                    work[y, x - 1] = 0
                    work[y, x] = 1
                    smoothed += 1
                elif (
                    work[y, x + 1] == 1
                    and work[y - 1, x + 1] == 0
                    and work[y + 1, x + 1] == 0
                    and work[y, x + 2] == 0
                    and work[y, x - 1] == 0
                ):
                    work[y, x + 1] = 0
                    work[y, x] = 1
                    smoothed += 1

    cleaned = enforce_strict_1px(work > 0, connectivity=connectivity)
    return cleaned, smoothed


def analyze_punch_card_metrics(grid: np.ndarray, calibration: OnePxCalibration) -> Dict[str, Any]:
    """Summarize physical card count, empty skipped cards, duplicate consecutive rows & float stats."""
    bin_g = (np.asarray(grid) > 0).astype(np.uint8)
    h, w = bin_g.shape
    row_sums = bin_g.sum(axis=1)
    blank_cards = int(np.count_nonzero(row_sums == 0))
    total_holes = int(row_sums.sum())
    dup_consecutive = 0
    for y in range(1, h):
        if np.array_equal(bin_g[y], bin_g[y - 1]):
            dup_consecutive += 1

    hooks_rep = analyze_hook_optimization(bin_g, calibration)
    card_spec = recommend_card_spec(w, calibration.total_hooks)
    return {
        "total_cards": h,
        "ends_per_card": w,
        "total_holes": total_holes,
        "blank_cards": blank_cards,
        "active_cards": h - blank_cards,
        "duplicate_consecutive_cards": dup_consecutive,
        "punch_density_pct": round((total_holes / max(1, w * h)) * 100.0, 2),
        "max_warp_float": hooks_rep["max_warp_float"],
        "max_weft_float": hooks_rep["max_weft_float"],
        "unique_hooks_needed": hooks_rep["unique_hooks_needed"],
        "card_spec": card_spec,
    }


def improve_for_graph_and_punch(
    grid: np.ndarray,
    calibration: OnePxCalibration,
    pipeline: PipelineConfig,
    auto_bind_long_floats: bool = False,
    max_float_len: int = 8,
    bind_weave: str = "satin_8",
) -> Tuple[np.ndarray, Dict[str, Any]]:
    """Auto-improve 1/2/3-px CAD pattern for clean graph printing & reliable Jacquard card punching.

    Guaranteed size-locked (`W×H` unchanged) and strictly binary `{0, 1}`.
    """
    orig = np.where(np.asarray(grid) > 0, np.uint8(1), np.uint8(0))
    before_val = validate_onepx_grid(orig, calibration, pipeline)
    before_card = analyze_punch_card_metrics(orig, calibration)

    lw = max(1, min(3, int(getattr(pipeline, "line_width", 1))))
    conn = 4 if (pipeline.cad_fill_mode == "8-way" or pipeline.connectivity == 4) else 8

    # 1. Clean 1-px structural core (or optional solid weave binding if multi-px float areas exist)
    work = orig > 0
    jaggies_smoothed = 0
    floats_bound = 0

    if lw == 1:
        work = enforce_strict_1px(work, connectivity=conn)
        if pipeline.max_spur_len > 0:
            work = prune_spurs(work, max_spur_len=pipeline.max_spur_len)
        if pipeline.min_fragment_len > 1:
            work = remove_orphan_fragments(work, min_len=pipeline.min_fragment_len, connectivity=8)
        work = bridge_endpoint_gaps(work, max_gap_px=max(2, pipeline.gap_bridge_px), seamless=calibration.seamless_repeat)
        work, jaggies_smoothed = regularize_punch_steps(work, connectivity=conn)
        work = enforce_strict_1px(work, connectivity=conn)
    else:
        # Preserve symmetric 2/3-px widths while still pruning stray speckles & bridging breaks
        if pipeline.min_fragment_len > 1:
            work = remove_orphan_fragments(work, min_len=pipeline.min_fragment_len, connectivity=8)
        work = bridge_endpoint_gaps(work, max_gap_px=max(2, pipeline.gap_bridge_px), seamless=calibration.seamless_repeat)
        if auto_bind_long_floats and before_card["max_weft_float"] > max_float_len:
            u8 = np.where(work, np.uint8(1), np.uint8(0))
            bound, stats = bind_long_floats(u8, max_float=max_float_len, weave_type=bind_weave, bg_index=0)
            work = bound > 0
            floats_bound = int(stats.get("stitches_added", 0))

    out = np.where(work, np.uint8(1), np.uint8(0))
    after_val = validate_onepx_grid(out, calibration, pipeline)
    after_card = analyze_punch_card_metrics(out, calibration)

    added = int(np.count_nonzero((out > 0) & (orig == 0)))
    removed = int(np.count_nonzero((out == 0) & (orig > 0)))

    return out, {
        "changed_pixels": added + removed,
        "added_pixels": added,
        "removed_pixels": removed,
        "jaggies_smoothed": jaggies_smoothed,
        "floats_bound": floats_bound,
        "issues_before": before_val.error_count + before_val.warning_count,
        "issues_after": after_val.error_count + after_val.warning_count,
        "open_gaps_before": before_val.summary.get("open_gaps", 0),
        "open_gaps_after": after_val.summary.get("open_gaps", 0),
        "spurs_before": before_val.summary.get("spurs", 0),
        "spurs_after": after_val.summary.get("spurs", 0),
        "before_card": before_card,
        "after_card": after_card,
        "status": after_val.status,
    }


def _draw_weaver_graph_image(
    grid: np.ndarray,
    calibration: OnePxCalibration,
    title: str = "Saree Weaver Graph & Card Sheet",
    shuttle_arrows: bool = True,
) -> Image.Image:
    """Render Weaver Point-Paper Graph Sheet with Hook Blocks (B1, B2...) & Card # into a PIL Image."""
    bin_g = np.where(np.asarray(grid) > 0, np.uint8(1), np.uint8(0))
    h, w = bin_g.shape
    spec = recommend_card_spec(w, calibration.total_hooks)
    block_e = max(2, int(calibration.group_step_ends or spec["rows"]))
    block_p = max(2, int(calibration.group_step_picks or spec["rows"]))

    max_dim = max(w, h)
    cell_px = (
        12 if max_dim <= 200 else (
            8 if max_dim <= 450 else (
                5 if max_dim <= 900 else (
                    3 if max_dim <= 1500 else (2 if max_dim <= 2800 else 1)
                )
            )
        )
    )
    margin_l, margin_t, margin_r, margin_b = 96, 86, 36, 54
    body_w, body_h = w * cell_px, h * cell_px
    sheet_w = margin_l + body_w + margin_r
    sheet_h = margin_t + body_h + margin_b

    img = Image.new("RGB", (sheet_w, sheet_h), (255, 255, 255))
    dr = ImageDraw.Draw(img)

    dr.text(
        (margin_l, 12),
        f"{title}  |  {w} Ends × {h} Picks (Cards)  |  Card Spec: {spec['name']}",
        fill=(15, 81, 50),
    )
    dr.text(
        (margin_l, 30),
        f"Loom: {int(round(calibration.epi))} EPI × {int(round(calibration.ppi))} PPI  |  Pick 1 Origin: {calibration.pick_origin.upper()}  |  Block Ruling: {block_e}×{block_p}",
        fill=(70, 78, 74),
    )

    grid_rgb = np.where(bin_g[:, :, None] > 0, np.uint8(18), np.uint8(255))
    grid_rgb = np.repeat(grid_rgb, 3, axis=2)
    cell_img = Image.fromarray(grid_rgb, mode="RGB").resize((body_w, body_h), Image.Resampling.NEAREST)
    img.paste(cell_img, (margin_l, margin_t))

    if cell_px >= 4:
        for c in range(w + 1):
            x = margin_l + c * cell_px
            dr.line([(x, margin_t), (x, margin_t + body_h)], fill=(216, 222, 219), width=1)
        for r in range(h + 1):
            y = margin_t + r * cell_px
            dr.line([(margin_l, y), (margin_l + body_w, y)], fill=(216, 222, 219), width=1)

    b_idx = 0
    for c in range(0, w, block_e):
        b_idx += 1
        x0 = margin_l + c * cell_px
        if cell_px * block_e >= 22:
            dr.text((x0 + 3, margin_t - 32), f"B{b_idx}", fill=(140, 95, 10))
        if c > 0:
            is_maj = (b_idx - 1) % 5 == 0
            dr.line([(x0, margin_t), (x0, margin_t + body_h)], fill=(15, 81, 50) if is_maj else (110, 130, 118), width=2 if is_maj else 1)
        end_lbl = (w - c) if calibration.end_origin == "right" else (c + 1)
        if c == 0 or (c // block_e) % (1 if cell_px >= 8 else 2) == 0:
            dr.text((x0 + 2, margin_t - 16), str(end_lbl), fill=(15, 81, 50))

    p_stride = 1 if cell_px >= 10 else (block_p if cell_px * block_p >= 14 else block_p * 2)
    for r in range(h):
        pick_num = (h - r) if calibration.pick_origin == "bottom" else (r + 1)
        y_top = margin_t + r * cell_px
        if pick_num % block_p == 0:
            is_maj = (pick_num % (block_p * 5) == 0) or (pick_num % 100 == 0)
            by = margin_t + (r if calibration.pick_origin == "bottom" else r + 1) * cell_px
            dr.line([(margin_l, by), (margin_l + body_w, by)], fill=(15, 81, 50) if is_maj else (110, 130, 118), width=2 if is_maj else 1)
        if pick_num == 1 or pick_num == h or (pick_num % p_stride == 0):
            arrow = (" →" if (pick_num % 2 == 1) else " ←") if shuttle_arrows else ""
            dr.text((8, max(margin_t, min(margin_t + body_h - 12, y_top + cell_px // 2 - 5))), f"C{pick_num}{arrow}", fill=(15, 81, 50))

    dr.rectangle([margin_l, margin_t, margin_l + body_w, margin_t + body_h], outline=(15, 81, 50), width=2)

    metrics = analyze_punch_card_metrics(bin_g, calibration)
    dr.text(
        (margin_l, margin_t + body_h + 14),
        f"Total Cards: {metrics['total_cards']} (Active: {metrics['active_cards']}, Blank: {metrics['blank_cards']}, Consec-Dup: {metrics['duplicate_consecutive_cards']})  |  Total Holes: {metrics['total_holes']}  |  Max Float W/Wf: {metrics['max_warp_float']}/{metrics['max_weft_float']}",
        fill=(23, 32, 27),
    )
    return img


def render_weaver_punch_graph_sheet(
    grid: np.ndarray,
    calibration: OnePxCalibration,
    title: str = "Saree Weaver Graph & Card Sheet",
    fmt: str = "pdf",
    shuttle_arrows: bool = True,
) -> bytes:
    """Render an authentic Indian Saree Weaver Point-Paper Graph Sheet with Hook Blocks (B1, B2...) & Card #."""
    img = _draw_weaver_graph_image(grid, calibration, title=title, shuttle_arrows=shuttle_arrows)
    buf = io.BytesIO()
    if fmt == "pdf":
        img.save(buf, format="PDF", resolution=150.0)
    else:
        img.save(buf, format="PNG")
    return buf.getvalue()


def _draw_card_plate_on(
    dr: ImageDraw.ImageDraw,
    box_x: int,
    box_y: int,
    box_w: int,
    box_h: int,
    row_bits: np.ndarray,
    card_no: int,
    pick_num: int,
    spec: Dict[str, Any],
) -> None:
    """Draw one Jacquard punched card with orientation chamfer cut, Peg/Lacer holes & pattern matrix."""
    w = int(row_bits.shape[0])
    rows = int(spec["rows"])
    cols = max(int(spec["cols"]), math.ceil(w / max(1, rows)))
    cut = min(18, max(8, box_h // 8))

    # Card silhouette with authentic top-left chamfer cut preventing upside-down cylinder loading
    poly = [
        (box_x + cut, box_y),
        (box_x + box_w, box_y),
        (box_x + box_w, box_y + box_h),
        (box_x, box_y + box_h),
        (box_x, box_y + cut),
    ]
    dr.polygon(poly, fill=(244, 234, 209), outline=(140, 118, 74))
    dr.line(poly + [poly[0]], fill=(140, 118, 74), width=2)

    peg_positions = [box_x + 22, box_x + box_w - 22]
    if cols >= 25:
        peg_positions.append(box_x + box_w // 2)
    cy_mid = box_y + box_h // 2
    peg_r = max(5, min(9, box_h // 14))
    lacer_r = max(3, min(4, box_h // 28))
    for px in peg_positions:
        dr.ellipse([px - peg_r, cy_mid - peg_r, px + peg_r, cy_mid + peg_r], fill=(255, 255, 255), outline=(92, 75, 44), width=2)
    for lx in (box_x + 22, box_x + box_w - 22):
        for ly in (box_y + 18, box_y + box_h - 18):
            dr.ellipse([lx - lacer_r, ly - lacer_r, lx + lacer_r, ly + lacer_r], fill=(255, 255, 255), outline=(92, 75, 44), width=1)

    grid_x = box_x + 48
    grid_y = box_y + 18
    step_x = max(4.0, min(14.0, (box_w - 96) / max(1, cols)))
    step_y = max(5.0, min(14.0, (box_h - 42) / max(1, rows)))
    r_hole = max(2, int(min(step_x, step_y) * 0.34))

    holes = 0
    for end_idx in range(w):
        c_col = end_idx // rows
        c_row = end_idx % rows
        hx = int(grid_x + c_col * step_x)
        hy = int(grid_y + c_row * step_y)
        if row_bits[end_idx] > 0:
            holes += 1
            dr.ellipse([hx - r_hole, hy - r_hole, hx + r_hole, hy + r_hole], fill=(17, 20, 18))
        else:
            dr.point((hx, hy), fill=(180, 165, 130))

    dr.text(
        (grid_x, box_y + box_h - 19),
        f"Card #{card_no} (Pick {pick_num}) | Holes: {holes}/{w} | {rows}×{cols}",
        fill=(45, 36, 20),
    )


def _select_card_indices(bin_g: np.ndarray, pick_origin: str, max_cards: int) -> List[int]:
    h = bin_g.shape[0]
    indices = list(range(h - 1, -1, -1)) if pick_origin == "bottom" else list(range(h))
    if max_cards > 0 and len(indices) > max_cards:
        active = [y for y in indices if int(bin_g[y].sum()) > 0]
        return active[:max_cards] if active else indices[:max_cards]
    return indices


def render_punched_card_plates(
    grid: np.ndarray,
    calibration: OnePxCalibration,
    max_cards: int = 36,
    fmt: str = "pdf",
    title: str = "Jacquard Punched Cards",
) -> bytes:
    """Render visual mechanical Jacquard Punched Card Plates with Chamfer, Peg Holes, Lacer Holes & Pattern Holes."""
    bin_g = np.where(np.asarray(grid) > 0, np.uint8(1), np.uint8(0))
    h, w = bin_g.shape
    spec = recommend_card_spec(w, calibration.total_hooks)
    rows = int(spec["rows"])
    cols = max(int(spec["cols"]), math.ceil(w / max(1, rows)))
    indices = _select_card_indices(bin_g, calibration.pick_origin, max_cards)

    if fmt == "svg":
        card_w = max(560, 90 + cols * 12)
        card_h = max(120, 44 + rows * 10)
        gap = 18
        total_h = 56 + len(indices) * (card_h + gap)
        parts: List[str] = [
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{card_w + 40}" height="{total_h}" viewBox="0 0 {card_w + 40} {total_h}">',
            '<rect width="100%" height="100%" fill="#f6f3ec"/>',
            f'<text x="20" y="30" font-family="monospace" font-size="14" font-weight="bold" fill="#0f5132">{title} — {spec["name"]} ({len(indices)} cards shown)</text>',
        ]
        for idx, y_row in enumerate(indices):
            pick_num = (h - y_row) if calibration.pick_origin == "bottom" else (y_row + 1)
            cy = 48 + idx * (card_h + gap)
            parts.append(f'<g transform="translate(20,{cy})">')
            pts = f"14,0 {card_w},0 {card_w},{card_h} 0,{card_h} 0,14"
            parts.append(f'<polygon points="{pts}" fill="#efe2c4" stroke="#8a7448" stroke-width="1.5"/>')
            for lx in (18, card_w - 18):
                parts.append(f'<circle cx="{lx}" cy="{card_h // 2}" r="7" fill="#ffffff" stroke="#5c4b2c" stroke-width="1.5"/>')
                parts.append(f'<circle cx="{lx}" cy="16" r="3" fill="#ffffff" stroke="#5c4b2c"/>')
                parts.append(f'<circle cx="{lx}" cy="{card_h - 16}" r="3" fill="#ffffff" stroke="#5c4b2c"/>')
            holes = 0
            for end_idx in range(w):
                c_col = end_idx // rows
                c_row = end_idx % rows
                px = 46 + c_col * 12
                py = 22 + c_row * 10
                if bin_g[y_row, end_idx] > 0:
                    holes += 1
                    parts.append(f'<circle cx="{px}" cy="{py}" r="3.4" fill="#17201b"/>')
                else:
                    parts.append(f'<circle cx="{px}" cy="{py}" r="1.1" fill="#c5b490"/>')
            parts.append(f'<text x="46" y="{card_h - 7}" font-family="monospace" font-size="10" fill="#3a2f1a">Card #{idx + 1} (Pick {pick_num}) · Punched Holes: {holes}</text>')
            parts.append("</g>")
        parts.append("</svg>")
        return "\n".join(parts).encode("utf-8")

    page_w, page_h = 1240, 1754
    cards_per_page = 6
    pages: List[Image.Image] = []
    chunks = [indices[i : i + cards_per_page] for i in range(0, max(1, len(indices)), cards_per_page)]
    for p_idx, chunk in enumerate(chunks, start=1):
        im = Image.new("RGB", (page_w, page_h), (255, 255, 255))
        dr = ImageDraw.Draw(im)
        dr.text((48, 28), f"{title} — {spec['name']} — Sheet {p_idx}/{len(chunks)}", fill=(15, 81, 50))
        dr.text((48, 48), "Chamfer corner = Orientation Key | Rings = Peg Holes | Edge dots = Lacer Holes | Solid dots = Punched Holes", fill=(90, 96, 92))
        y_off = 82
        box_w = page_w - 96
        box_h = 240
        for k_i, y_row in enumerate(chunk):
            global_card = (p_idx - 1) * cards_per_page + k_i + 1
            pick_num = (h - y_row) if calibration.pick_origin == "bottom" else (y_row + 1)
            _draw_card_plate_on(dr, 48, y_off, box_w, box_h, bin_g[y_row], global_card, pick_num, spec)
            y_off += box_h + 24
        pages.append(im)

    buf = io.BytesIO()
    pages[0].save(buf, format="PDF", save_all=True, append_images=pages[1:], resolution=150.0)
    return buf.getvalue()


def _paste_fitted_panel(sheet: Image.Image, panel_img: Image.Image, rx: int, ry: int, rw: int, rh: int, heading: str) -> None:
    """Place a rendered panel image cleanly inside a bounded card frame on the 4-panel sheet."""
    dr = ImageDraw.Draw(sheet)
    dr.rectangle([rx, ry, rx + rw, ry + rh], fill=(252, 253, 252), outline=(185, 198, 190), width=2)
    dr.rectangle([rx, ry, rx + rw, ry + 32], fill=(238, 244, 240), outline=(185, 198, 190), width=1)
    dr.text((rx + 12, ry + 9), heading, fill=(15, 81, 50))

    avail_w = max(40, rw - 20)
    avail_h = max(40, rh - 44)
    scale = min(avail_w / max(1, panel_img.width), avail_h / max(1, panel_img.height))
    nw = max(1, int(round(panel_img.width * scale)))
    nh = max(1, int(round(panel_img.height * scale)))
    resized = panel_img.resize((nw, nh), Image.Resampling.NEAREST if scale >= 1 else Image.Resampling.BILINEAR)
    px = rx + 10 + (avail_w - nw) // 2
    py = ry + 38 + (avail_h - nh) // 2
    sheet.paste(resized, (px, py))


def render_four_panel_cad_sheet(
    guide_grid: np.ndarray,
    calibration: OnePxCalibration,
    weave_id: str = "damask_twill_3_1",
    scale_factor: int = 1,
    cad_fill_mode: str = "4-way",
    title: str = "Saree Jacquard 4-Panel Engineering Plate",
    fmt: str = "pdf",
) -> bytes:
    """Render Figure-3 style (a) Guide Graph, (b) Punching Graph, (c) Four Punched Cards, (d) Interweaving."""
    guide_u8 = np.where(np.asarray(guide_grid) > 0, np.uint8(1), np.uint8(0))
    punch_u8, p_info = guide_to_punching_graph(
        guide_u8,
        weave_id=weave_id,
        scale_ends=scale_factor,
        scale_picks=scale_factor,
        cad_fill_mode=cad_fill_mode,
    )

    img_a = _draw_weaver_graph_image(guide_u8, calibration, title="(a) Guide Graph", shuttle_arrows=False)
    cal_punch = OnePxCalibration(
        epi=calibration.epi,
        ppi=calibration.ppi,
        total_hooks=max(calibration.total_hooks, punch_u8.shape[1]),
        target_ends=punch_u8.shape[1],
        target_picks=punch_u8.shape[0],
        end_origin=calibration.end_origin,
        pick_origin=calibration.pick_origin,
        group_step_ends=calibration.group_step_ends * max(1, int(scale_factor)),
        group_step_picks=calibration.group_step_picks * max(1, int(scale_factor)),
    )
    img_b = _draw_weaver_graph_image(punch_u8, cal_punch, title=f"(b) Punching Graph ({p_info['weave_name']})", shuttle_arrows=True)

    # Panel (c): Four Representative Active Punched Cards
    cw, ch = 800, 520
    img_c = Image.new("RGB", (cw, ch), (255, 255, 255))
    dr_c = ImageDraw.Draw(img_c)
    spec_c = recommend_card_spec(punch_u8.shape[1], cal_punch.total_hooks)
    four_idx = _select_card_indices(punch_u8, cal_punch.pick_origin, 4)
    dr_c.text((16, 10), f"(c) First 4 Punched Cards — {spec_c['name']}", fill=(15, 81, 50))
    card_h = max(84, (ch - 68) // max(1, len(four_idx)) - 10)
    for k_i, y_row in enumerate(four_idx):
        pick_num = (punch_u8.shape[0] - y_row) if cal_punch.pick_origin == "bottom" else (y_row + 1)
        _draw_card_plate_on(dr_c, 16, 36 + k_i * (card_h + 10), cw - 32, card_h, punch_u8[y_row], k_i + 1, pick_num, spec_c)

    img_d = _draw_interweaving_image(
        punch_u8,
        max_ends=48,
        max_picks=48,
        pick_origin=cal_punch.pick_origin,
        end_origin=cal_punch.end_origin,
        title="(d) Interweaving of Ends × Picks",
    )

    sheet_w, sheet_h = 1754, 1240
    sheet = Image.new("RGB", (sheet_w, sheet_h), (247, 249, 248))
    dr_s = ImageDraw.Draw(sheet)
    dr_s.text(
        (34, 16),
        f"{title}  |  Guide: {guide_u8.shape[1]}×{guide_u8.shape[0]} → Punch: {punch_u8.shape[1]}×{punch_u8.shape[0]} (Scale {scale_factor}×)  |  Max Float W/Wf: {p_info['max_warp_float']}/{p_info['max_weft_float']}",
        fill=(15, 81, 50),
    )

    pw = (sheet_w - 88) // 2
    ph = (sheet_h - 94) // 2
    _paste_fitted_panel(sheet, img_a, 34, 48, pw, ph, f"(a) Guide Graph ({guide_u8.shape[1]}×{guide_u8.shape[0]} locked)")
    _paste_fitted_panel(sheet, img_b, 54 + pw, 48, pw, ph, f"(b) Punching Graph ({p_info['weave_name']})")
    _paste_fitted_panel(sheet, img_c, 34, 68 + ph, pw, ph, "(c) Four Punched Cards (Cylinder Orientation)")
    _paste_fitted_panel(sheet, img_d, 54 + pw, 68 + ph, pw, ph, "(d) Simulated Warp×Weft Interweaving (≤48×48 ends×picks)")

    buf = io.BytesIO()
    if fmt == "pdf":
        sheet.save(buf, format="PDF", resolution=150.0)
    else:
        sheet.save(buf, format="PNG")
    return buf.getvalue()


def export_piano_punch_script_csv(grid: np.ndarray, calibration: OnePxCalibration) -> bytes:
    """Export row-by-row Piano Card-Cutting key sequence CSV (Card #, Pick #, Active Hooks, Blocks)."""
    bin_g = np.where(np.asarray(grid) > 0, np.uint8(1), np.uint8(0))
    h, w = bin_g.shape
    spec = recommend_card_spec(w, calibration.total_hooks)
    rows_per_card = int(spec["rows"])

    sbuf = io.StringIO()
    wr = csv.writer(sbuf)
    wr.writerow(["Card_No", "Pick_No", "Holes_Count", "Card_Spec", "Matrix_Positions_Row_Col", "Hook_Numbers"])

    indices = list(range(h - 1, -1, -1)) if calibration.pick_origin == "bottom" else list(range(h))
    for card_no, y_row in enumerate(indices, start=1):
        pick_num = (h - y_row) if calibration.pick_origin == "bottom" else (y_row + 1)
        lifted = np.nonzero(bin_g[y_row] > 0)[0]
        if lifted.size == 0:
            wr.writerow([card_no, pick_num, 0, spec["name"], "BLANK_CARD", ""])
            continue
        mat_pos = [f"C{int(e) // rows_per_card + 1}R{int(e) % rows_per_card + 1}" for e in lifted[:60]]
        hooks = [str(int(calibration.hook_start) + int(e) + int(calibration.selvedge_offset)) for e in lifted[:60]]
        suffix = f" (+{lifted.size - 60} more)" if lifted.size > 60 else ""
        wr.writerow([
            card_no,
            pick_num,
            int(lifted.size),
            spec["name"],
            " ".join(mat_pos) + suffix,
            ",".join(hooks) + suffix,
        ])
    return sbuf.getvalue().encode("utf-8")


def export_weaver_rle_txt(grid: np.ndarray, calibration: OnePxCalibration) -> bytes:
    """Export per-pick Run-Length Encoding weaver callout text (e.g. 'Pick 12: 40 down, 15 up...')."""
    bin_g = np.where(np.asarray(grid) > 0, np.uint8(1), np.uint8(0))
    h, w = bin_g.shape
    lines: List[str] = []
    indices = list(range(h - 1, -1, -1)) if calibration.pick_origin == "bottom" else list(range(h))

    for pick_no, y_row in enumerate(indices, start=1):
        row = bin_g[y_row]
        if w == 0:
            lines.append(f"Pick {pick_no}: ")
            continue
        parts: List[str] = []
        cur = int(row[0])
        count = 1
        for x in range(1, w):
            v = int(row[x])
            if v == cur:
                count += 1
            else:
                parts.append(f"{count} {'up' if cur == 1 else 'down'}")
                cur = v
                count = 1
        parts.append(f"{count} {'up' if cur == 1 else 'down'}")
        lines.append(f"Pick {pick_no}: " + ", ".join(parts))

    return "\n".join(lines).encode("utf-8")
