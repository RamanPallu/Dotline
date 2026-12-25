"""Manual pixel editing kernels for 1-Px Line Studio (E2-E3, T8)."""

from __future__ import annotations

import math
from typing import Any, Dict, List, Tuple

import numpy as np

from dotline.engine.geometry import rasterize_bresenham
from dotline.engine.punch_card import convert_outline_to_silhouette_cuts
from dotline.onepx.calibration import apply_mirror_symmetry
from dotline.onepx.pipeline import bridge_endpoint_gaps, enforce_strict_1px, thin_mask_tiled


def _paint_with_mirror(grid: np.ndarray, pts: List[Tuple[int, int]], val: int, mirror_mode: str = "none") -> None:
    h, w = grid.shape
    v = np.uint8(1 if val > 0 else 0)
    for x, y in pts:
        if 0 <= x < w and 0 <= y < h:
            grid[y, x] = v
            if mirror_mode in ("h", "quad"):
                grid[y, w - 1 - x] = v
            if mirror_mode in ("v", "quad"):
                grid[h - 1 - y, x] = v
            if mirror_mode == "quad":
                grid[h - 1 - y, w - 1 - x] = v


def draw_bezier_1px(
    p0: Tuple[int, int],
    p1: Tuple[int, int],
    p2: Tuple[int, int],
    p3: Tuple[int, int],
    connectivity: int = 8,
) -> List[Tuple[int, int]]:
    """Sample a cubic Bezier curve and rasterize without anti-aliasing via Bresenham."""
    span = math.hypot(p3[0] - p0[0], p3[1] - p0[1]) + math.hypot(p1[0] - p0[0], p1[1] - p0[1])
    steps = max(16, min(256, int(math.ceil(span * 1.5))))
    pts: List[Tuple[int, int]] = []
    prev = p0
    for i in range(1, steps + 1):
        t = i / steps
        mt = 1.0 - t
        x = int(round(mt**3 * p0[0] + 3 * mt**2 * t * p1[0] + 3 * mt * t**2 * p2[0] + t**3 * p3[0]))
        y = int(round(mt**3 * p0[1] + 3 * mt**2 * t * p1[1] + 3 * mt * t**2 * p2[1] + t**3 * p3[1]))
        pts.extend(rasterize_bresenham(prev[0], prev[1], x, y))
        prev = (x, y)

    if connectivity == 4:
        # Insert orthogonal bridge when diagonal jump occurs
        pts4: List[Tuple[int, int]] = []
        for idx, pt in enumerate(pts):
            if idx > 0:
                px, py = pts[idx - 1]
                if abs(pt[0] - px) == 1 and abs(pt[1] - py) == 1:
                    pts4.append((pt[0], py))
            pts4.append(pt)
        return pts4
    return pts


def draw_ellipse_1px(cx: int, cy: int, rx: int, ry: int, connectivity: int = 8) -> List[Tuple[int, int]]:
    """AA-free midpoint/dense Bresenham ellipse."""
    rx = max(1, abs(rx))
    ry = max(1, abs(ry))
    steps = max(32, int(round(2 * math.pi * max(rx, ry) * 2.5)))
    pts: List[Tuple[int, int]] = []
    prev = None
    for i in range(steps + 1):
        th = (2.0 * math.pi * i) / steps
        px = int(round(cx + rx * math.cos(th)))
        py = int(round(cy + ry * math.sin(th)))
        if prev is not None:
            pts.extend(rasterize_bresenham(prev[0], prev[1], px, py))
        prev = (px, py)
    if connectivity == 4:
        pts4: List[Tuple[int, int]] = []
        for i, pt in enumerate(pts):
            if i > 0:
                px, py = pts[i - 1]
                if abs(pt[0] - px) == 1 and abs(pt[1] - py) == 1:
                    pts4.append((pt[0], py))
            pts4.append(pt)
        return pts4
    return pts


