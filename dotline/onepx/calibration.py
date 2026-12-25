"""Loom & Saree Calibration, Repeat Helpers, Woven Aspect Scaling, and Mirror Tools."""

from __future__ import annotations

import math
from typing import Any, Dict, List, Tuple

import cv2
import numpy as np

from dotline.onepx.models import OnePxCalibration


def compute_calibrated_grid_size(
    src_width: int,
    src_height: int,
    calibration: OnePxCalibration,
    auto_fit_height: bool = False,
) -> Tuple[int, int]:
    """Return exact `(ends, picks)` to resize artwork BEFORE thinning (L2 & L3)."""
    ends = max(8, int(calibration.target_ends))
    if auto_fit_height and src_width > 0 and src_height > 0:
        if calibration.aspect_correction:
            # Pre-scale vertically by PPI / EPI so woven cloth matches source proportions
            picks = max(8, int(round(ends * (src_height / src_width) * (calibration.ppi / calibration.epi))))
        else:
            picks = max(8, int(round(ends * (src_height / src_width))))
    else:
        picks = max(8, int(calibration.target_picks))
    return ends, picks


def prescale_image_for_loom(
    rgb: np.ndarray,
    calibration: OnePxCalibration,
    auto_fit_height: bool = False,
) -> np.ndarray:
    """Resize raw RGB input ONLY if target `ends × picks` differs from source `W × H` (S1, S3).

    By default (`size_locked=True`), uploaded W×H equals target `ends × picks`,
    so the exact source pixel array is returned untouched without any resizing,
    padding, cropping, or aspect distortion.
    """
    src_h, src_w = rgb.shape[:2]
    ends, picks = compute_calibrated_grid_size(src_w, src_h, calibration, auto_fit_height=auto_fit_height)
    if src_w == ends and src_h == picks:
        return rgb.copy()

    if calibration.aspect_correction and not auto_fit_height:
        desired_h = max(1.0, (src_h / max(1, src_w)) * ends * (calibration.ppi / calibration.epi))
        scale = min(1.0, picks / desired_h) if desired_h > picks else 1.0
        fit_w = max(4, min(ends, int(round(ends * scale))))
        fit_h = max(4, min(picks, int(round(desired_h * scale))))
        interp = cv2.INTER_AREA if (fit_w < src_w or fit_h < src_h) else cv2.INTER_LANCZOS4
        scaled = cv2.resize(rgb, (fit_w, fit_h), interpolation=interp)
        if fit_w == ends and fit_h == picks:
            return scaled
        border_vals = np.concatenate([rgb[0, :], rgb[-1, :], rgb[:, 0], rgb[:, -1]], axis=0)
        bg = np.median(border_vals, axis=0).astype(np.uint8)
        canvas = np.empty((picks, ends, 3), dtype=np.uint8)
        canvas[:, :] = bg
        y0 = (picks - fit_h) // 2
        x0 = (ends - fit_w) // 2
        canvas[y0 : y0 + fit_h, x0 : x0 + fit_w] = scaled
        return canvas

    interp = cv2.INTER_AREA if (ends < src_w or picks < src_h) else cv2.INTER_LANCZOS4
    return cv2.resize(rgb, (ends, picks), interpolation=interp)


