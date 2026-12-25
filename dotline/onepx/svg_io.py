"""Pure-Python SVG parser & AA-free Bresenham rasterizer + vector SVG exporter."""

from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ET
from typing import List, Optional, Tuple

import numpy as np

from dotline.engine.geometry import rasterize_bresenham

PointF = Tuple[float, float]
Matrix2D = Tuple[float, float, float, float, float, float]  # (a, b, c, d, e, f)


def _mul_mat(m1: Matrix2D, m2: Matrix2D) -> Matrix2D:
    a1, b1, c1, d1, e1, f1 = m1
    a2, b2, c2, d2, e2, f2 = m2
    return (
        a1 * a2 + c1 * b2,
        b1 * a2 + d1 * b2,
        a1 * c2 + c1 * d2,
        b1 * c2 + d1 * d2,
        a1 * e2 + c1 * f2 + e1,
        b1 * e2 + d1 * f2 + f1,
    )


def _apply_mat(m: Matrix2D, x: float, y: float) -> PointF:
    a, b, c, d, e, f = m
    return (a * x + c * y + e, b * x + d * y + f)


def _parse_transform(attr: str) -> Matrix2D:
    mat: Matrix2D = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    if not attr:
        return mat
    for fn, raw_args in re.findall(r"([a-zA-Z]+)\(([^)]*)\)", attr):
        nums = [float(x) for x in re.findall(r"[-+]?(?:\d*\.\d+|\d+)(?:[eE][-+]?\d+)?", raw_args)]
        fn = fn.lower()
        t: Matrix2D = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
        if fn == "translate" and len(nums) >= 1:
            t = (1.0, 0.0, 0.0, 1.0, nums[0], nums[1] if len(nums) > 1 else 0.0)
        elif fn == "scale" and len(nums) >= 1:
            sx = nums[0]
            sy = nums[1] if len(nums) > 1 else sx
            t = (sx, 0.0, 0.0, sy, 0.0, 0.0)
        elif fn == "rotate" and len(nums) >= 1:
            ang = math.radians(nums[0])
            ca, sa = math.cos(ang), math.sin(ang)
            if len(nums) >= 3:
                cx, cy = nums[1], nums[2]
                t = _mul_mat((1.0, 0.0, 0.0, 1.0, cx, cy), _mul_mat((ca, sa, -sa, ca, 0.0, 0.0), (1.0, 0.0, 0.0, 1.0, -cx, -cy)))
            else:
                t = (ca, sa, -sa, ca, 0.0, 0.0)
        elif fn == "matrix" and len(nums) == 6:
            t = (nums[0], nums[1], nums[2], nums[3], nums[4], nums[5])
        mat = _mul_mat(mat, t)
    return mat


def _parse_len(val: Optional[str], default: float = 0.0) -> float:
    if not val:
        return default
    m = re.match(r"^\s*([-+]?(?:\d*\.\d+|\d+)(?:[eE][-+]?\d+)?)", val)
    return float(m.group(1)) if m else default


def _flatten_cubic(p0: PointF, p1: PointF, p2: PointF, p3: PointF, steps: int = 16) -> List[PointF]:
    pts: List[PointF] = []
    span = math.hypot(p3[0] - p0[0], p3[1] - p0[1]) + math.hypot(p1[0] - p0[0], p1[1] - p0[1])
    n = max(steps, min(96, int(math.ceil(span * 0.7))))
    for i in range(1, n + 1):
        t = i / n
        mt = 1.0 - t
        x = mt**3 * p0[0] + 3 * mt**2 * t * p1[0] + 3 * mt * t**2 * p2[0] + t**3 * p3[0]
        y = mt**3 * p0[1] + 3 * mt**2 * t * p1[1] + 3 * mt * t**2 * p2[1] + t**3 * p3[1]
        pts.append((x, y))
    return pts