def apply_smart_thin_brush(
    grid: np.ndarray,
    points: List[Tuple[int, int]],
    radius: int = 6,
    connectivity: int = 8,
) -> np.ndarray:
    """Thin only the brushed region cleanly to strict 1-px lines (E2)."""
    if not points:
        return grid
    h, w = grid.shape
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    pad = max(2, radius + 2)
    x0 = max(0, min(xs) - pad)
    x1 = min(w, max(xs) + pad + 1)
    y0 = max(0, min(ys) - pad)
    y1 = min(h, max(ys) + pad + 1)

    out = grid.copy()
    sub = out[y0:y1, x0:x1] > 0
    if not np.any(sub):
        return out
    thinned = thin_mask_tiled(sub, algorithm="zhang_suen")
    thinned = enforce_strict_1px(thinned, connectivity=connectivity)
    out[y0:y1, x0:x1] = np.where(thinned, np.uint8(1), np.uint8(0))
    return out


def cad_flood_fill_test(
    grid: np.ndarray,
    seed_end: int,
    seed_pick: int,
    cad_fill_mode: str = "4-way",
) -> Dict[str, Any]:
    """Simulate a Jacquard CAD flood-fill from `(seed_end, seed_pick)` to test for leaks (T8)."""
    h, w = grid.shape
    if not (0 <= seed_end < w and 0 <= seed_pick < h):
        raise ValueError("Seed coordinate outside grid bounds.")
    if grid[seed_pick, seed_end] != 0:
        return {"filled_pixels": 0, "leaked_to_border": False, "mask": np.zeros((h, w), dtype=np.uint8)}

    offsets = [(-1, 0), (1, 0), (0, -1), (0, 1)]
    if cad_fill_mode == "8-way":
        offsets.extend([(-1, -1), (-1, 1), (1, -1), (1, 1)])

    mask = np.zeros((h, w), dtype=np.uint8)
    stack = [(seed_pick, seed_end)]
    mask[seed_pick, seed_end] = 1
    leaked = False
    count = 0

    while stack:
        y, x = stack.pop()
        count += 1
        if y == 0 or y == h - 1 or x == 0 or x == w - 1:
            leaked = True
        for dy, dx in offsets:
            ny, nx = y + dy, x + dx
            if 0 <= ny < h and 0 <= nx < w and grid[ny, nx] == 0 and mask[ny, nx] == 0:
                mask[ny, nx] = 1
                stack.append((ny, nx))

    return {
        "filled_pixels": count,
        "leaked_to_border": leaked,
        "cad_fill_mode": cad_fill_mode,
        "mask": mask,
    }


def cad_flood_fill_apply(
    grid: np.ndarray,
    seed_x: int,
    seed_y: int,
    target_val: int = 1,
    cad_fill_mode: str = "4-way",
    mirror_mode: str = "none",
) -> np.ndarray:
    """Flood-fill one closed region (and mirror twins if active) with `0` or `1`."""
    out = np.where(np.asarray(grid) > 0, np.uint8(1), np.uint8(0)).copy()
    h, w = out.shape
    new_v = np.uint8(1 if int(target_val) > 0 else 0)
    seeds: List[Tuple[int, int]] = [(int(seed_x), int(seed_y))]
    if mirror_mode in ("h", "quad"):
        seeds.append((w - 1 - int(seed_x), int(seed_y)))
    if mirror_mode in ("v", "quad"):
        seeds.append((int(seed_x), h - 1 - int(seed_y)))
    if mirror_mode == "quad":
        seeds.append((w - 1 - int(seed_x), h - 1 - int(seed_y)))

    offsets = [(-1, 0), (1, 0), (0, -1), (0, 1)]
    if cad_fill_mode == "8-way":
        offsets.extend([(-1, -1), (-1, 1), (1, -1), (1, 1)])

    for sx, sy in seeds:
        if not (0 <= sx < w and 0 <= sy < h):
            continue
        old_v = out[sy, sx]
        if old_v == new_v:
            continue
        stack = [(sy, sx)]
        out[sy, sx] = new_v
        while stack:
            y, x = stack.pop()
            for dy, dx in offsets:
                ny, nx = y + dy, x + dx
                if 0 <= ny < h and 0 <= nx < w and out[ny, nx] == old_v:
                    out[ny, nx] = new_v
                    stack.append((ny, nx))
    return out


