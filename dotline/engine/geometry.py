"""Snap-to-Shape pixel geometry fitting & crisp Bresenham/midpoint rasterization (Video 1)."""

from __future__ import annotations

from typing import List, Tuple, Dict, Any
import math


Point = Tuple[int, int]


def _dist_point_to_segment(px: float, py: float, x1: float, y1: float, x2: float, y2: float) -> float:
    dx, dy = x2 - x1, y2 - y1
    denom = dx * dx + dy * dy
    if denom < 1e-6:
        return math.hypot(px - x1, py - y1)
    t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / denom))
    return math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))


def fit_shape_from_stroke(points: List[Point], shift_lock: bool = False) -> Dict[str, Any]:
    """Classify a freehand pixel stroke into Line, Box, Diamond, or Circle/Ellipse."""
    if len(points) < 3:
        p0 = points[0] if points else (0, 0)
        p1 = points[-1] if points else (0, 0)
        return {"shape": "line", "p0": p0, "p1": p1}

    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    w = max(1, max_x - min_x)
    h = max(1, max_y - min_y)
    cx = (min_x + max_x) / 2.0
    cy = (min_y + max_y) / 2.0

    start = points[0]
    end = points[-1]
    end_dist = math.hypot(end[0] - start[0], end[1] - start[1])
    diag = math.hypot(w, h)

    # 1. Line fit score
    line_err = sum(_dist_point_to_segment(px, py, start[0], start[1], end[0], end[1]) for px, py in points) / len(points)
    if end_dist > diag * 0.55 and line_err < max(2.2, diag * 0.085):
        p1 = end
        if shift_lock:
            dx, dy = p1[0] - start[0], p1[1] - start[1]
            ang = round(math.atan2(dy, dx) / (math.pi / 4.0)) * (math.pi / 4.0)
            length = math.hypot(dx, dy)
            p1 = (round(start[0] + math.cos(ang) * length), round(start[1] + math.sin(ang) * length))
        return {"shape": "line", "p0": start, "p1": p1}

    # Closed shapes: compare Box vs Diamond vs Circle/Ellipse
    if shift_lock or abs(w - h) <= max(3, int(max(w, h) * 0.14)):
        side = max(w, h) if shift_lock else round((w + h) / 2.0)
        rx = side / 2.0
        ry = side / 2.0
    else:
        rx = max(1.0, w / 2.0)
        ry = max(1.0, h / 2.0)

    # Box perimeter error
    box_err = sum(
        min(abs(px - (cx - rx)), abs(px - (cx + rx)), abs(py - (cy - ry)), abs(py - (cy + ry)))
        for px, py in points
    ) / len(points)

    # Diamond L1 perimeter error: |x - cx|/rx + |y - cy|/ry == 1
    dia_err = sum(abs(abs(px - cx) / rx + abs(py - cy) / ry - 1.0) * min(rx, ry) for px, py in points) / len(points)

    # Ellipse radial error: sqrt((dx/rx)^2 + (dy/ry)^2) == 1
    ell_err = sum(
        abs(math.hypot((px - cx) / rx, (py - cy) / ry) - 1.0) * min(rx, ry)
        for px, py in points
    ) / len(points)

    best = min(
        [("box", box_err), ("diamond", dia_err), ("circle", ell_err)],
        key=lambda item: item[1],
    )[0]

    return {
        "shape": best,
        "cx": cx,
        "cy": cy,
        "rx": rx,
        "ry": ry,
        "x0": round(cx - rx),
        "y0": round(cy - ry),
        "x1": round(cx + rx),
        "y1": round(cy + ry),
    }


def rasterize_bresenham(x0: int, y0: int, x1: int, y1: int) -> List[Point]:
    """Integer Bresenham line rasterization."""
    pts: List[Point] = []
    dx = abs(x1 - x0)
    dy = -abs(y1 - y0)
    sx = 1 if x0 < x1 else -1
    sy = 1 if y0 < y1 else -1
    err = dx + dy
    x, y = x0, y0
    while True:
        pts.append((x, y))
        if x == x1 and y == y1:
            break
        e2 = 2 * err
        if e2 >= dy:
            err += dy
            x += sx
        if e2 <= dx:
            err += dx
            y += sy
    return pts


def rasterize_shape(spec: Dict[str, Any]) -> List[Point]:
    """Rasterize a fitted shape descriptor into crisp integer cell coordinates."""
    kind = spec["shape"]
    if kind == "line":
        x0, y0 = spec["p0"]
        x1, y1 = spec["p1"]
        return rasterize_bresenham(int(x0), int(y0), int(x1), int(y1))

    x0, y0, x1, y1 = int(spec["x0"]), int(spec["y0"]), int(spec["x1"]), int(spec["y1"])
    cx, cy = float(spec["cx"]), float(spec["cy"])
    rx, ry = max(1.0, float(spec["rx"])), max(1.0, float(spec["ry"]))

    pts: set[Point] = set()
    if kind == "box":
        for p in rasterize_bresenham(x0, y0, x1, y0):
            pts.add(p)
        for p in rasterize_bresenham(x1, y0, x1, y1):
            pts.add(p)
        for p in rasterize_bresenham(x1, y1, x0, y1):
            pts.add(p)
        for p in rasterize_bresenham(x0, y1, x0, y0):
            pts.add(p)
        return list(pts)

    if kind == "diamond":
        top = (round(cx), y0)
        right = (x1, round(cy))
        bottom = (round(cx), y1)
        left = (x0, round(cy))
        for a, b in [(top, right), (right, bottom), (bottom, left), (left, top)]:
            for p in rasterize_bresenham(a[0], a[1], b[0], b[1]):
                pts.add(p)
        return list(pts)

    # Ellipse / Circle sampled cleanly at dense angular steps
    steps = max(32, int(2 * math.pi * max(rx, ry) * 2.5))
    prev = None
    for i in range(steps + 1):
        theta = (2.0 * math.pi * i) / steps
        px = round(cx + rx * math.cos(theta))
        py = round(cy + ry * math.sin(theta))
        if prev is not None:
            for p in rasterize_bresenham(prev[0], prev[1], px, py):
                pts.add(p)
        prev = (px, py)
    return list(pts)