def _flatten_quad(p0: PointF, p1: PointF, p2: PointF, steps: int = 12) -> List[PointF]:
    pts: List[PointF] = []
    span = math.hypot(p2[0] - p0[0], p2[1] - p0[1]) + math.hypot(p1[0] - p0[0], p1[1] - p0[1])
    n = max(steps, min(72, int(math.ceil(span * 0.6))))
    for i in range(1, n + 1):
        t = i / n
        mt = 1.0 - t
        x = mt**2 * p0[0] + 2 * mt * t * p1[0] + t**2 * p2[0]
        y = mt**2 * p0[1] + 2 * mt * t * p1[1] + t**2 * p2[1]
        pts.append((x, y))
    return pts


def _flatten_arc(
    p0: PointF, rx: float, ry: float, x_rot: float, large_arc: bool, sweep: bool, p1: PointF
) -> List[PointF]:
    """Convert SVG elliptical arc to polyline points using endpoint-to-center parameterization."""
    if p0 == p1:
        return []
    rx, ry = abs(rx), abs(ry)
    if rx < 1e-6 or ry < 1e-6:
        return [p1]

    phi = math.radians(x_rot)
    cos_p, sin_p = math.cos(phi), math.sin(phi)
    dx2 = (p0[0] - p1[0]) / 2.0
    dy2 = (p0[1] - p1[1]) / 2.0
    x1p = cos_p * dx2 + sin_p * dy2
    y1p = -sin_p * dx2 + cos_p * dy2

    lam = (x1p * x1p) / (rx * rx) + (y1p * y1p) / (ry * ry)
    if lam > 1.0:
        s = math.sqrt(lam)
        rx *= s
        ry *= s

    num = max(0.0, rx**2 * ry**2 - rx**2 * y1p**2 - ry**2 * x1p**2)
    den = rx**2 * y1p**2 + ry**2 * x1p**2
    coef = math.sqrt(num / max(1e-9, den))
    if large_arc == sweep:
        coef = -coef
    cxp = coef * (rx * y1p) / ry
    cyp = coef * -(ry * x1p) / rx

    cx = cos_p * cxp - sin_p * cyp + (p0[0] + p1[0]) / 2.0
    cy = sin_p * cxp + cos_p * cyp + (p0[1] + p1[1]) / 2.0

    def _vec_ang(ux: float, uy: float, vx: float, vy: float) -> float:
        dot = ux * vx + uy * vy
        mag = math.hypot(ux, uy) * math.hypot(vx, vy)
        val = max(-1.0, min(1.0, dot / max(1e-9, mag)))
        ang = math.acos(val)
        return -ang if (ux * vy - uy * vx) < 0 else ang

    t1 = _vec_ang(1.0, 0.0, (x1p - cxp) / rx, (y1p - cyp) / ry)
    dt = _vec_ang((x1p - cxp) / rx, (y1p - cyp) / ry, (-x1p - cxp) / rx, (-y1p - cyp) / ry)
    if not sweep and dt > 0:
        dt -= 2.0 * math.pi
    elif sweep and dt < 0:
        dt += 2.0 * math.pi

    steps = max(8, min(72, int(math.ceil(abs(dt) * max(rx, ry) * 0.5))))
    pts: List[PointF] = []
    for i in range(1, steps + 1):
        th = t1 + dt * (i / steps)
        ex, ey = rx * math.cos(th), ry * math.sin(th)
        pts.append((cos_p * ex - sin_p * ey + cx, sin_p * ex + cos_p * ey + cy))
    return pts