def transform_selection(
    grid: np.ndarray,
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    op: str,
    dx: int = 0,
    dy: int = 0,
) -> np.ndarray:
    """Move, flip, or rotate (90° increments only, zero resampling!) a rectangular selection (E2)."""
    h, w = grid.shape
    sx0, sx1 = max(0, min(x0, x1)), min(w, max(x0, x1) + 1)
    sy0, sy1 = max(0, min(y0, y1)), min(h, max(y0, y1) + 1)
    if sx1 <= sx0 or sy1 <= sy0:
        return grid

    out = grid.copy()
    patch = out[sy0:sy1, sx0:sx1].copy()
    out[sy0:sy1, sx0:sx1] = 0

    if op == "flip_h":
        patch = np.fliplr(patch)
    elif op == "flip_v":
        patch = np.flipud(patch)
    elif op == "rot90":
        patch = np.rot90(patch, -1)
    elif op == "rot270":
        patch = np.rot90(patch, 1)
    elif op == "rot180":
        patch = np.rot90(patch, 2)

    ph, pw = patch.shape
    tx0 = sx0 + (dx if op == "move" else 0)
    ty0 = sy0 + (dy if op == "move" else 0)

    # Clip cleanly inside target bounds
    px_start = max(0, -tx0)
    py_start = max(0, -ty0)
    gx_start = max(0, tx0)
    gy_start = max(0, ty0)
    copy_w = min(pw - px_start, w - gx_start)
    copy_h = min(ph - py_start, h - gy_start)
    if copy_w > 0 and copy_h > 0:
        out[gy_start : gy_start + copy_h, gx_start : gx_start + copy_w] |= patch[
            py_start : py_start + copy_h, px_start : px_start + copy_w
        ]
    return out


def _snap_patch_to_1px(
    grid: np.ndarray,
    pts: List[Tuple[int, int]],
    connectivity: int = 8,
    pad: int = 6,
) -> np.ndarray:
    """Thin newly drawn stroke locally, bridge <=2px ends, and enforce strict 1-px (E3 Snap-to-1px)."""
    if not pts:
        return grid
    h, w = grid.shape
    xs = [int(p[0]) for p in pts]
    ys = [int(p[1]) for p in pts]
    x0, x1 = max(0, min(xs) - pad), min(w, max(xs) + pad + 1)
    y0, y1 = max(0, min(ys) - pad), min(h, max(ys) + pad + 1)
    sub = (grid[y0:y1, x0:x1] > 0)
    if not np.any(sub):
        return grid
    sub = thin_mask_tiled(sub, algorithm="zhang_suen")
    sub = bridge_endpoint_gaps(sub, max_gap_px=2, seamless=False)
    sub = enforce_strict_1px(sub, connectivity=connectivity)
    out = grid.copy()
    out[y0:y1, x0:x1] = np.where(sub, np.uint8(1), np.uint8(0))
    return out


