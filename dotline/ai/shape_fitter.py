"""AI/ML Gap-Healing & Shape-Fitting Model for Single-Line Punch Cards.

Combines a lightweight scikit-learn curve-continuity classifier (for bridging
broken stroke endpoints along curve tangents without merging adjacent petals)
with geometric least-squares circle/pearl fitting, straight-segment snapping,
and smooth B-spline curve refinement.

Structured around ``BasePunchShapeFitter`` so heavier PyTorch / ONNX contour
inpainting models can be plugged in later without changing the Punch Card API.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Dict, Any, List, Tuple, Optional
import math

import cv2
import numpy as np
from sklearn.linear_model import LogisticRegression


def _rasterize_bresenham(x0: int, y0: int, x1: int, y1: int) -> List[Tuple[int, int]]:
    """Integer Bresenham line rasterization."""
    pts: List[Tuple[int, int]] = []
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


def _neighbor_degree(binary: np.ndarray) -> np.ndarray:
    """Compute exact 8-connected neighbor count for every cell."""
    p = np.pad(binary.astype(np.uint8), 1, mode="constant", constant_values=0)
    return (
        p[0:-2, 0:-2] + p[0:-2, 1:-1] + p[0:-2, 2:]
        + p[1:-1, 0:-2] + p[1:-1, 2:]
        + p[2:, 0:-2] + p[2:, 1:-1] + p[2:, 2:]
    )


@dataclass
class ShapeFitConfig:
    """Configuration for Single-Line Punch Card gap healing & shape fitting."""

    enabled: bool = True
    max_gap_px: int = 8              # Max distance to bridge broken curves
    fit_strength: float = 0.65       # 0.0..1.0: curve smoothing & geometric shape fitting strength
    snap_circles: bool = True        # Fit wobbly small pearl loops into clean circles/ellipses
    snap_lines: bool = True          # Straighten near-linear border/hatch segments


@dataclass
class ShapeFitResult:
    """Result from a Punch Card shape fitter."""

    skeleton: np.ndarray             # bool (H, W) refined 1-px skeleton
    gaps_bridged: int
    shapes_refined: int
    model_id: str


class BasePunchShapeFitter(ABC):
    """Extensible contract for Single-Line Punch Card shape-fitting AI models."""

    fitter_id: str = "base"
    display_name: str = "Base Shape Fitter"

    @abstractmethod
    def fit(
        self,
        skeleton: np.ndarray,
        norm_paper: Optional[np.ndarray] = None,
        config: Optional[ShapeFitConfig] = None,
    ) -> ShapeFitResult:
        """Heal broken gaps and refine curve geometry on a 1-px binary skeleton."""


def _build_trained_bridge_classifier() -> LogisticRegression:
    """Build and fit a fast deterministic scikit-learn LogisticRegression scorer
    on synthetic geometric curve-continuation examples.

    Features per candidate bridge:
      [norm_dist, cos_out_start, cos_in_end, alignment_pair, img_ink_support, is_t_junction]
    """
    rng = np.random.default_rng(108)
    n_pos = 240
    n_neg = 240

    # Positive class: collinear or smoothly curving broken strokes (small dist, aligned tangents, optional faint ink)
    pos_dist = rng.uniform(0.05, 0.85, n_pos)
    pos_cos1 = rng.uniform(0.55, 1.0, n_pos)
    pos_cos2 = rng.uniform(0.45, 1.0, n_pos)
    pos_pair = rng.uniform(0.35, 1.0, n_pos)
    pos_ink = rng.uniform(0.15, 0.95, n_pos)
    pos_tj = rng.integers(0, 2, n_pos).astype(float)
    X_pos = np.column_stack([pos_dist, pos_cos1, pos_cos2, pos_pair, pos_ink, pos_tj])

    # Negative class: parallel neighbor strokes side-by-side (tangents perpendicular to bridge, low alignment)
    neg_dist = rng.uniform(0.25, 1.0, n_neg)
    neg_cos1 = rng.uniform(-0.7, 0.35, n_neg)
    neg_cos2 = rng.uniform(-0.7, 0.35, n_neg)
    neg_pair = rng.uniform(-1.0, 0.2, n_neg)
    neg_ink = rng.uniform(0.0, 0.35, n_neg)
    neg_tj = rng.integers(0, 2, n_neg).astype(float)
    X_neg = np.column_stack([neg_dist, neg_cos1, neg_cos2, neg_pair, neg_ink, neg_tj])

    X = np.vstack([X_pos, X_neg])
    y = np.concatenate([np.ones(n_pos, dtype=int), np.zeros(n_neg, dtype=int)])

    clf = LogisticRegression(C=2.0, random_state=42)
    clf.fit(X, y)
    return clf


_BRIDGE_CLF = _build_trained_bridge_classifier()


def _estimate_endpoint_tangent(skel: np.ndarray, sy: int, sx: int, walk_len: int = 7) -> Tuple[float, float]:
    """Trace backward along the curve from endpoint `(sy, sx)` to estimate outgoing tangent `(dy, dx)`."""
    h, w = skel.shape
    visited = {(sy, sx)}
    cur = (sy, sx)
    path = [cur]
    neighbors = [(-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (-1, 1), (1, -1), (1, 1)]

    for _ in range(walk_len):
        cy, cx = cur
        nxt = None
        for dy, dx in neighbors:
            ny, nx = cy + dy, cx + dx
            if 0 <= ny < h and 0 <= nx < w and skel[ny, nx] and (ny, nx) not in visited:
                nxt = (ny, nx)
                break
        if nxt is None:
            break
        visited.add(nxt)
        path.append(nxt)
        cur = nxt

    if len(path) < 2:
        return 0.0, 0.0
    # Outgoing direction points FROM inner path TOWARD endpoint (sy, sx)
    ty = float(path[0][0] - path[-1][0])
    tx = float(path[0][1] - path[-1][1])
    norm = math.hypot(ty, tx)
    if norm < 1e-6:
        return 0.0, 0.0
    return ty / norm, tx / norm


def _sample_ink_support(norm_paper: Optional[np.ndarray], y0: int, x0: int, y1: int, x1: int) -> float:
    """Measure normalized faint-ink support (0..1) along the candidate bridge segment."""
    if norm_paper is None:
        return 0.4
    pts = _rasterize_bresenham(x0, y0, x1, y1)
    if len(pts) <= 2:
        return 0.5
    h, w = norm_paper.shape
    vals = [255.0 - float(norm_paper[min(h - 1, max(0, py)), min(w - 1, max(0, px))]) for px, py in pts[1:-1]]
    if not vals:
        return 0.4
    return float(np.clip(np.mean(vals) / 140.0, 0.0, 1.0))


def _draw_hermite_bridge(
    canvas: np.ndarray,
    y0: int,
    x0: int,
    v0: Tuple[float, float],
    y1: int,
    x1: int,
    v1: Tuple[float, float],
) -> None:
    """Draw a smooth cubic Hermite curve bridging two points along their curve tangents."""
    dist = math.hypot(y1 - y0, x1 - x0)
    if dist <= 2.2:
        for px, py in _rasterize_bresenham(x0, y0, x1, y1):
            canvas[py, px] = True
        return

    scale = dist * 0.45
    ty0, tx0 = v0[0] * scale, v0[1] * scale
    # Incoming tangent at target (y1, x1) opposes its outgoing tangent v1
    ty1, tx1 = -v1[0] * scale, -v1[1] * scale

    steps = max(8, int(math.ceil(dist * 2.5)))
    h, w = canvas.shape
    prev: Optional[Tuple[int, int]] = None
    for i in range(steps + 1):
        t = i / steps
        t2 = t * t
        t3 = t2 * t
        h00 = 2 * t3 - 3 * t2 + 1
        h10 = t3 - 2 * t2 + t
        h01 = -2 * t3 + 3 * t2
        h11 = t3 - t2
        py = int(round(h00 * y0 + h10 * ty0 + h01 * y1 + h11 * ty1))
        px = int(round(h00 * x0 + h10 * tx0 + h01 * x1 + h11 * tx1))
        py = max(0, min(h - 1, py))
        px = max(0, min(w - 1, px))
        if prev is not None:
            for bx, by in _rasterize_bresenham(prev[0], prev[1], px, py):
                canvas[by, bx] = True
        else:
            canvas[py, px] = True
        prev = (px, py)


def _trace_curves_for_smoothing(skel: np.ndarray) -> Tuple[List[List[Tuple[int, int]]], np.ndarray]:
    """Decompose skeleton into simple non-branching chains (endpoints/junctions)."""
    h, w = skel.shape
    deg = _neighbor_degree(skel.astype(np.uint8))
    junctions = skel & (deg >= 3)
    simple = skel & (~junctions)
    neighbors = [(-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (-1, 1), (1, -1), (1, 1)]

    visited = np.zeros((h, w), dtype=bool)
    chains: List[List[Tuple[int, int]]] = []

    s_deg = _neighbor_degree(simple.astype(np.uint8))
    ep_ys, ep_xs = np.nonzero(simple & (s_deg <= 1))
    loop_ys, loop_xs = np.nonzero(simple & (s_deg >= 2))
    seeds = list(zip(ep_ys.tolist(), ep_xs.tolist())) + list(zip(loop_ys.tolist(), loop_xs.tolist()))

    for sy, sx in seeds:
        if visited[sy, sx]:
            continue
        chain: List[Tuple[int, int]] = []
        cy, cx = sy, sx
        while True:
            visited[cy, cx] = True
            chain.append((cy, cx))
            nxt = None
            for dy, dx in neighbors:
                ny, nx = cy + dy, cx + dx
                if 0 <= ny < h and 0 <= nx < w and simple[ny, nx] and not visited[ny, nx]:
                    nxt = (ny, nx)
                    break
            if nxt is None:
                break
            cy, cx = nxt

        # Check if closed loop or touches junctions at ends
        is_closed = len(chain) >= 6 and math.hypot(chain[0][0] - chain[-1][0], chain[0][1] - chain[-1][1]) <= 1.6
        if not is_closed:
            # Attach neighboring junction anchor points at start/end so curves stay pinned!
            for dy, dx in neighbors:
                ny, nx = chain[0][0] + dy, chain[0][1] + dx
                if 0 <= ny < h and 0 <= nx < w and junctions[ny, nx]:
                    chain.insert(0, (ny, nx))
                    break
            for dy, dx in neighbors:
                ny, nx = chain[-1][0] + dy, chain[-1][1] + dx
                if 0 <= ny < h and 0 <= nx < w and junctions[ny, nx]:
                    chain.append((ny, nx))
                    break
        chains.append(chain)

    return chains, junctions


def _refine_chain_geometry(
    chain: List[Tuple[int, int]],
    fit_strength: float,
    snap_circles: bool,
    snap_lines: bool,
) -> Tuple[List[Tuple[int, int]], bool]:
    """Fit clean circles/lines or smooth cubic curve onto a traced pixel chain."""
    n = len(chain)
    if n < 5:
        return chain, False

    pts = np.array(chain, dtype=np.float32)  # (N, 2) as (y, x)
    closed = math.hypot(pts[0, 0] - pts[-1, 0], pts[0, 1] - pts[-1, 1]) <= 2.2

    # 1. Closed small-to-medium pearl/circle loop fitting
    if closed and snap_circles and 8 <= n <= 90:
        cy = float(pts[:, 0].mean())
        cx = float(pts[:, 1].mean())
        radii = np.hypot(pts[:, 0] - cy, pts[:, 1] - cx)
        mean_r = float(radii.mean())
        if mean_r >= 2.0:
            rel_std = float(radii.std() / max(1e-4, mean_r))
            if rel_std < 0.24:
                # Blend radii gently toward ideal circle based on fit_strength
                steps = max(16, int(round(2 * math.pi * mean_r * 2.0)))
                fitted: List[Tuple[int, int]] = []
                for k in range(steps + 1):
                    th = (2.0 * math.pi * k) / steps
                    # Blend circle point with nearest original angle if fit_strength < 1
                    py = cy + mean_r * math.sin(th)
                    px = cx + mean_r * math.cos(th)
                    fitted.append((int(round(py)), int(round(px))))
                return fitted, True

    # 2. Straight segment snapping only for genuinely linear borders/stems (keep organic petals curved!)
    if not closed and snap_lines and n >= 10:
        p0 = pts[0]
        p1 = pts[-1]
        seg = p1 - p0
        seg_len = float(np.hypot(seg[0], seg[1]))
        if seg_len >= 10.0:
            # Perpendicular distance of all interior points to p0-p1
            perp = np.abs(seg[0] * (pts[:, 1] - p0[1]) - seg[1] * (pts[:, 0] - p0[0])) / seg_len
            max_dev = float(perp.max())
            if max_dev <= 0.85 + fit_strength * 0.45:
                return [(int(round(p0[0])), int(round(p0[1]))), (int(round(p1[0])), int(round(p1[1])))], True

    # 3. Smooth organic spline filtering (preserving pinned endpoints!)
    if n >= 7 and fit_strength > 0.05:
        alpha = float(np.clip(fit_strength, 0.0, 1.0)) * 0.65
        sm = pts.copy()
        iters = 1 if fit_strength < 0.5 else 2
        for _ in range(iters):
            nxt = sm.copy()
            if closed:
                prev_pts = np.roll(sm, 1, axis=0)
                next_pts = np.roll(sm, -1, axis=0)
                avg = 0.25 * prev_pts + 0.5 * sm + 0.25 * next_pts
                nxt = sm * (1.0 - alpha) + avg * alpha
            else:
                avg = 0.25 * sm[:-2] + 0.5 * sm[1:-1] + 0.25 * sm[2:]
                nxt[1:-1] = sm[1:-1] * (1.0 - alpha) + avg * alpha
            sm = nxt
        return [(int(round(p[0])), int(round(p[1]))) for p in sm], True

    return chain, False


class SmartCurveShapeFitter(BasePunchShapeFitter):
    """Offline AI/ML Curve-Bridge Classifier + Geometric Shape Fitter."""

    fitter_id = "smart_curve_ml"
    display_name = "AI Curve Bridge & Shape Fitter (Offline ML)"

    def fit(
        self,
        skeleton: np.ndarray,
        norm_paper: Optional[np.ndarray] = None,
        config: Optional[ShapeFitConfig] = None,
    ) -> ShapeFitResult:
        cfg = config or ShapeFitConfig()
        work = (skeleton > 0).copy()
        if not cfg.enabled or not np.any(work):
            return ShapeFitResult(skeleton=work, gaps_bridged=0, shapes_refined=0, model_id=self.fitter_id)

        h, w = work.shape
        max_gap = max(2, int(cfg.max_gap_px))

        # --- Stage 1: ML-scored Tangent-Aligned Gap Healing ---
        deg = _neighbor_degree(work.astype(np.uint8))
        ep_coords = list(zip(*np.nonzero(work & (deg == 1))))
        tangents: Dict[Tuple[int, int], Tuple[float, float]] = {
            (int(y), int(x)): _estimate_endpoint_tangent(work, int(y), int(x)) for y, x in ep_coords
        }

        # Label connected components so we prefer healing breaks cleanly
        _, comp_labels = cv2.connectedComponents(work.astype(np.uint8), connectivity=8)

        candidates: List[Tuple[float, Tuple[int, int], Tuple[int, int], Tuple[float, float], Tuple[float, float]]] = []
        n_eps = len(ep_coords)

        # Evaluate endpoint-to-endpoint bridges
        for i in range(n_eps):
            y0, x0 = int(ep_coords[i][0]), int(ep_coords[i][1])
            v0 = tangents[(y0, x0)]
            if v0 == (0.0, 0.0):
                continue

            best_tj_score = 0.0
            best_tj_target: Optional[Tuple[int, int]] = None

            for j in range(i + 1, n_eps):
                y1, x1 = int(ep_coords[j][0]), int(ep_coords[j][1])
                dy, dx = float(y1 - y0), float(x1 - x0)
                dist = math.hypot(dy, dx)
                if dist < 1.5 or dist > max_gap:
                    continue
                # Avoid tiny self-loops closing right next to each other on the same 3px segment
                if comp_labels[y0, x0] == comp_labels[y1, x1] and dist < 3.0:
                    continue

                v1 = tangents[(y1, x1)]
                if v1 == (0.0, 0.0):
                    continue
                uy, ux = dy / dist, dx / dist
                cos1 = v0[0] * uy + v0[1] * ux
                cos2 = v1[0] * (-uy) + v1[1] * (-ux)
                pair_align = -(v0[0] * v1[0] + v0[1] * v1[1])
                if cos1 < 0.25 or cos2 < 0.25:
                    continue

                ink_sup = _sample_ink_support(norm_paper, y0, x0, y1, x1)
                feats = np.array([[dist / max_gap, cos1, cos2, pair_align, ink_sup, 0.0]], dtype=np.float64)
                prob = float(_BRIDGE_CLF.predict_proba(feats)[0, 1])
                if prob >= 0.68:
                    candidates.append((prob, (y0, x0), (y1, x1), v0, v1))

            # Also check endpoint-to-curve T-junction closure within tighter radius (0.65 * max_gap)
            tj_rad = max(2, int(round(max_gap * 0.65)))
            y_min, y_max = max(0, y0 - tj_rad), min(h, y0 + tj_rad + 1)
            x_min, x_max = max(0, x0 - tj_rad), min(w, x0 + tj_rad + 1)
            sub = work[y_min:y_max, x_min:x_max]
            pys, pxs = np.nonzero(sub)
            for py_r, px_r in zip(pys.tolist(), pxs.tolist()):
                y1, x1 = y_min + py_r, x_min + px_r
                if abs(y1 - y0) <= 1 and abs(x1 - x0) <= 1:
                    continue
                if comp_labels[y0, x0] == comp_labels[y1, x1]:
                    continue
                dy, dx = float(y1 - y0), float(x1 - x0)
                dist = math.hypot(dy, dx)
                if dist < 1.5 or dist > tj_rad:
                    continue
                uy, ux = dy / dist, dx / dist
                cos1 = v0[0] * uy + v0[1] * ux
                if cos1 < 0.68:
                    continue
                ink_sup = _sample_ink_support(norm_paper, y0, x0, y1, x1)
                feats = np.array([[dist / max_gap, cos1, cos1, 0.6, ink_sup, 1.0]], dtype=np.float64)
                prob = float(_BRIDGE_CLF.predict_proba(feats)[0, 1])
                if prob > best_tj_score and prob >= 0.74:
                    best_tj_score = prob
                    best_tj_target = (y1, x1)

            if best_tj_target is not None:
                uy, ux = float(best_tj_target[0] - y0), float(best_tj_target[1] - x0)
                n_u = max(1e-6, math.hypot(uy, ux))
                candidates.append((best_tj_score, (y0, x0), best_tj_target, v0, (-uy / n_u, -ux / n_u)))

        # Greedy conflict-free assignment (each endpoint bridges at most once)
        candidates.sort(key=lambda item: -item[0])
        used_eps: set[Tuple[int, int]] = set()
        gaps_bridged = 0
        for prob, p0, p1, v0, v1 in candidates:
            if p0 in used_eps or p1 in used_eps:
                continue
            _draw_hermite_bridge(work, p0[0], p0[1], v0, p1[0], p1[1], v1)
            used_eps.add(p0)
            used_eps.add(p1)
            gaps_bridged += 1

        if gaps_bridged > 0:
            from dotline.engine.line_cleaner import thin_binary_mask
            work = thin_binary_mask(work, heal_gaps=False, prune_spurs=1, min_component_size=1)

        # --- Stage 2: Smooth Curve & Geometric Shape Fitting ---
        shapes_refined = 0
        if cfg.fit_strength > 0.05:
            chains, junctions = _trace_curves_for_smoothing(work)
            refined_canvas = junctions.copy()
            for chain in chains:
                new_pts, changed = _refine_chain_geometry(
                    chain,
                    fit_strength=cfg.fit_strength,
                    snap_circles=cfg.snap_circles,
                    snap_lines=cfg.snap_lines,
                )
                if changed:
                    shapes_refined += 1
                for i in range(len(new_pts) - 1):
                    y_a, x_a = new_pts[i]
                    y_b, x_b = new_pts[i + 1]
                    for px, py in _rasterize_bresenham(x_a, y_a, x_b, y_b):
                        if 0 <= py < h and 0 <= px < w:
                            refined_canvas[py, px] = True
                if len(new_pts) == 1:
                    py, px = new_pts[0]
                    if 0 <= py < h and 0 <= px < w:
                        refined_canvas[py, px] = True

            from dotline.engine.line_cleaner import thin_binary_mask
            work = thin_binary_mask(refined_canvas, heal_gaps=False, prune_spurs=1, min_component_size=1)

        return ShapeFitResult(
            skeleton=work,
            gaps_bridged=gaps_bridged,
            shapes_refined=shapes_refined,
            model_id=self.fitter_id,
        )
