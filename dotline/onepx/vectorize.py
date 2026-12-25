"""Vector tracing (contour/skeleton -> Douglas-Peucker -> spline -> AA-free Bresenham)."""

from __future__ import annotations

import math
from typing import List, Tuple

import cv2
import numpy as np

from dotline.engine.geometry import rasterize_bresenham
from dotline.engine.line_cleaner import _neighbor_degree

PointF = Tuple[float, float]


def douglas_peucker(pts: List[PointF], tolerance: float) -> List[PointF]:
    """Simplify polyline with deterministic Douglas-Peucker tolerance."""
    if len(pts) <= 2 or tolerance <= 0.0:
        return list(pts)

    x1, y1 = pts[0]
    x2, y2 = pts[-1]
    dx, dy = x2 - x1, y2 - y1
    denom = math.hypot(dx, dy)

    max_dist = -1.0
    max_idx = 0
    for i in range(1, len(pts) - 1):
        px, py = pts[i]
        if denom < 1e-9:
            d = math.hypot(px - x1, py - y1)
        else:
            d = abs(dy * px - dx * py + x2 * y1 - y2 * x1) / denom
        if d > max_dist:
            max_dist = d
            max_idx = i

    if max_dist > tolerance:
        left = douglas_peucker(pts[: max_idx + 1], tolerance)
        right = douglas_peucker(pts[max_idx:], tolerance)
        return left[:-1] + right
    return [pts[0], pts[-1]]


def catmull_rom_smooth(pts: List[PointF], strength: float = 0.35, closed: bool = False) -> List[PointF]:
    """Subdivide simplified polyline into smooth spline samples while pinning sharp corners."""
    if len(pts) < 3 or strength <= 0.02:
        return list(pts)

    alpha = float(np.clip(strength, 0.0, 1.0))
    out: List[PointF] = []
    n = len(pts)
    seg_count = n if closed else n - 1

    for i in range(seg_count):
        p1 = pts[i]
        p2 = pts[(i + 1) % n]
        p0 = pts[(i - 1) % n] if closed else (pts[i - 1] if i > 0 else p1)
        p3 = pts[(i + 2) % n] if closed else (pts[i + 2] if i + 2 < n else p2)

        seg_len = math.hypot(p2[0] - p1[0], p2[1] - p1[1])
        if seg_len < 1.8:
            if not out or out[-1] != p1:
                out.append(p1)
            continue

        steps = max(3, min(48, int(math.ceil(seg_len * 1.4))))
        for s in range(steps):
            t = s / steps
            t2 = t * t
            t3 = t2 * t
            # Catmull-Rom blended with linear interpolation by `alpha`
            cr_x = 0.5 * (
                (2 * p1[0])
                + (-p0[0] + p2[0]) * t
                + (2 * p0[0] - 5 * p1[0] + 4 * p2[0] - p3[0]) * t2
                + (-p0[0] + 3 * p1[0] - 3 * p2[0] + p3[0]) * t3
            )
            cr_y = 0.5 * (
                (2 * p1[1])
                + (-p0[1] + p2[1]) * t
                + (2 * p0[1] - 5 * p1[1] + 4 * p2[1] - p3[1]) * t2
                + (-p0[1] + 3 * p1[1] - 3 * p2[1] + p3[1]) * t3
            )
            lx = p1[0] + (p2[0] - p1[0]) * t
            ly = p1[1] + (p2[1] - p1[1]) * t
            out.append((lx * (1.0 - alpha) + cr_x * alpha, ly * (1.0 - alpha) + cr_y * alpha))

    out.append(pts[0] if closed else pts[-1])
    return out