def apply_manual_tool_action(
    grid: np.ndarray,
    action: Dict[str, Any],
    connectivity: int = 8,
    mirror_mode: str = "none",
) -> np.ndarray:
    """Apply a manual drawing/editing action onto `grid` deterministically."""
    tool = action.get("tool", "pencil")
    snap_1px = bool(action.get("snap_to_1px", False))
    eff_mirror = str(action.get("mirror_mode", mirror_mode or "none"))
    val = 0 if int(action.get("value", 1)) == 0 else 1
    out = grid.copy()

    if tool == "pencil":
        pts = [(int(p[0]), int(p[1])) for p in action.get("points", [])]
        if len(pts) >= 2:
            full: List[Tuple[int, int]] = []
            for i in range(len(pts) - 1):
                full.extend(rasterize_bresenham(pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1]))
            pts = full
        _paint_with_mirror(out, pts, val, mirror_mode=eff_mirror)
        if snap_1px and val == 1 and pts:
            out = _snap_patch_to_1px(out, pts, connectivity=connectivity)
        return out

    if tool == "eraser":
        pts = [(int(p[0]), int(p[1])) for p in action.get("points", [])]
        if len(pts) >= 2:
            full = []
            for i in range(len(pts) - 1):
                full.extend(rasterize_bresenham(pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1]))
            pts = full
        _paint_with_mirror(out, pts, 0, mirror_mode=eff_mirror)
        return out

    if tool == "line":
        x0, y0 = int(action["x0"]), int(action["y0"])
        x1, y1 = int(action["x1"]), int(action["y1"])
        pts = rasterize_bresenham(x0, y0, x1, y1)
        if connectivity == 4:
            pts = draw_bezier_1px((x0, y0), (x0, y0), (x1, y1), (x1, y1), connectivity=4)
        _paint_with_mirror(out, pts, val, mirror_mode=eff_mirror)
        if snap_1px and val == 1 and pts:
            out = _snap_patch_to_1px(out, pts, connectivity=connectivity)
        return out

    if tool == "bridge":
        x0, y0 = int(action["x0"]), int(action["y0"])
        x1, y1 = int(action["x1"]), int(action["y1"])
        pts = rasterize_bresenham(x0, y0, x1, y1)
        _paint_with_mirror(out, pts, 1, mirror_mode=eff_mirror)
        if connectivity == 4:
            out = np.where(enforce_strict_1px(out > 0, connectivity=4), np.uint8(1), np.uint8(0))
        return out

    if tool == "bezier":
        pts = draw_bezier_1px(
            (int(action["x0"]), int(action["y0"])),
            (int(action["cx1"]), int(action["cy1"])),
            (int(action["cx2"]), int(action["cy2"])),
            (int(action["x1"]), int(action["y1"])),
            connectivity=connectivity,
        )
        _paint_with_mirror(out, pts, val, mirror_mode=eff_mirror)
        return out

    if tool == "fill":
        return cad_flood_fill_apply(
            out,
            seed_x=int(action["x"]),
            seed_y=int(action["y"]),
            target_val=val,
            cad_fill_mode=str(action.get("cad_fill_mode", "8-way" if connectivity == 4 else "4-way")),
            mirror_mode=eff_mirror,
        )

    if tool == "silhouette_cuts":
        return convert_outline_to_silhouette_cuts(
            out > 0,
            fill_val=1,
            cut_width=max(1, min(3, int(action.get("cut_width", 1)))),
        )

    if tool == "ellipse":
        pts = draw_ellipse_1px(
            int(action["cx"]), int(action["cy"]),
            int(action["rx"]), int(action["ry"]),
            connectivity=connectivity,
        )
        _paint_with_mirror(out, pts, val, mirror_mode=eff_mirror)
        return out

    if tool == "smart_thin":
        pts = [(int(p[0]), int(p[1])) for p in action.get("points", [])]
        return apply_smart_thin_brush(out, pts, radius=int(action.get("radius", 6)), connectivity=connectivity)

    if tool == "selection":
        return transform_selection(
            out,
            int(action["x0"]), int(action["y0"]),
            int(action["x1"]), int(action["y1"]),
            op=str(action.get("op", "move")),
            dx=int(action.get("dx", 0)),
            dy=int(action.get("dy", 0)),
        )

    if tool == "apply_mirror":
        return apply_mirror_symmetry(out, mirror_mode=eff_mirror)

    return out
