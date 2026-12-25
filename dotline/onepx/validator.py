"""Automated Loom-Ready Validator, Auto-Fixer, and Region Previewer for 1-Px Line Studio (V1-V3)."""

from __future__ import annotations

from collections import deque
import math
from typing import Any, Dict, List, Optional, Set, Tuple

import cv2
import numpy as np

from dotline.engine.geometry import rasterize_bresenham
from dotline.engine.line_cleaner import _neighbor_degree
from dotline.onepx.calibration import check_calibration_rules, find_broken_seam_joins
from dotline.onepx.models import (
    OnePxCalibration,
    PipelineConfig,
    ValidationIssue,
    ValidationReport,
)
from dotline.onepx.pipeline import (
    _n4_count,
    _n8_components_count,
    bridge_endpoint_gaps,
    enforce_strict_1px,
    prune_spurs,
    remove_orphan_fragments,
    separate_close_parallel_lines,
    thin_mask_tiled,
)


def _skeleton_within_hops(fg: np.ndarray, sy: int, sx: int, max_hops: int) -> Set[Tuple[int, int]]:
    """Return foreground coordinates reachable within `max_hops` 8-connected steps."""
    h, w = fg.shape
    visited: Set[Tuple[int, int]] = {(sy, sx)}
    q = deque([(sy, sx, 0)])
    while q:
        y, x, d = q.popleft()
        if d >= max_hops:
            continue
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                if dy == 0 and dx == 0:
                    continue
                ny, nx = y + dy, x + dx
                if 0 <= ny < h and 0 <= nx < w and fg[ny, nx] and (ny, nx) not in visited:
                    visited.add((ny, nx))
                    q.append((ny, nx, d + 1))
    return visited


ISSUE_TOOLTIPS: Dict[str, str] = {
    "NON_BINARY": "Anti-aliased or grey pixels exist. Jacquard looms can only weave 2 states (warp up/down = 0 or 1); grey breaks card punching.",
    "THICK_CLUSTER": "Line is thicker than 1 pixel (2×2 clump or L-corner). This causes uneven 2-pick / double-thread lifts along motifs in weaving.",
    "FILL_LEAK": "Diagonal-only pixel step lets 8-way CAD flood-fill leak outside the motif into the saree body.",
    "ORPHAN_FRAGMENT": "Tiny isolated dot (< N px) not attached to any motif — weaves as unwanted loose float specks on the cloth.",
    "SHORT_SPUR": "Short loose 'hair' (< M px) sticking off a motif outline that adds stray needle lifts in the Jacquard graph.",
    "OPEN_GAP": "Break (<= G px) between two ends keeps a motif open so CAD weave fill leaks out into the background.",
    "TOO_CLOSE_LINES": "Two parallel lines sit closer than S empty pixels and merge into a thick smudge when woven.",
    "SMALL_REGION": "Enclosed ground pocket smaller than A pixels — too tiny to hold a saree weave/twill structure cleanly.",
    "BROKEN_REPEAT_JOIN": "Line reaches the border edge without joining at the matching repeat coordinate across the wrap.",
}