def _divisors(n: int) -> List[int]:
    divs: List[int] = []
    for k in range(1, int(math.isqrt(n)) + 1):
        if n % k == 0:
            divs.append(k)
            if k != n // k:
                divs.append(n // k)
    return sorted(divs)


def check_saree_bands_and_hooks(calibration: OnePxCalibration) -> Dict[str, Any]:
    """Validate that end bands sum to W and match total hooks, plus pick band & repeat checks (N6)."""
    ends = int(calibration.target_ends)
    picks = int(calibration.target_picks)
    hooks = int(calibration.total_hooks)
    end_bands = list(calibration.end_bands or [])
    pick_bands = list(calibration.pick_bands or [])

    end_band_sum = sum(max(0, int(b.get("end", 0)) - int(b.get("start", 1)) + 1) for b in end_bands)
    pick_band_sum = sum(max(0, int(b.get("end", 0)) - int(b.get("start", 1)) + 1) for b in pick_bands)
    end_bands_match_w = (len(end_bands) == 0) or (end_band_sum == ends)
    bands_match_hooks = (hooks == ends) or (hooks % max(1, ends) == 0) or (end_band_sum == hooks)

    warnings: List[str] = []
    if end_bands and end_band_sum != ends:
        warnings.append(f"End bands sum to {end_band_sum} ends, which does not match design width W = {ends} ends.")
    if end_bands and end_band_sum != hooks and hooks % max(1, ends) != 0:
        warnings.append(f"Band width ({end_band_sum} ends) does not match or divide evenly into {hooks} hooks.")
    if pick_bands and pick_band_sum != picks:
        warnings.append(f"Pick bands sum to {pick_band_sum} picks, which differs from H = {picks} picks.")

    # Check border pick height vs body pick height divisibility if both bands exist
    border_h = next((int(b["end"]) - int(b["start"]) + 1 for b in pick_bands if "pallu" in str(b.get("name", "")).lower()), None)
    body_h = next((int(b["end"]) - int(b["start"]) + 1 for b in pick_bands if str(b.get("name", "")).lower() == "body"), None)
    border_divides_body = True
    if border_h and body_h:
        if calibration.body_repeat_picks:
            border_divides_body = (body_h % max(1, calibration.body_repeat_picks) == 0) or (calibration.body_repeat_picks % max(1, border_h) == 0)
        elif calibration.repeat_picks:
            border_divides_body = (body_h % max(1, calibration.repeat_picks) == 0)
        if not border_divides_body:
            warnings.append("Border/repeat height does not divide evenly into Body repeat height.")

    return {
        "end_band_sum": end_band_sum,
        "pick_band_sum": pick_band_sum,
        "end_bands_match_w": end_bands_match_w,
        "bands_match_hooks": bands_match_hooks,
        "border_divides_body": border_divides_body,
        "band_warnings": warnings,
    }


def check_calibration_rules(calibration: OnePxCalibration) -> Dict[str, Any]:
    """Check hook repeat divisibility and Border–Body pick sync (L4) + Saree bands (N6)."""
    hooks = calibration.effective_section_hooks
    ends = calibration.target_ends
    picks = calibration.target_picks

    divides_evenly = (hooks % ends) == 0
    suggestions: List[int] = []
    if not divides_evenly:
        divs = [d for d in _divisors(hooks) if d >= 16]
        divs.sort(key=lambda d: (abs(d - ends), d))
        suggestions = divs[:4]

    border_body_synced = True
    body_picks = calibration.body_repeat_picks
    sync_warning = None
    if body_repeat := body_picks:
        if picks >= body_repeat:
            border_body_synced = (picks % body_repeat) == 0
        else:
            border_body_synced = (body_repeat % picks) == 0
        if not border_body_synced:
            sync_warning = (
                f"Section repeat ({picks} picks) is not equal to or a whole multiple of "
                f"Body repeat ({body_repeat} picks)."
            )

    hook_warning = None
    if not divides_evenly:
        sug_str = ", ".join(str(s) for s in suggestions) if suggestions else "N/A"
        hook_warning = (
            f"Repeat width ({ends} ends) does not divide evenly into section hooks "
            f"({hooks}). Nearest valid widths: {sug_str}."
        )

    band_info = check_saree_bands_and_hooks(calibration)
    return {
        "section_hooks": hooks,
        "repeat_count": round(hooks / ends, 3),
        "divides_evenly": divides_evenly,
        "nearest_valid_ends": suggestions,
        "hook_warning": hook_warning,
        "border_body_synced": border_body_synced,
        "sync_warning": sync_warning,
        "cloth_aspect_ratio": round(calibration.aspect_ratio, 3),
        **band_info,
    }


def apply_mirror_symmetry(grid: np.ndarray, mirror_mode: str = "none") -> np.ndarray:
    """Mirror half or quarter onto the full grid with an exact 1-px centerline (L6).

    For odd widths/heights, the middle column/row is shared cleanly (single 1-px center).
    For even widths/heights, the left half reflects cleanly onto the right half without
    inserting an unintended double column/row beyond the mirror axis.
    """
    if mirror_mode == "none":
        return grid.copy()

    out = grid.copy()
    h, w = out.shape

    if mirror_mode in ("h", "quad"):
        half_w = (w + 1) // 2
        left = out[:, :half_w]
        if w % 2 == 1:
            right = np.fliplr(left[:, :-1])
        else:
            right = np.fliplr(left)
        out[:, half_w:] = right

    if mirror_mode in ("v", "quad"):
        half_h = (h + 1) // 2
        top = out[:half_h, :]
        if h % 2 == 1:
            bottom = np.flipud(top[:-1, :])
        else:
            bottom = np.flipud(top)
        out[half_h:, :] = bottom

    return out


def build_repeat_tile_block(
    grid: np.ndarray,
    repeat_type: str = "straight",
    cols: int = 3,
    rows: int = 3,
) -> np.ndarray:
    """Build a `(rows * H, cols * W)` repeat block for Straight, Half-Drop, Brick, or Mirror."""
    h, w = grid.shape
    out = np.zeros((h * rows, w * cols), dtype=np.uint8)

    for r in range(rows):
        for c in range(cols):
            tile = grid
            if repeat_type == "mirror":
                if c % 2 == 1:
                    tile = np.fliplr(tile)
                if r % 2 == 1:
                    tile = np.flipud(tile)
            elif repeat_type == "half_drop":
                shift_y = (h // 2) if (c % 2 == 1) else 0
                if shift_y:
                    tile = np.roll(tile, shift_y, axis=0)
            elif repeat_type == "brick_3":
                shift_x = ((r % 3) * w) // 3
                if shift_x:
                    tile = np.roll(tile, shift_x, axis=1)
            elif repeat_type == "brick_4":
                shift_x = ((r % 4) * w) // 4
                if shift_x:
                    tile = np.roll(tile, shift_x, axis=1)

            y0, x0 = r * h, c * w
            out[y0 : y0 + h, x0 : x0 + w] = tile

    return out


def find_broken_seam_joins(grid: np.ndarray, repeat_type: str = "straight") -> List[Dict[str, Any]]:
    """Detect foreground endpoints terminating at tile boundaries without joining across wrap edges (L5)."""
    h, w = grid.shape
    fg = grid > 0
    broken: List[Dict[str, Any]] = []

    if repeat_type == "mirror" or h < 2 or w < 2:
        return broken

    # Build a 3x3 tiled block and check wrapped 8-neighbor degree of the center tile's edge pixels:
    # A pixel touching an edge is only a broken join if it terminates as an open endpoint (deg == 1)
    # or isolated pixel (deg == 0) in the wrapped neighborhood without crossing the seam.
    tiled = build_repeat_tile_block(grid, repeat_type=repeat_type, cols=3, rows=3) > 0
    y_shift = (h // 2) if repeat_type == "half_drop" else 0
    x_shift = (w // 3) if repeat_type == "brick_3" else ((w // 4) if repeat_type == "brick_4" else 0)

    def _wrapped_deg(cy: int, cx: int) -> int:
        ty, tx = h + cy, w + cx
        win = tiled[ty - 1 : ty + 2, tx - 1 : tx + 2]
        return int(np.count_nonzero(win)) - 1

    # Right edge (x = w - 1)
    for y in range(h):
        if fg[y, w - 1]:
            ly = (y + y_shift) % h
            has_cross = any(fg[(ly + dy) % h, 0] for dy in (-1, 0, 1))
            if not has_cross and _wrapped_deg(y, w - 1) <= 1:
                broken.append({"edge": "right_left", "end": w - 1, "pick": y, "target_end": 0, "target_pick": ly})

    # Left edge (x = 0)
    for y in range(h):
        if fg[y, 0]:
            ry = (y - y_shift) % h
            has_cross = any(fg[(ry + dy) % h, w - 1] for dy in (-1, 0, 1))
            if not has_cross and _wrapped_deg(y, 0) <= 1:
                broken.append({"edge": "left_right", "end": 0, "pick": y, "target_end": w - 1, "target_pick": ry})

    # Bottom edge (y = h - 1)
    for x in range(w):
        if fg[h - 1, x]:
            tx = (x + x_shift) % w
            has_cross = any(fg[0, (tx + dx) % w] for dx in (-1, 0, 1))
            if not has_cross and _wrapped_deg(h - 1, x) <= 1:
                broken.append({"edge": "bottom_top", "end": x, "pick": h - 1, "target_end": tx, "target_pick": 0})

    # Top edge (y = 0)
    for x in range(w):
        if fg[0, x]:
            bx = (x - x_shift) % w
            has_cross = any(fg[h - 1, (bx + dx) % w] for dx in (-1, 0, 1))
            if not has_cross and _wrapped_deg(0, x) <= 1:
                broken.append({"edge": "top_bottom", "end": x, "pick": 0, "target_end": bx, "target_pick": h - 1})

    return broken


def render_woven_aspect_image(
    grid: np.ndarray,
    epi: float,
    ppi: float,
    max_dim: int = 2400,
) -> np.ndarray:
    """Stretch binary grid `(picks, ends)` by `EPI / PPI` vertically using crisp NEAREST pixels."""
    h, w = grid.shape
    aspect = max(0.1, float(epi) / max(1.0, float(ppi)))
    out_w = w
    out_h = max(1, int(round(h * aspect)))
    scale = min(1.0, max_dim / max(out_w, out_h))
    if scale < 1.0:
        out_w = max(1, int(round(out_w * scale)))
        out_h = max(1, int(round(out_h * scale)))
    rgb = np.where(grid[:, :, None] > 0, np.uint8(24), np.uint8(255))
    rgb = np.repeat(rgb, 3, axis=2)
    return cv2.resize(rgb, (out_w, out_h), interpolation=cv2.INTER_NEAREST)