def _parse_svg_path_d(d: str) -> List[List[PointF]]:
    """Tokenize SVG `d` string into polylines."""
    tokens = re.findall(r"[a-zA-Z]|[-+]?(?:\d*\.\d+|\d+)(?:[eE][-+]?\d+)?", d or "")
    idx = 0
    cmd = ""
    cur: PointF = (0.0, 0.0)
    start: PointF = (0.0, 0.0)
    last_ctrl: Optional[PointF] = None
    last_cmd = ""
    polylines: List[List[PointF]] = []
    active: List[PointF] = []

    def _is_num(pos: int) -> bool:
        return pos < len(tokens) and not tokens[pos].isalpha()

    def _next_num() -> float:
        nonlocal idx
        val = float(tokens[idx])
        idx += 1
        return val

    while idx < len(tokens):
        if tokens[idx].isalpha():
            cmd = tokens[idx]
            idx += 1
        elif cmd in ("M", "m"):
            cmd = "L" if cmd == "M" else "l"

        c_up = cmd.upper()
        rel = cmd.islower()

        if c_up == "Z":
            if active:
                active.append(start)
                polylines.append(active)
                active = []
            cur = start
            last_ctrl = None
            last_cmd = c_up
            continue

        if not _is_num(idx):
            break

        if c_up == "M":
            if active:
                polylines.append(active)
            x, y = _next_num(), _next_num()
            if rel:
                x += cur[0]
                y += cur[1]
            cur = (x, y)
            start = cur
            active = [cur]
            last_ctrl = None
            cmd = "l" if rel else "L"
        elif c_up == "L":
            x, y = _next_num(), _next_num()
            if rel:
                x += cur[0]
                y += cur[1]
            cur = (x, y)
            active.append(cur)
            last_ctrl = None
        elif c_up == "H":
            x = _next_num() + (cur[0] if rel else 0.0)
            cur = (x, cur[1])
            active.append(cur)
            last_ctrl = None
        elif c_up == "V":
            y = _next_num() + (cur[1] if rel else 0.0)
            cur = (cur[0], y)
            active.append(cur)
            last_ctrl = None
        elif c_up == "C":
            x1, y1, x2, y2, x, y = (_next_num() for _ in range(6))
            if rel:
                x1 += cur[0]; y1 += cur[1]
                x2 += cur[0]; y2 += cur[1]
                x += cur[0]; y += cur[1]
            active.extend(_flatten_cubic(cur, (x1, y1), (x2, y2), (x, y)))
            last_ctrl = (x2, y2)
            cur = (x, y)
        elif c_up == "S":
            x2, y2, x, y = (_next_num() for _ in range(4))
            if rel:
                x2 += cur[0]; y2 += cur[1]
                x += cur[0]; y += cur[1]
            if last_cmd in ("C", "S") and last_ctrl is not None:
                x1 = 2 * cur[0] - last_ctrl[0]
                y1 = 2 * cur[1] - last_ctrl[1]
            else:
                x1, y1 = cur
            active.extend(_flatten_cubic(cur, (x1, y1), (x2, y2), (x, y)))
            last_ctrl = (x2, y2)
            cur = (x, y)
        elif c_up == "Q":
            x1, y1, x, y = (_next_num() for _ in range(4))
            if rel:
                x1 += cur[0]; y1 += cur[1]
                x += cur[0]; y += cur[1]
            active.extend(_flatten_quad(cur, (x1, y1), (x, y)))
            last_ctrl = (x1, y1)
            cur = (x, y)
        elif c_up == "T":
            x, y = _next_num(), _next_num()
            if rel:
                x += cur[0]; y += cur[1]
            if last_cmd in ("Q", "T") and last_ctrl is not None:
                x1 = 2 * cur[0] - last_ctrl[0]
                y1 = 2 * cur[1] - last_ctrl[1]
            else:
                x1, y1 = cur
            active.extend(_flatten_quad(cur, (x1, y1), (x, y)))
            last_ctrl = (x1, y1)
            cur = (x, y)
        elif c_up == "A":
            rx, ry, xrot, la, sw, x, y = (_next_num() for _ in range(7))
            if rel:
                x += cur[0]; y += cur[1]
            active.extend(_flatten_arc(cur, rx, ry, xrot, la != 0.0, sw != 0.0, (x, y)))
            cur = (x, y)
            last_ctrl = None
        else:
            break
        last_cmd = c_up

    if active:
        polylines.append(active)
    return polylines