def trace_binary_paths(mask: np.ndarray, mode: str = "centerline") -> List[Tuple[List[PointF], bool]]:
    """Trace either filled boundaries (`outline`) or thinned chains (`centerline`) into polylines."""
    if mode == "outline":
        contours, _ = cv2.findContours((mask > 0).astype(np.uint8), cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
        paths: List[Tuple[List[PointF], bool]] = []
        for cnt in contours:
            if len(cnt) < 2:
                continue
            pts = [(float(p[0][0]), float(p[0][1])) for p in cnt]
            if pts[0] != pts[-1]:
                pts.append(pts[0])
            paths.append((pts, True))
        return paths

    # Trace 1-px skeleton chains cleanly between endpoints & junctions
    skel = (mask > 0).astype(np.uint8)
    h, w = skel.shape
    deg = _neighbor_degree(skel)
    junctions = (skel == 1) & (deg >= 3)
    simple = (skel == 1) & (~junctions)
    neighbors = [(-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (-1, 1), (1, -1), (1, 1)]
    visited = np.zeros((h, w), dtype=bool)
    chains: List[Tuple[List[PointF], bool]] = []

    s_deg = _neighbor_degree(simple.astype(np.uint8))
    ep_ys, ep_xs = np.nonzero(simple & (s_deg <= 1))
    loop_ys, loop_xs = np.nonzero(simple & (s_deg >= 2))
    seeds = list(zip(ep_ys.tolist(), ep_xs.tolist())) + list(zip(loop_ys.tolist(), loop_xs.tolist()))

    for sy, sx in seeds:
        if visited[sy, sx]:
            continue
        pts: List[PointF] = []
        cy, cx = sy, sx
        while True:
            visited[cy, cx] = True
            pts.append((float(cx), float(cy)))
            nxt = None
            for dy, dx in neighbors:
                ny, nx = cy + dy, cx + dx
                if 0 <= ny < h and 0 <= nx < w and simple[ny, nx] and not visited[ny, nx]:
                    nxt = (ny, nx)
                    break
            if nxt is None:
                break
            cy, cx = nxt

        closed = len(pts) >= 4 and math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1]) <= 1.6
        if not closed:
            for dy, dx in neighbors:
                ny, nx = int(pts[0][1]) + dy, int(pts[0][0]) + dx
                if 0 <= ny < h and 0 <= nx < w and junctions[ny, nx]:
                    pts.insert(0, (float(nx), float(ny)))
                    break
            for dy, dx in neighbors:
                ny, nx = int(pts[-1][1]) + dy, int(pts[-1][0]) + dx
                if 0 <= ny < h and 0 <= nx < w and junctions[ny, nx]:
                    pts.append((float(nx), float(ny)))
                    break
        elif pts[0] != pts[-1]:
            pts.append(pts[0])
        chains.append((pts, closed))

    return chains


def vectorize_and_rasterize(
    mask: np.ndarray,
    tolerance: float = 1.2,
    smooth_strength: float = 0.35,
    trace_mode: str = "centerline",
) -> Tuple[np.ndarray, List[List[PointF]]]:
    """Trace -> Douglas-Peucker simplify -> spline smooth -> AA-free Bresenham rasterize."""
    h, w = mask.shape
    raw_paths = trace_binary_paths(mask, mode=trace_mode)
    out_grid = np.zeros((h, w), dtype=np.uint8)
    vector_paths: List[List[PointF]] = []

    for pts, closed in raw_paths:
        if len(pts) < 2:
            if len(pts) == 1:
                px, py = int(round(pts[0][0])), int(round(pts[0][1]))
                if 0 <= py < h and 0 <= px < w:
                    out_grid[py, px] = 1
                    vector_paths.append(pts)
            continue

        simp = douglas_peucker(pts, tolerance=tolerance)
        if closed and len(simp) >= 3 and simp[0] != simp[-1]:
            simp.append(simp[0])
        smoothed = catmull_rom_smooth(simp[:-1] if (closed and len(simp) > 3) else simp, strength=smooth_strength, closed=closed)
        vector_paths.append(smoothed)

        for i in range(len(smoothed) - 1):
            x0, y0 = int(round(smoothed[i][0])), int(round(smoothed[i][1]))
            x1, y1 = int(round(smoothed[i + 1][0])), int(round(smoothed[i + 1][1]))
            for bx, by in rasterize_bresenham(x0, y0, x1, y1):
                if 0 <= by < h and 0 <= bx < w:
                    out_grid[by, bx] = 1

    return out_grid, vector_paths