def validate_onepx_grid(
    grid: np.ndarray,
    calibration: OnePxCalibration,
    pipeline: PipelineConfig,
    max_issues_per_code: int = 30,
) -> ValidationReport:
    """Run all Loom-Ready / CAD-Ready checks (F2.2) and report exact `(end, pick)` coordinates."""
    issues: List[ValidationIssue] = []
    h, w = grid.shape
    fg = grid > 0
    fg_u8 = fg.astype(np.uint8)
    conn = 8 if pipeline.connectivity == 8 else 4
    fill_conn = 8 if pipeline.cad_fill_mode == "8-way" else 4
    is_1px_mode = getattr(pipeline, "line_width", 1) == 1

    def _to_end(x_col: int) -> int:
        return (w - x_col) if getattr(calibration, "end_origin", "left") == "right" else (x_col + 1)

    def _to_pick(y_row: int) -> int:
        return (h - y_row) if calibration.pick_origin == "bottom" else (y_row + 1)

    def _add(code: str, severity: str, category: str, msg: str, x_col: int, y_row: int, fixable: bool = True, **details: Any) -> None:
        end_num = _to_end(int(x_col))
        pick_num = _to_pick(int(y_row))
        hook_num = int(getattr(calibration, "hook_start", 1)) + (end_num - 1) + int(getattr(calibration, "selvedge_offset", 0))
        details.setdefault("x", int(x_col))
        details.setdefault("y", int(y_row))
        details.setdefault("hook", hook_num)
        details.setdefault("tooltip", ISSUE_TOOLTIPS.get(code, msg))
        issues.append(
            ValidationIssue(
                issue_id=f"{code}_{len(issues) + 1}",
                code=code,
                severity=severity,
                category=category,
                message=msg,
                end=end_num,
                pick=pick_num,
                fixable=fixable,
                details=details,
            )
        )

    # 1. Non-binary pixel values (R2)
    non_bin_ys, non_bin_xs = np.nonzero((grid != 0) & (grid != 1))
    if non_bin_ys.size > 0:
        _add(
            "NON_BINARY",
            "error",
            "Non-Binary Pixel",
            f"Found {int(non_bin_ys.size)} non-binary pixels (values other than 0 or 1).",
            int(non_bin_xs[0]),
            int(non_bin_ys[0]),
            count=int(non_bin_ys.size),
        )

    # 2. Thick spots / redundant 2x2 L-corners (only enforced in 1-px mode, F1.6)
    thick_count = 0
    if is_1px_mode and h >= 2 and w >= 2:
        b2 = fg_u8[:-1, :-1] + fg_u8[:-1, 1:] + fg_u8[1:, :-1] + fg_u8[1:, 1:]
        thick4_ys, thick4_xs = np.nonzero(b2 == 4)
        padded = np.pad(fg_u8, 1, mode="constant", constant_values=0)
        if thick4_ys.size > 0:
            for y, x in zip(thick4_ys[:max_issues_per_code].tolist(), thick4_xs[:max_issues_per_code].tolist()):
                thick_count += 1
                _add("THICK_CLUSTER", "error", "Thick Pixel", "2×2 solid clump (thicker than 1 px).", x, y)

        if pipeline.connectivity == 8:
            b3_ys, b3_xs = np.nonzero(b2 == 3)
            for y, x in zip(b3_ys.tolist(), b3_xs.tolist()):
                if thick_count >= max_issues_per_code:
                    break
                for dy in (0, 1):
                    for dx in (0, 1):
                        cy, cx = y + dy, x + dx
                        if not fg[cy, cx]:
                            continue
                        win = padded[cy : cy + 3, cx : cx + 3]
                        deg8 = int(win.sum()) - 1
                        if deg8 >= 2 and _n4_count(win) <= 2 and _n8_components_count(win) == 1:
                            thick_count += 1
                            _add("THICK_CLUSTER", "error", "Thick Pixel", "Redundant L-corner pixel in 2×2 clump.", cx, cy)
                            break
                    else:
                        continue
                    break

    # 3. CAD Fill-mode leak check on diagonal corners (R3 / T8)
    leak_count = 0
    if is_1px_mode and pipeline.cad_fill_mode == "8-way" and h >= 2 and w >= 2:
        tl_br = (fg[:-1, :-1]) & (fg[1:, 1:]) & (~fg[:-1, 1:]) & (~fg[1:, :-1])
        tr_bl = (fg[:-1, 1:]) & (fg[1:, :-1]) & (~fg[:-1, :-1]) & (~fg[1:, 1:])
        lys, lxs = np.nonzero(tl_br | tr_bl)
        leak_count = int(lys.size)
        for y, x in zip(lys[:max_issues_per_code].tolist(), lxs[:max_issues_per_code].tolist()):
            _add(
                "FILL_LEAK",
                "error",
                "Fill Leak",
                "Diagonal-only join leaks under 8-way CAD flood fill (switch to 4-way connectivity or bridge corner).",
                x,
                y,
            )

    # 4. Orphan fragments shorter than N (R4)
    n_comp, labels, stats, centroids = cv2.connectedComponentsWithStats(fg_u8, connectivity=conn)
    orphan_count = 0
    for lbl in range(1, n_comp):
        area = int(stats[lbl, cv2.CC_STAT_AREA])
        if area < pipeline.min_fragment_len:
            orphan_count += 1
            if orphan_count <= max_issues_per_code:
                cx, cy = int(round(centroids[lbl][0])), int(round(centroids[lbl][1]))
                _add(
                    "ORPHAN_FRAGMENT",
                    "warning",
                    "Orphan",
                    f"Orphan fragment of {area} px (< {pipeline.min_fragment_len} px).",
                    min(w - 1, max(0, cx)),
                    min(h - 1, max(0, cy)),
                    area=area,
                )

    # 5. Spurs shorter than M (R4)
    deg = _neighbor_degree(fg_u8)
    ep_ys, ep_xs = np.nonzero(fg & (deg == 1))
    ep_coords = list(zip(ep_ys.tolist(), ep_xs.tolist()))
    spur_count = 0
    neighbors8 = [(-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (-1, 1), (1, -1), (1, 1)]
    if is_1px_mode and pipeline.max_spur_len > 0 and len(ep_coords) <= 15000:
        for sy, sx in ep_coords:
            branch = [(sy, sx)]
            cy, cx = sy, sx
            hit_junction = False
            while len(branch) < pipeline.max_spur_len:
                nxt = None
                for dy, dx in neighbors8:
                    ny, nx = cy + dy, cx + dx
                    if 0 <= ny < h and 0 <= nx < w and fg[ny, nx] and (ny, nx) not in branch:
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
            if hit_junction and len(branch) < pipeline.max_spur_len:
                spur_count += 1
                if spur_count <= max_issues_per_code:
                    _add(
                        "SHORT_SPUR",
                        "warning",
                        "Spur",
                        f"Short spur of {len(branch)} px (< {pipeline.max_spur_len} px) off junction.",
                        sx,
                        sy,
                        length=len(branch),
                    )

    # 6. Open gaps between endpoints <= G px (R5)
    gap_count = 0
    if len(ep_coords) >= 2 and len(ep_coords) <= 8000:
        max_c_dist = float(max(1, pipeline.gap_bridge_px) + 1) * 1.45
        seen_pairs: Set[Tuple[int, int, int, int]] = set()
        cell_sz = max(4, int(math.ceil(max_c_dist)))
        buckets: Dict[Tuple[int, int], List[Tuple[int, int]]] = {}
        for y, x in ep_coords:
            buckets.setdefault((y // cell_sz, x // cell_sz), []).append((y, x))
        for y0, x0 in ep_coords:
            by, bx = y0 // cell_sz, x0 // cell_sz
            for dy_b in (-1, 0, 1):
                for dx_b in (-1, 0, 1):
                    for y1, x1 in buckets.get((by + dy_b, bx + dx_b), ()):
                        if (y1, x1) <= (y0, x0):
                            continue
                        dist = math.hypot(y1 - y0, x1 - x0)
                        if dist < 1.2 or dist > max_c_dist:
                            continue
                        pts = rasterize_bresenham(x0, y0, x1, y1)
                        empty_cells = sum(1 for px, py in pts[1:-1] if not fg[py, px])
                        if 1 <= empty_cells <= max(1, pipeline.gap_bridge_px):
                            key = (y0, x0, y1, x1)
                            if key not in seen_pairs:
                                seen_pairs.add(key)
                                gap_count += 1
                                if gap_count <= max_issues_per_code:
                                    _add(
                                        "OPEN_GAP",
                                        "error",
                                        "Open Gap",
                                        f"Open {empty_cells}-px gap between End {_to_end(x0)}/Pick {_to_pick(y0)} and End {_to_end(x1)}/Pick {_to_pick(y1)}.",
                                        x0,
                                        y0,
                                        target_x=x1,
                                        target_y=y1,
                                        gap_px=empty_cells,
                                    )

    # 7. Parallel / separate lines closer than S empty pixels (R6 / T3)
    spacing_count = 0
    s_req = max(1, min(3, pipeline.min_spacing_px))
    fg_ys, fg_xs = np.nonzero(fg)
    if is_1px_mode and fg_ys.size > 0 and fg_ys.size <= 250000:
        hop_limit = 2 * s_req + 4
        close_candidates = np.zeros((h, w), dtype=bool)
        for d in range(1, s_req + 1):
            if d < h:
                if d == 1:
                    close_candidates[:-1, :] |= fg[:-1, :] & fg[1:, :]
                elif d == 2:
                    close_candidates[:-2, :] |= fg[:-2, :] & fg[2:, :] & (~fg[1:-1, :])
                elif d == 3:
                    close_candidates[:-3, :] |= fg[:-3, :] & fg[3:, :] & (~fg[1:-2, :]) & (~fg[2:-1, :])
            if d < w:
                if d == 1:
                    close_candidates[:, :-1] |= fg[:, :-1] & fg[:, 1:]
                elif d == 2:
                    close_candidates[:, :-2] |= fg[:, :-2] & fg[:, 2:] & (~fg[:, 1:-1])
                elif d == 3:
                    close_candidates[:, :-3] |= fg[:, :-3] & fg[:, 3:] & (~fg[:, 1:-2]) & (~fg[:, 2:-1])

        c_ys, c_xs = np.nonzero(close_candidates)
        reported_spacing_cells: Set[Tuple[int, int]] = set()
        for y, x in zip(c_ys.tolist(), c_xs.tolist()):
            if spacing_count >= max_issues_per_code:
                break
            if any(abs(y - ry) <= 3 and abs(x - rx) <= 3 for ry, rx in reported_spacing_cells):
                continue
            local_reach = _skeleton_within_hops(fg, y, x, max_hops=hop_limit)
            found_violation = False
            for d in range(1, s_req + 1):
                checks = []
                if y + d < h:
                    checks.append((y + d, x, all(not fg[y + k, x] for k in range(1, d))))
                if x + d < w:
                    checks.append((y, x + d, all(not fg[y, x + k] for k in range(1, d))))
                for ny, nx, gap_clear in checks:
                    if not fg[ny, nx]:
                        continue
                    if (ny, nx) not in local_reach and (d == 1 or gap_clear):
                        spacing_count += 1
                        reported_spacing_cells.add((y, x))
                        _add(
                            "TOO_CLOSE_LINES",
                            "warning",
                            "Touching / Close Lines",
                            f"Lines have only {d - 1} empty px between them (need >= {s_req} px).",
                            x,
                            y,
                            fixable=False,
                            empty_gap=d - 1,
                        )
                        found_violation = True
                        break
                if found_violation:
                    break

    # 8. Closed regions smaller than A px (R7)
    ground_u8 = (~fg).astype(np.uint8)
    n_reg, r_labels, r_stats, r_centroids = cv2.connectedComponentsWithStats(ground_u8, connectivity=fill_conn)
    border_labels: Set[int] = set()
    border_labels.update(np.unique(r_labels[0, :]).tolist())
    border_labels.update(np.unique(r_labels[-1, :]).tolist())
    border_labels.update(np.unique(r_labels[:, 0]).tolist())
    border_labels.update(np.unique(r_labels[:, -1]).tolist())
    border_labels.discard(0)

    closed_regions = 0
    small_reg_count = 0
    for r_id in range(1, n_reg):
        if r_id not in border_labels:
            closed_regions += 1
        area = int(r_stats[r_id, cv2.CC_STAT_AREA])
        if area >= pipeline.min_region_area:
            continue
        if r_id in border_labels and not calibration.seamless_repeat:
            continue
        small_reg_count += 1
        if small_reg_count <= max_issues_per_code:
            cx, cy = int(round(r_centroids[r_id][0])), int(round(r_centroids[r_id][1]))
            _add(
                "SMALL_REGION",
                "warning",
                "Tiny Region",
                f"Closed region has {area} px (< {pipeline.min_region_area} px; too small to weave).",
                min(w - 1, max(0, cx)),
                min(h - 1, max(0, cy)),
                area=area,
            )

    # Optional repeat checks when explicitly enabled
    broken_joins = find_broken_seam_joins(grid, calibration.repeat_type) if calibration.seamless_repeat else []
    for bj in broken_joins[:max_issues_per_code]:
        _add(
            "BROKEN_REPEAT_JOIN",
            "warning",
            "Repeat Seam",
            f"Broken {bj['edge'].replace('_', '→')} seam join at repeat edge.",
            bj["end"],
            bj["pick"],
        )

    cal_info = check_calibration_rules(calibration)
    if not calibration.size_locked and not cal_info["divides_evenly"]:
        _add(
            "HOOK_REPEAT_MISMATCH",
            "warning",
            "Loom Calibration",
            cal_info["hook_warning"] or "Repeat width does not divide evenly into hooks.",
            0,
            h - 1 if calibration.pick_origin == "bottom" else 0,
            fixable=False,
        )
    if calibration.body_repeat_picks is not None and not cal_info["border_body_synced"]:
        _add(
            "BORDER_BODY_SYNC",
            "warning",
            "Loom Calibration",
            cal_info["sync_warning"] or "Border picks not synced with Body repeat.",
            0,
            h - 1 if calibration.pick_origin == "bottom" else 0,
            fixable=False,
        )

    errors = sum(1 for i in issues if i.severity == "error")
    warnings = sum(1 for i in issues if i.severity == "warning")
    status = "errors" if errors > 0 else ("warnings" if warnings > 0 else "cad_ready")

    line_px = int(np.count_nonzero(fg))
    unique_vals = np.unique(grid)
    woven_w_in = round(w / calibration.epi, 3)
    woven_h_in = round(h / calibration.ppi, 3)

    return ValidationReport(
        status=status,
        error_count=errors,
        warning_count=warnings,
        issues=issues,
        summary={
            "ends": w,
            "picks": h,
            "color_count": int(unique_vals.size),
            "line_pixels": line_px,
            "active_pixels": line_px,
            "density_pct": round((line_px / max(1, w * h)) * 100.0, 2),
            "closed_regions": closed_regions,
            "open_ends": len(ep_coords),
            "woven_width_in": woven_w_in,
            "woven_height_in": woven_h_in,
            "woven_width_cm": round(woven_w_in * 2.54, 2),
            "woven_height_cm": round(woven_h_in * 2.54, 2),
            "thick_clusters": thick_count,
            "fill_leaks": leak_count,
            "orphans": orphan_count,
            "spurs": spur_count,
            "open_gaps": gap_count,
            "spacing_violations": spacing_count,
            "small_regions": small_reg_count,
            "broken_seam_joins": len(broken_joins),
            "calibration": cal_info,
        },
    )


def auto_fix_onepx_grid(
    grid: np.ndarray,
    calibration: OnePxCalibration,
    pipeline: PipelineConfig,
    target_code: Optional[str] = None,
) -> np.ndarray:
    """Fix all (or one specific category of) validation issues cleanly (V2)."""
    work = (np.asarray(grid) > 0)
    target_conn = 4 if pipeline.cad_fill_mode == "8-way" else pipeline.connectivity

    def _fix(code: str) -> bool:
        return target_code is None or target_code == code

    if _fix("THICK_CLUSTER") or _fix("FILL_LEAK") or _fix("NON_BINARY"):
        work = enforce_strict_1px(work, connectivity=target_conn)

    if _fix("SHORT_SPUR"):
        work = prune_spurs(work, max_spur_len=pipeline.max_spur_len)

    if _fix("ORPHAN_FRAGMENT"):
        work = remove_orphan_fragments(work, min_len=pipeline.min_fragment_len, connectivity=target_conn)

    if _fix("OPEN_GAP") or _fix("BROKEN_REPEAT_JOIN"):
        gap = max(2, pipeline.gap_bridge_px)
        work = bridge_endpoint_gaps(work, max_gap_px=gap, seamless=calibration.seamless_repeat)
        work = enforce_strict_1px(work, connectivity=target_conn)

    if _fix("TOO_CLOSE_LINES") and target_code == "TOO_CLOSE_LINES":
        work = separate_close_parallel_lines(work, min_spacing=pipeline.min_spacing_px)
        work = enforce_strict_1px(work, connectivity=target_conn)

    if _fix("SMALL_REGION"):
        # Fill tiny interior pinhole loops (< A px) then re-thin cleanly to 1-px stroke
        fill_conn = 8 if pipeline.cad_fill_mode == "8-way" else 4
        h, w = work.shape
        n_reg, r_labels, r_stats, _ = cv2.connectedComponentsWithStats((~work).astype(np.uint8), connectivity=fill_conn)
        filled_any = False
        for r_id in range(1, n_reg):
            area = int(r_stats[r_id, cv2.CC_STAT_AREA])
            if area >= pipeline.min_region_area:
                continue
            left = int(r_stats[r_id, cv2.CC_STAT_LEFT])
            top = int(r_stats[r_id, cv2.CC_STAT_TOP])
            rw = int(r_stats[r_id, cv2.CC_STAT_WIDTH])
            rh = int(r_stats[r_id, cv2.CC_STAT_HEIGHT])
            if left == 0 or top == 0 or (left + rw) >= w or (top + rh) >= h:
                continue
            work[r_labels == r_id] = True
            filled_any = True
        if filled_any:
            work = thin_mask_tiled(work, algorithm=pipeline.thin_algorithm)
            work = prune_spurs(work, max_spur_len=pipeline.max_spur_len)
        work = enforce_strict_1px(work, connectivity=target_conn)

    work = enforce_strict_1px(work, connectivity=target_conn)
    return np.where(work, np.uint8(1), np.uint8(0))


def render_closed_region_preview(grid: np.ndarray, cad_fill_mode: str = "4-way", max_dim: int = 1600) -> np.ndarray:
    """Color every closed ground region randomly so designers can verify leak-free regions (V3)."""
    h, w = grid.shape
    fg = grid > 0
    fill_conn = 8 if cad_fill_mode == "8-way" else 4
    n_reg, labels, stats, _ = cv2.connectedComponentsWithStats((~fg).astype(np.uint8), connectivity=fill_conn)

    # Identify exterior background component(s) touching image border -> keep clean ivory
    border_labels: Set[int] = set()
    border_labels.update(np.unique(labels[0, :]).tolist())
    border_labels.update(np.unique(labels[-1, :]).tolist())
    border_labels.update(np.unique(labels[:, 0]).tolist())
    border_labels.update(np.unique(labels[:, -1]).tolist())
    border_labels.discard(0)

    rng = np.random.default_rng(108)
    lut = np.zeros((max(2, n_reg), 3), dtype=np.uint8)
    for lbl in range(1, n_reg):
        if lbl in border_labels:
            lut[lbl] = (250, 249, 245)
        else:
            lut[lbl] = rng.integers(90, 240, size=3, dtype=np.uint8)

    rgb = lut[labels]
    rgb[fg] = (20, 24, 28)

    if max(h, w) > max_dim:
        scale = max_dim / max(h, w)
        rgb = cv2.resize(rgb, (max(1, int(round(w * scale))), max(1, int(round(h * scale)))), interpolation=cv2.INTER_NEAREST)
    return rgb


def _compute_single_issue_patch_fix(
    grid: np.ndarray,
    issue: Dict[str, Any],
    calibration: OnePxCalibration,
    pipeline: PipelineConfig,
) -> Dict[str, Any]:
    """Compute a targeted local fix patch + before/after preview without altering unrelated art (E2, E6)."""
    import base64
    from scipy.ndimage import distance_transform_edt

    h, w = grid.shape
    code = str(issue.get("code", ""))
    det = issue.get("details", {}) or {}
    x = int(det.get("x", max(0, int(issue.get("end", 1)) - 1)))
    y = int(det.get("y", max(0, (h - int(issue.get("pick", 1))) if calibration.pick_origin == "bottom" else (int(issue.get("pick", 1)) - 1))))
    x = max(0, min(w - 1, x))
    y = max(0, min(h - 1, y))

    rad = 10
    if code == "OPEN_GAP":
        tx = int(det.get("target_x", x))
        ty = int(det.get("target_y", y))
        x0, x1 = max(0, min(x, tx) - rad), min(w, max(x, tx) + rad + 1)
        y0, y1 = max(0, min(y, ty) - rad), min(h, max(y, ty) + rad + 1)
    else:
        x0, x1 = max(0, x - rad), min(w, x + rad + 1)
        y0, y1 = max(0, y - rad), min(h, y + rad + 1)

    lx, ly = x - x0, y - y0
    before = np.asarray(grid[y0:y1, x0:x1], dtype=np.uint8).copy()
    after_bool = before > 0
    ph, pw = before.shape
    description = "No automated change suggested."

    if code == "NON_BINARY":
        after_bool = np.where(before > 0, True, False)
        description = "Snap non-binary pixels sharply to 0 or 1."

    elif code == "THICK_CLUSTER":
        # Prefer deleting the extra pixel in this 2x2 clump that stays 8-simple locally
        padded = np.pad(after_bool.astype(np.uint8), 1, mode="constant", constant_values=0)
        removed = False
        for dy in (0, 1, -1):
            for dx in (0, 1, -1):
                py, px = ly + dy, lx + dx
                if 0 <= py < ph and 0 <= px < pw and padded[py + 1, px + 1] == 1:
                    win = padded[py : py + 3, px : px + 3]
                    if int(win.sum()) - 1 >= 2 and _n8_components_count(win) == 1:
                        after_bool[py, px] = False
                        removed = True
                        break
            if removed:
                break
        if not removed:
            after_bool = enforce_strict_1px(after_bool, connectivity=pipeline.connectivity)
        description = "Remove redundant pixel in 2×2 clump while keeping the line connected."

    elif code == "FILL_LEAK":
        # Fill orthogonal bridge adjacent to diagonal corner (lx, ly)
        placed = False
        for by, bx in ((ly, lx + 1), (ly + 1, lx), (ly - 1, lx), (ly, lx - 1)):
            if 0 <= by < ph and 0 <= bx < pw and not after_bool[by, bx]:
                after_bool[by, bx] = True
                placed = True
                break
        if placed:
            description = "Place 1-px orthogonal corner bridge so 8-way flood fill stays sealed."

    elif code == "ORPHAN_FRAGMENT":
        # Bridge to nearest separate component if <= 3 px away, else remove tiny dot
        n_c, lab = cv2.connectedComponents(after_bool.astype(np.uint8), connectivity=8)
        cid = int(lab[ly, lx])
        if cid > 0:
            comp_mask = lab == cid
            others = (lab > 0) & (lab != cid)
            bridged = False
            if np.any(others):
                cy_s, cx_s = np.nonzero(comp_mask)
                oy_s, ox_s = np.nonzero(others)
                best = None
                for ay, ax in zip(cy_s.tolist(), cx_s.tolist()):
                    for by_, bx_ in zip(oy_s.tolist(), ox_s.tolist()):
                        d = math.hypot(by_ - ay, bx_ - ax)
                        if d <= 3.5 and (best is None or d < best[0]):
                            best = (d, ax, ay, bx_, by_)
                if best is not None:
                    for bx_, by_ in rasterize_bresenham(best[1], best[2], best[3], best[4]):
                        after_bool[by_, bx_] = True
                    bridged = True
                    description = f"Join {int(np.count_nonzero(comp_mask))}-px fragment to nearby line."
            if not bridged:
                after_bool[comp_mask] = False
                description = f"Delete isolated {int(np.count_nonzero(comp_mask))}-px orphan dot."

    elif code == "SHORT_SPUR":
        # Trim the specific spur starting from endpoint (lx, ly) up to its junction
        deg_loc = _neighbor_degree(after_bool.astype(np.uint8))
        if after_bool[ly, lx]:
            branch: List[Tuple[int, int]] = [(ly, lx)]
            cy, cx = ly, lx
            neighbors8 = [(-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (-1, 1), (1, -1), (1, 1)]
            while len(branch) < max(2, pipeline.max_spur_len + 2):
                nxt = None
                for dy, dx in neighbors8:
                    ny, nx = cy + dy, cx + dx
                    if 0 <= ny < ph and 0 <= nx < pw and after_bool[ny, nx] and (ny, nx) not in branch:
                        nxt = (ny, nx)
                        break
                if nxt is None or deg_loc[nxt[0], nxt[1]] >= 3:
                    break
                branch.append(nxt)
                cy, cx = nxt
            for py, px in branch:
                after_bool[py, px] = False
            description = f"Trim {len(branch)}-px spur branch back to the main junction."

    elif code == "OPEN_GAP":
        if "target_x" in det and "target_y" in det:
            tx = max(0, min(pw - 1, int(det["target_x"]) - x0))
            ty = max(0, min(ph - 1, int(det["target_y"]) - y0))
            for bx, by in rasterize_bresenham(lx, ly, tx, ty):
                after_bool[by, bx] = True
            if pipeline.connectivity == 4:
                after_bool = enforce_strict_1px(after_bool, connectivity=4)
            description = "Draw 1-px Bresenham bridge closing open motif endpoints."
        else:
            after_bool = bridge_endpoint_gaps(after_bool, max_gap_px=max(2, pipeline.gap_bridge_px))
            description = "Bridge nearby open endpoints in this region."

    elif code == "TOO_CLOSE_LINES":
        after_bool = separate_close_parallel_lines(after_bool, min_spacing=pipeline.min_spacing_px)
        after_bool = enforce_strict_1px(after_bool, connectivity=pipeline.connectivity)
        description = "Shift touching/crowded segment by 1 px to keep separation clean."

    elif code == "SMALL_REGION":
        fill_conn = 8 if pipeline.cad_fill_mode == "8-way" else 4
        n_reg, r_lab, r_stats, _ = cv2.connectedComponentsWithStats((~after_bool).astype(np.uint8), connectivity=fill_conn)
        rid = int(r_lab[ly, lx])
        if rid > 0 and int(r_stats[rid, cv2.CC_STAT_AREA]) < pipeline.min_region_area:
            after_bool[r_lab == rid] = True
            after_bool = enforce_strict_1px(after_bool, connectivity=pipeline.connectivity)
            description = "Fill tiny un-weavable pinhole pocket cleanly into surrounding motif."

    after = np.where(after_bool, np.uint8(1), np.uint8(0))
    changed_pixels = int(np.count_nonzero(after != before))

    # E6 safety check: did any line pixel shift further than 1 px from original before_bool strokes?
    moved_max_px = 0.0
    moved_warning = None
    if np.any(before > 0) and np.any(after > 0):
        dt = distance_transform_edt(~(before > 0))
        moved_max_px = float(dt[after > 0].max()) if np.any(after > 0) else 0.0
        if moved_max_px > 1.5 and code not in ("OPEN_GAP", "FILL_LEAK", "ORPHAN_FRAGMENT"):
            moved_warning = f"Warning (E6): Suggested edit modifies pixels up to {moved_max_px:.1f} px from existing stroke."

    return {
        "issue_id": issue.get("issue_id", code),
        "code": code,
        "x0": x0,
        "y0": y0,
        "x1": x1,
        "y1": y1,
        "width": pw,
        "height": ph,
        "before_patch": before,
        "after_patch": after,
        "before_patch_b64": base64.b64encode(before.tobytes()).decode("ascii"),
        "after_patch_b64": base64.b64encode(after.tobytes()).decode("ascii"),
        "changed_pixels": changed_pixels,
        "moved_max_px": round(moved_max_px, 2),
        "moved_warning": moved_warning,
        "description": description,
    }


def preview_suggested_fix(
    grid: np.ndarray,
    issue: Dict[str, Any],
    calibration: OnePxCalibration,
    pipeline: PipelineConfig,
) -> Dict[str, Any]:
    """Return serializable before/after patch preview for Guided Fix panel (E2)."""
    res = _compute_single_issue_patch_fix(grid, issue, calibration, pipeline)
    return {k: v for k, v in res.items() if k not in ("before_patch", "after_patch")}


def apply_suggested_fix(
    grid: np.ndarray,
    issue: Dict[str, Any],
    calibration: OnePxCalibration,
    pipeline: PipelineConfig,
) -> Tuple[np.ndarray, Dict[str, Any]]:
    """Apply a single suggested fix onto `grid` and return updated grid + change summary (E2)."""
    res = _compute_single_issue_patch_fix(grid, issue, calibration, pipeline)
    out = np.where(np.asarray(grid) > 0, np.uint8(1), np.uint8(0))
    out[res["y0"] : res["y1"], res["x0"] : res["x1"]] = res["after_patch"]
    summary = {k: v for k, v in res.items() if k not in ("before_patch", "after_patch")}
    return out, summary


def preview_autofix_summary(
    grid: np.ndarray,
    calibration: OnePxCalibration,
    pipeline: PipelineConfig,
    target_code: Optional[str] = None,
) -> Dict[str, Any]:
    """Compute exact before/after counts & changed-pixel summary before applying batch Auto-Fix (E5)."""
    fixed = auto_fix_onepx_grid(grid, calibration, pipeline, target_code=target_code)
    orig = np.asarray(grid) > 0
    fx = fixed > 0
    added = int(np.count_nonzero(fx & (~orig)))
    removed = int(np.count_nonzero(orig & (~fx)))
    rep_before = validate_onepx_grid(grid, calibration, pipeline)
    rep_after = validate_onepx_grid(fixed, calibration, pipeline)
    return {
        "target_code": target_code or "ALL",
        "added_pixels": added,
        "removed_pixels": removed,
        "total_changed": added + removed,
        "issues_before": rep_before.error_count + rep_before.warning_count,
        "issues_after": rep_after.error_count + rep_after.warning_count,
        "errors_before": rep_before.error_count,
        "errors_after": rep_after.error_count,
    }


def validate_local_patch(
    grid: np.ndarray,
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    calibration: OnePxCalibration,
    pipeline: PipelineConfig,
    pad: int = 24,
) -> Dict[str, Any]:
    """Instant local re-check around a brush edit bounding box (milliseconds even at 6000x20000, E4)."""
    h, w = grid.shape
    cx0, cx1 = max(0, min(x0, x1) - pad), min(w, max(x0, x1) + pad + 1)
    cy0, cy1 = max(0, min(y0, y1) - pad), min(h, max(y0, y1) + pad + 1)
    sub = grid[cy0:cy1, cx0:cx1]
    sub_cal = OnePxCalibration.from_dict({
        **calibration.to_dict(),
        "target_ends": int(sub.shape[1]),
        "target_picks": int(sub.shape[0]),
        "end_bands": [],
        "pick_bands": [],
        "size_locked": True,
    })
    rep = validate_onepx_grid(sub, sub_cal, pipeline, max_issues_per_code=20)

    def _to_end_global(gx: int) -> int:
        return (w - gx) if getattr(calibration, "end_origin", "left") == "right" else (gx + 1)

    def _to_pick_global(gy: int) -> int:
        return (h - gy) if calibration.pick_origin == "bottom" else (gy + 1)

    mapped: List[Dict[str, Any]] = []
    for it in rep.issues:
        gx = cx0 + int(it.details.get("x", 0))
        gy = cy0 + int(it.details.get("y", 0))
        it_d = it.to_dict()
        it_d["end"] = _to_end_global(gx)
        it_d["pick"] = _to_pick_global(gy)
        it_d["details"]["x"] = gx
        it_d["details"]["y"] = gy
        if "target_x" in it_d["details"] and "target_y" in it_d["details"]:
            it_d["details"]["target_x"] += cx0
            it_d["details"]["target_y"] += cy0
        mapped.append(it_d)
    return {
        "bbox": [cx0, cy0, cx1, cy1],
        "issues": mapped,
        "error_count": sum(1 for i in mapped if i["severity"] == "error"),
        "warning_count": sum(1 for i in mapped if i["severity"] == "warning"),
    }