def get_svg_natural_size(svg_bytes: bytes) -> Tuple[int, int]:
    """Return natural `(width, height)` integers from an SVG's attributes or viewBox."""
    root = ET.fromstring(svg_bytes.decode("utf-8", errors="replace"))
    w_attr = _parse_len(root.attrib.get("width"), 0.0)
    h_attr = _parse_len(root.attrib.get("height"), 0.0)
    if w_attr >= 1.0 and h_attr >= 1.0:
        return int(round(w_attr)), int(round(h_attr))
    vb_attr = root.attrib.get("viewBox")
    if vb_attr:
        nums = [float(x) for x in re.findall(r"[-+]?(?:\d*\.\d+|\d+)(?:[eE][-+]?\d+)?", vb_attr)]
        if len(nums) >= 4 and nums[2] >= 1.0 and nums[3] >= 1.0:
            return int(round(nums[2])), int(round(nums[3]))
    return 400, 300


def parse_svg_polylines(svg_bytes: bytes) -> Tuple[Tuple[float, float, float, float], List[List[PointF]]]:
    """Parse SVG bytes into `(viewbox, polylines)` without any external SVG libraries."""
    root = ET.fromstring(svg_bytes.decode("utf-8", errors="replace"))
    vb_attr = root.attrib.get("viewBox")
    if vb_attr:
        nums = [float(x) for x in re.findall(r"[-+]?(?:\d*\.\d+|\d+)(?:[eE][-+]?\d+)?", vb_attr)]
        vb = (nums[0], nums[1], nums[2], nums[3]) if len(nums) >= 4 else (0.0, 0.0, 100.0, 100.0)
    else:
        w = _parse_len(root.attrib.get("width"), 100.0)
        h = _parse_len(root.attrib.get("height"), 100.0)
        vb = (0.0, 0.0, max(1.0, w), max(1.0, h))

    polylines: List[List[PointF]] = []

    def _walk(elem: ET.Element, parent_mat: Matrix2D) -> None:
        mat = _mul_mat(parent_mat, _parse_transform(elem.attrib.get("transform", "")))
        tag = elem.tag.split("}")[-1].lower()
        local_lines: List[List[PointF]] = []

        if tag == "path":
            local_lines.extend(_parse_svg_path_d(elem.attrib.get("d", "")))
        elif tag == "line":
            local_lines.append([
                (_parse_len(elem.attrib.get("x1")), _parse_len(elem.attrib.get("y1"))),
                (_parse_len(elem.attrib.get("x2")), _parse_len(elem.attrib.get("y2"))),
            ])
        elif tag == "rect":
            x, y = _parse_len(elem.attrib.get("x")), _parse_len(elem.attrib.get("y"))
            w, h = _parse_len(elem.attrib.get("width")), _parse_len(elem.attrib.get("height"))
            if w > 0 and h > 0:
                local_lines.append([(x, y), (x + w, y), (x + w, y + h), (x, y + h), (x, y)])
        elif tag == "circle":
            cx, cy = _parse_len(elem.attrib.get("cx")), _parse_len(elem.attrib.get("cy"))
            r = _parse_len(elem.attrib.get("r"))
            if r > 0:
                steps = max(24, int(round(2 * math.pi * r * 1.5)))
                local_lines.append([(cx + r * math.cos(2 * math.pi * i / steps), cy + r * math.sin(2 * math.pi * i / steps)) for i in range(steps + 1)])
        elif tag == "ellipse":
            cx, cy = _parse_len(elem.attrib.get("cx")), _parse_len(elem.attrib.get("cy"))
            rx, ry = _parse_len(elem.attrib.get("rx")), _parse_len(elem.attrib.get("ry"))
            if rx > 0 and ry > 0:
                steps = max(24, int(round(2 * math.pi * max(rx, ry) * 1.5)))
                local_lines.append([(cx + rx * math.cos(2 * math.pi * i / steps), cy + ry * math.sin(2 * math.pi * i / steps)) for i in range(steps + 1)])
        elif tag in ("polyline", "polygon"):
            nums = [float(v) for v in re.findall(r"[-+]?(?:\d*\.\d+|\d+)(?:[eE][-+]?\d+)?", elem.attrib.get("points", ""))]
            pts = [(nums[i], nums[i + 1]) for i in range(0, len(nums) - 1, 2)]
            if tag == "polygon" and len(pts) >= 2:
                pts.append(pts[0])
            if pts:
                local_lines.append(pts)

        for poly in local_lines:
            polylines.append([_apply_mat(mat, px, py) for px, py in poly])

        for child in elem:
            _walk(child, mat)

    _walk(root, (1.0, 0.0, 0.0, 1.0, 0.0, 0.0))
    return vb, polylines


def rasterize_svg_to_grid(
    svg_bytes: bytes,
    ends: int,
    picks: int,
    aspect_correction: bool = True,
    epi: float = 192.0,
    ppi: float = 60.0,
) -> Tuple[np.ndarray, List[List[PointF]]]:
    """Rasterize an SVG directly onto `(picks, ends)` without anti-aliasing."""
    vb, polylines = parse_svg_polylines(svg_bytes)
    vx, vy, vw, vh = vb
    vw = max(1e-6, vw)
    vh = max(1e-6, vh)

    grid = np.zeros((picks, ends), dtype=np.uint8)
    scaled_paths: List[List[PointF]] = []

    if aspect_correction:
        desired_h = (vh / vw) * ends * (ppi / max(1.0, epi))
        scale = min(1.0, picks / max(1.0, desired_h))
        fit_w = ends * scale
        fit_h = desired_h * scale
    else:
        scale = min((ends - 1) / vw, (picks - 1) / vh)
        fit_w = vw * scale
        fit_h = vh * scale

    ox = (ends - 1 - fit_w) / 2.0
    oy = (picks - 1 - fit_h) / 2.0

    for poly in polylines:
        mapped: List[PointF] = []
        for px, py in poly:
            gx = ox + ((px - vx) / vw) * max(1.0, fit_w - 1)
            gy = oy + ((py - vy) / vh) * max(1.0, fit_h - 1)
            mapped.append((gx, gy))
        scaled_paths.append(mapped)
        for i in range(len(mapped) - 1):
            x0, y0 = int(round(mapped[i][0])), int(round(mapped[i][1]))
            x1, y1 = int(round(mapped[i + 1][0])), int(round(mapped[i + 1][1]))
            for bx, by in rasterize_bresenham(x0, y0, x1, y1):
                if 0 <= by < picks and 0 <= bx < ends:
                    grid[by, bx] = 1
        if len(mapped) == 1:
            bx, by = int(round(mapped[0][0])), int(round(mapped[0][1]))
            if 0 <= by < picks and 0 <= bx < ends:
                grid[by, bx] = 1

    return grid, scaled_paths


def export_vector_svg(
    paths: List[List[PointF]],
    ends: int,
    picks: int,
    epi: float = 192.0,
    ppi: float = 60.0,
    true_density: bool = True,
) -> bytes:
    """Export simplified smooth vector paths as crisp SVG strokes (X2)."""
    aspect = (epi / max(1.0, ppi)) if true_density else 1.0
    svg_h = round(picks * aspect, 2)
    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {ends} {svg_h}" width="{ends}" height="{svg_h}">',
        f'  <rect width="{ends}" height="{svg_h}" fill="#FFFFFF"/>',
    ]
    d_parts: List[str] = []
    for path in paths:
        if not path:
            continue
        pts = [(round(x, 3), round(y * aspect, 3)) for x, y in path]
        cmd = f"M{pts[0][0]} {pts[0][1]}" + "".join(f"L{x} {y}" for x, y in pts[1:])
        d_parts.append(cmd)
    if d_parts:
        lines.append(f'  <path fill="none" stroke="#111315" stroke-width="1" stroke-linecap="round" stroke-linejoin="round" d="{" ".join(d_parts)}"/>')
    lines.append("</svg>\n")
    return "\n".join(lines).encode("utf-8")
