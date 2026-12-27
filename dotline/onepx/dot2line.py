"""Modular Dotted (1-on / 1-off) -> Strict 1-Px Continuous Line converter.

Reconstructs 1-on/1-off dotted artwork (cardinal, diagonal, or knight-step +/-2 offsets)
into a continuous, strictly 1-px wide binary line at the exact input W x H resolution:
- Zero resizing, zero blur, zero dilation, zero morphological close.
- 100% original dots preserved.
- Parallel dotted lines 2 px apart never merge across cross-rungs.
"""

from __future__ import annotations

import io
import math
from collections import deque
from typing import Any, Dict, List, Set, Tuple

import cv2
import numpy as np
from PIL import Image

N8: List[Tuple[int, int]] = [
    (-1, 0),   # 0: N
    (-1, 1),   # 1: NE
    (0, 1),    # 2: E
    (1, 1),    # 3: SE
    (1, 0),    # 4: S
    (1, -1),   # 5: SW
    (0, -1),   # 6: W
    (-1, -1),  # 7: NW
]

N8_DYDX_ONLY: List[Tuple[int, int]] = [
    (-1, 0), (1, 0), (0, -1), (0, 1),
    (-1, -1), (-1, 1), (1, -1), (1, 1),
]


def decode_grayscale_exact(raw_bytes: bytes) -> Tuple[np.ndarray, int, int]:
    """Decode BMP/PNG/JPG bytes to exact WxH uint8 grayscale without EXIF rotation or scaling."""
    if not raw_bytes:
        raise ValueError("Empty image payload.")
    img = Image.open(io.BytesIO(raw_bytes))
    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        gray = np.array(Image.alpha_composite(bg, rgba).convert("L"), dtype=np.uint8)
    else:
        gray = np.array(img.convert("L"), dtype=np.uint8)
    h, w = gray.shape
    return gray, w, h


def binarize_dotted_bytes(raw_bytes: bytes) -> Tuple[np.ndarray, int, int]:
    """Binarize image bytes with Otsu thresholding (dot=1, background=0; zero blur/morph)."""
    gray, w, h = decode_grayscale_exact(raw_bytes)
    if gray.size == 0 or int(gray.min()) == int(gray.max()):
        return np.zeros((h, w), dtype=np.uint8), w, h
    _, bw = cv2.threshold(gray, 0, 1, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    return bw.astype(np.uint8), w, h


def is_valid_dotted_input(bw: np.ndarray) -> Tuple[bool, str]:
    """Verify input represents dotted line art rather than continuous solid/thick strokes.

    Strict 1-on/1-off dotted inputs (all 1x1 dots) pass immediately; real-world
    Jacquard dotted CAD exports containing occasional 2-6 px touching dot clusters
    (with no long continuous strokes) are also accepted and reconstructed cleanly.
    """
    total_dots = int(np.count_nonzero(bw == 1))
    if total_dots == 0:
        return False, "Input image contains 0 foreground dots (cannot reconstruct dotted lines)."

    n_lbl, _, stats, _ = cv2.connectedComponentsWithStats(bw.astype(np.uint8), connectivity=8)
    if n_lbl <= 1:
        return False, "Input image contains 0 foreground components."

    areas = stats[1:, cv2.CC_STAT_AREA]
    max_area = int(areas.max())
    median_area = float(np.median(areas))
    large_px = int(areas[areas > 8].sum())
    pct_large = (100.0 * large_px / total_dots) if total_dots > 0 else 100.0

    if max_area > 18 or median_area > 2.5 or pct_large > 15.0:
        return (
            False,
            f"Not a dotted line input: continuous/solid strokes detected "
            f"(largest cluster {max_area} px, {pct_large:.1f}% pixels in >8-px strokes).",
        )
    return True, "ok"


def _candidate_bridge_pixels(y0: int, x0: int, y1: int, x1: int) -> List[Tuple[int, int]]:
    """Return candidate gap pixel(s) between two Chebyshev-distance-2 dots."""
    dy = y1 - y0
    dx = x1 - x0
    ady, adx = abs(dy), abs(dx)
    if ady in (0, 2) and adx in (0, 2):
        return [(y0 + dy // 2, x0 + dx // 2)]
    if adx == 2 and ady == 1:
        sx = 1 if dx > 0 else -1
        return [(y0, x0 + sx), (y1, x0 + sx)]
    if ady == 2 and adx == 1:
        sy = 1 if dy > 0 else -1
        return [(y0 + sy, x0), (y0 + sy, x1)]
    return []


def _edge_geom(y0: int, x0: int, y1: int, x1: int) -> Tuple[float, bool, float, float]:
    dx = float(x1 - x0)
    dy = float(y1 - y0)
    euclid = math.hypot(dx, dy)
    is_knight = (abs(int(dx)) + abs(int(dy))) == 3
    return euclid, is_knight, dx / euclid, dy / euclid


def _unit_vec(pts: List[Tuple[int, int]], u: int, v: int) -> Tuple[float, float]:
    y0, x0 = pts[u]
    y1, x1 = pts[v]
    dx = float(x1 - x0)
    dy = float(y1 - y0)
    n = math.hypot(dx, dy)
    return (dx / n, dy / n) if n > 1e-9 else (0.0, 0.0)


def _angle_deg(pts: List[Tuple[int, int]], center: int, a: int, b: int) -> float:
    vx1, vy1 = _unit_vec(pts, center, a)
    vx2, vy2 = _unit_vec(pts, center, b)
    c = max(-1.0, min(1.0, vx1 * vx2 + vy1 * vy2))
    return math.degrees(math.acos(c))


def _closes_short_cycle(adj: List[Set[int]], u: int, v: int, max_cycle_nodes: int = 4) -> bool:
    """True if edge `(u, v)` closes a triangle or chordless 4-cycle."""
    if v in adj[u]:
        return True
    if adj[u] & adj[v]:
        return True
    if max_cycle_nodes >= 4:
        for nb_u in adj[u]:
            if adj[nb_u] & adj[v]:
                return True
    return False


def _find_raw_short_cycle_suppressed_edges(
    pts: List[Tuple[int, int]],
    raw_edges: List[Tuple[int, int]],
    scores: Dict[Tuple[int, int], Tuple[float, ...]],
) -> Set[Tuple[int, int]]:
    """Suppress weak cross-edges inside raw triangles & 4-cycles (parallel lines 2 px apart)."""
    n = len(pts)
    raw_adj: List[Set[int]] = [set() for _ in range(n)]
    for u, v in raw_edges:
        raw_adj[u].add(v)
        raw_adj[v].add(u)

    def ek(a: int, b: int) -> Tuple[int, int]:
        return (a, b) if a < b else (b, a)

    suppressed: Set[Tuple[int, int]] = set()

    for u, v in raw_edges:
        common = raw_adj[u] & raw_adj[v]
        for w in common:
            if not (u < v < w):
                continue
            tri = [ek(u, v), ek(v, w), ek(u, w)]
            suppressed.add(min(tri, key=lambda e: scores[e]))

    # Scan 4-cycles in raw_adj (including staggered/chorded parallel quads) to suppress cross-rungs
    seen_c4: Set[Tuple[int, int, int, int]] = set()
    for a in range(n):
        nbrs_a = sorted(raw_adj[a])
        for i_idx in range(len(nbrs_a)):
            b = nbrs_a[i_idx]
            for j_idx in range(i_idx + 1, len(nbrs_a)):
                d = nbrs_a[j_idx]
                common_bd = raw_adj[b] & raw_adj[d]
                for c in common_bd:
                    if c == a:
                        continue
                    canon = tuple(sorted((a, b, c, d)))
                    if canon in seen_c4:
                        continue
                    seen_c4.add(canon)
                    e_ab, e_bc, e_cd, e_da = ek(a, b), ek(b, c), ek(c, d), ek(d, a)
                    pair1_score = (
                        scores[e_ab][0] + scores[e_cd][0],
                        scores[e_ab][1] + scores[e_cd][1],
                        scores[e_ab][2] + scores[e_cd][2],
                    )
                    pair2_score = (
                        scores[e_bc][0] + scores[e_da][0],
                        scores[e_bc][1] + scores[e_da][1],
                        scores[e_bc][2] + scores[e_da][2],
                    )
                    if pair1_score > pair2_score:
                        suppressed.add(e_bc)
                        suppressed.add(e_da)
                    elif pair2_score > pair1_score:
                        suppressed.add(e_ab)
                        suppressed.add(e_cd)
                    elif scores[e_ab] != scores[e_cd] or scores[e_bc] != scores[e_da]:
                        # Side-vertex bowtie: two collinear rail edges belong to opposite pairs,
                        # so suppress ONLY the weakest edge from each pair (preserving both rails).
                        suppressed.add(min((e_ab, e_cd), key=lambda e: scores[e]))
                        suppressed.add(min((e_bc, e_da), key=lambda e: scores[e]))
                    else:
                        len1 = math.hypot(pts[a][0] - pts[b][0], pts[a][1] - pts[b][1]) + math.hypot(
                            pts[c][0] - pts[d][0], pts[c][1] - pts[d][1]
                        )
                        len2 = math.hypot(pts[b][0] - pts[c][0], pts[b][1] - pts[c][1]) + math.hypot(
                            pts[d][0] - pts[a][0], pts[d][1] - pts[a][1]
                        )
                        if len1 <= len2:
                            suppressed.add(e_bc)
                            suppressed.add(e_da)
                        else:
                            suppressed.add(e_ab)
                            suppressed.add(e_cd)

    return suppressed


def _cand_forms_2x2(bw: np.ndarray, by: int, bx: int, h: int, w: int) -> bool:
    bw[by, bx] = 1
    hit = any(
        0 <= qy and qy + 1 < h and 0 <= qx and qx + 1 < w and int(bw[qy : qy + 2, qx : qx + 2].sum()) == 4
        for qy in (by - 1, by)
        for qx in (bx - 1, bx)
    )
    bw[by, bx] = 0
    return hit


def build_and_prune_dot_graph(bw: np.ndarray) -> Tuple[List[Tuple[int, int]], List[Tuple[int, int]], List[int], int]:
    """Build Chebyshev-2 dot/cluster graph and prune to true stroke edges and real >60-deg junctions."""
    h, w = bw.shape
    n_cl_lbl, cl_lbl, cl_stats, _ = cv2.connectedComponentsWithStats(bw.astype(np.uint8), connectivity=8)
    n_cl = max(0, int(n_cl_lbl) - 1)

    ys, xs = np.nonzero(bw == 1)
    pts: List[Tuple[int, int]] = list(zip(ys.tolist(), xs.tolist()))
    pt_to_id: Dict[Tuple[int, int], int] = {pt: i for i, pt in enumerate(pts)}
    n = len(pts)

    pt_cluster = [int(cl_lbl[y, x]) - 1 for y, x in pts]
    cl_cent: List[Tuple[float, float]] = [
        (
            float(cl_stats[c + 1, cv2.CC_STAT_TOP] + (cl_stats[c + 1, cv2.CC_STAT_HEIGHT] - 1) * 0.5),
            float(cl_stats[c + 1, cv2.CC_STAT_LEFT] + (cl_stats[c + 1, cv2.CC_STAT_WIDTH] - 1) * 0.5),
        )
        for c in range(n_cl)
    ]

    # Pick single best (cleanest non-2x2, shortest) pixel bridge per pair of distinct micro-clusters
    work_bw = bw.copy()
    pair_best: Dict[Tuple[int, int], Tuple[Tuple[int, float, int], Tuple[int, int]]] = {}

    for u, (y0, x0) in enumerate(pts):
        cu = pt_cluster[u]
        for dy in range(-2, 3):
            for dx in range(-2, 3):
                if max(abs(dy), abs(dx)) != 2:
                    continue
                ny, nx = y0 + dy, x0 + dx
                v = pt_to_id.get((ny, nx))
                if v is None or v <= u:
                    continue
                cv_id = pt_cluster[v]
                if cu == cv_id:
                    continue
                cands = _candidate_bridge_pixels(y0, x0, ny, nx)
                valid_cands = [(by, bx) for by, bx in cands if 0 <= by < h and 0 <= bx < w and work_bw[by, bx] == 0]
                if not valid_cands:
                    continue
                clean_2x2 = 1 if any(not _cand_forms_2x2(work_bw, by, bx, h, w) for by, bx in valid_cands) else 0
                euclid, _, _, _ = _edge_geom(y0, x0, ny, nx)
                deg_u = sum(1 for ddy, ddx in N8_DYDX_ONLY if 0 <= y0 + ddy < h and 0 <= x0 + ddx < w and work_bw[y0 + ddy, x0 + ddx] == 1)
                deg_v = sum(1 for ddy, ddx in N8_DYDX_ONLY if 0 <= ny + ddy < h and 0 <= nx + ddx < w and work_bw[ny + ddy, nx + ddx] == 1)
                sc = (clean_2x2, -round(euclid, 4), -(deg_u + deg_v))
                pair = (cu, cv_id) if cu < cv_id else (cv_id, cu)
                e_uv = (u, v) if u < v else (v, u)
                if pair not in pair_best or sc > pair_best[pair][0]:
                    pair_best[pair] = (sc, e_uv)

    raw_cl_adj: List[Set[int]] = [set() for _ in range(n_cl)]
    raw_cl_edges = list(pair_best.keys())
    for ca, cb in raw_cl_edges:
        raw_cl_adj[ca].add(cb)
        raw_cl_adj[cb].add(ca)

    use_cluster_geom = n_cl < n
    geom_pts = cl_cent if use_cluster_geom else pts
    col_cos_min = 0.72 if use_cluster_geom else 0.76

    cl_scores: Dict[Tuple[int, int], Tuple[float, ...]] = {}
    for ca, cb in raw_cl_edges:
        u, v = pair_best[(ca, cb)][1]
        euclid, is_knight, _, _ = _edge_geom(pts[u][0], pts[u][1], pts[v][0], pts[v][1])
        _, _, ux, uy = _edge_geom(geom_pts[ca][0], geom_pts[ca][1], geom_pts[cb][0], geom_pts[cb][1])
        best_cu = -1.0
        for na in raw_cl_adj[ca]:
            if na == cb:
                continue
            _, _, vx, vy = _edge_geom(geom_pts[na][0], geom_pts[na][1], geom_pts[ca][0], geom_pts[ca][1])
            best_cu = max(best_cu, ux * vx + uy * vy)
        best_cv = -1.0
        for nb in raw_cl_adj[cb]:
            if nb == ca:
                continue
            _, _, vx, vy = _edge_geom(geom_pts[cb][0], geom_pts[cb][1], geom_pts[nb][0], geom_pts[nb][1])
            best_cv = max(best_cv, ux * vx + uy * vy)

        col_hits = int(best_cu >= col_cos_min) + int(best_cv >= col_cos_min)
        non_knight_pref = 0 if is_knight else 1
        cos_sum = round(max(0.0, best_cu) + max(0.0, best_cv), 4)
        cl_scores[(ca, cb)] = (float(col_hits), float(non_knight_pref), cos_sum, -euclid)

    suppressed_cl = _find_raw_short_cycle_suppressed_edges(geom_pts, raw_cl_edges, cl_scores)
    kept_cl_adj: List[Set[int]] = [set() for _ in range(n_cl)]
    kept_edges: List[Tuple[int, int]] = []

    def can_accept_cl(c_node: int, other: int) -> bool:
        deg = len(kept_cl_adj[c_node])
        if deg < 2:
            if deg == 1:
                existing = next(iter(kept_cl_adj[c_node]))
                if _angle_deg(geom_pts, c_node, existing, other) < 42.0:
                    return False
            return True
        if deg >= 4:
            return False
        return all(_angle_deg(geom_pts, c_node, nb, other) > 60.0 for nb in kept_cl_adj[c_node])

    for ca, cb in sorted(raw_cl_edges, key=lambda e: cl_scores[e], reverse=True):
        if (ca, cb) in suppressed_cl:
            continue
        if _closes_short_cycle(kept_cl_adj, ca, cb, max_cycle_nodes=4):
            continue
        if not (can_accept_cl(ca, cb) and can_accept_cl(cb, ca)):
            continue
        kept_cl_adj[ca].add(cb)
        kept_cl_adj[cb].add(ca)
        kept_edges.append(pair_best[(ca, cb)][1])

    cl_comp = [-1] * n_cl
    n_strokes = 0
    for start in range(n_cl):
        if cl_comp[start] != -1:
            continue
        q = deque([start])
        cl_comp[start] = n_strokes
        while q:
            c = q.popleft()
            for nb in kept_cl_adj[c]:
                if cl_comp[nb] == -1:
                    cl_comp[nb] = n_strokes
                    q.append(nb)
        n_strokes += 1

    comp_id = [cl_comp[pt_cluster[i]] for i in range(n)]
    return pts, kept_edges, comp_id, n_strokes


def _point_to_segment_dist(py: float, px: float, y0: float, x0: float, y1: float, x1: float) -> float:
    vx, vy = x1 - x0, y1 - y0
    l2 = vx * vx + vy * vy
    if l2 <= 1e-9:
        return math.hypot(py - y0, px - x0)
    t = max(0.0, min(1.0, ((px - x0) * vx + (py - y0) * vy) / l2))
    return math.hypot(py - (y0 + t * vy), px - (x0 + t * vx))


def _ring8_components(win3x3: np.ndarray) -> Tuple[int, int]:
    """Count 8-connected components and ON neighbors inside 3x3 ring excluding center."""
    rim_coords = [(0, 1), (0, 2), (1, 2), (2, 2), (2, 1), (2, 0), (1, 0), (0, 0)]
    on_idx = [i for i, (ry, rx) in enumerate(rim_coords) if int(win3x3[ry, rx]) == 1]
    deg = len(on_idx)
    if deg == 0:
        return 0, 0
    seen: Set[int] = set()
    comps = 0
    for start in on_idx:
        if start in seen:
            continue
        comps += 1
        st = [start]
        seen.add(start)
        while st:
            u = st.pop()
            ry, rx = rim_coords[u]
            for v in on_idx:
                if v not in seen:
                    vy, vx = rim_coords[v]
                    if abs(vy - ry) <= 1 and abs(vx - rx) <= 1:
                        seen.add(v)
                        st.append(v)
    return comps, deg


def _local_thick_cost(out: np.ndarray, ya: int, yb: int, xa: int, xb: int) -> Tuple[int, int, int]:
    patch = out[ya:yb, xa:xb]
    ph, pw = patch.shape
    blocks = (
        int(np.count_nonzero((patch[:-1, :-1] + patch[:-1, 1:] + patch[1:, :-1] + patch[1:, 1:]) == 4))
        if (ph >= 2 and pw >= 2)
        else 0
    )
    pad = np.pad(patch, 1)
    P2, P3, P4, P5, P6, P7, P8, P9 = (
        pad[:-2, 1:-1], pad[:-2, 2:], pad[1:-1, 2:], pad[2:, 2:],
        pad[2:, 1:-1], pad[2:, :-2], pad[1:-1, :-2], pad[:-2, :-2],
    )
    nb = [P2, P3, P4, P5, P6, P7, P8, P9, P2]
    deg = sum(nb[:8])
    a8 = sum(((nb[i] == 0) & (nb[i + 1] == 1)).astype(np.int32) for i in range(8))
    jm = (patch == 1) & (a8 >= 3)
    ys, xs = np.nonzero((patch == 1) & (deg >= 3) & (~jm))
    for yy, xx in zip(ys.tolist(), xs.tolist()):
        if _ring8_components(pad[yy : yy + 3, xx : xx + 3])[0] >= 3:
            jm[yy, xx] = True
    jpad = np.pad(jm.astype(np.uint8), 1)
    near_j = sum(jpad[1 + dy : ph + 1 + dy, 1 + dx : pw + 1 + dx] for dy in (-1, 0, 1) for dx in (-1, 0, 1)) > 0
    thick = int(np.count_nonzero((patch == 1) & (deg > 2) & (~near_j)))
    excess = int(deg[(patch == 1) & (~near_j) & (deg > 2)].sum() - 2 * thick)
    return (blocks, thick, excess)


def _refine_knight_bridges(
    bw: np.ndarray,
    out: np.ndarray,
    is_bridge: np.ndarray,
    owner: np.ndarray,
    pts: List[Tuple[int, int]],
    comp_id: List[int],
    knight_placed: List[Tuple[int, int, Tuple[int, int]]],
    cand_refcount: Dict[Tuple[int, int], int],
    max_passes: int = 4,
) -> None:
    """Flip 2-candidate knight bridges when the alternate candidate lowers local clump/degree cost."""
    h, w = bw.shape
    for _ in range(max_passes):
        flips = 0
        for idx, (u, v, cur) in enumerate(knight_placed):
            if cand_refcount.get(cur, 0) != 1 or bw[cur] == 1:
                continue
            y0, x0 = pts[u]
            y1, x1 = pts[v]
            cid = comp_id[u]
            cands = _candidate_bridge_pixels(y0, x0, y1, x1)
            if len(cands) != 2:
                continue
            alt = cands[1] if cands[0] == cur else cands[0]
            ay, ax = alt
            if not (0 <= ay < h and 0 <= ax < w) or out[ay, ax] == 1:
                continue
            touches_other = any(
                0 <= ay + dy < h and 0 <= ax + dx < w and out[ay + dy, ax + dx] == 1 and owner[ay + dy, ax + dx] != cid
                for dy, dx in N8_DYDX_ONLY
            )
            if touches_other:
                continue

            ya, yb = max(0, min(cur[0], ay) - 3), min(h, max(cur[0], ay) + 4)
            xa, xb = max(0, min(cur[1], ax) - 3), min(w, max(cur[1], ax) + 4)
            c_cur = _local_thick_cost(out, ya, yb, xa, xb)
            out[cur] = 0
            is_bridge[cur] = False
            owner[cur] = -1
            out[ay, ax] = 1
            is_bridge[ay, ax] = True
            owner[ay, ax] = cid
            c_alt = _local_thick_cost(out, ya, yb, xa, xb)
            if c_alt < c_cur:
                cand_refcount[cur] -= 1
                cand_refcount[alt] = cand_refcount.get(alt, 0) + 1
                knight_placed[idx] = (u, v, alt)
                flips += 1
            else:
                out[ay, ax] = 0
                is_bridge[ay, ax] = False
                owner[ay, ax] = -1
                out[cur] = 1
                is_bridge[cur] = True
                owner[cur] = cid
        if flips == 0:
            break


def bridge_edges_safely(
    bw: np.ndarray,
    pts: List[Tuple[int, int]],
    kept_edges: List[Tuple[int, int]],
    comp_id: List[int],
) -> Tuple[np.ndarray, np.ndarray, List[Tuple[int, int]]]:
    """Place 1 safe bridge pixel per kept edge without 8-touching another stroke component."""
    h, w = bw.shape
    out = bw.copy()
    is_bridge = np.zeros((h, w), dtype=bool)
    owner = np.full((h, w), -1, dtype=np.int32)
    for i, (y, x) in enumerate(pts):
        owner[y, x] = comp_id[i]

    unbridged_gaps: List[Tuple[int, int]] = []
    knight_placed: List[Tuple[int, int, Tuple[int, int]]] = []
    cand_refcount: Dict[Tuple[int, int], int] = {}

    def _edge_is_knight(edge: Tuple[int, int]) -> int:
        y0, x0 = pts[edge[0]]
        y1, x1 = pts[edge[1]]
        return 1 if (abs(y1 - y0) + abs(x1 - x0)) == 3 else 0

    for u, v in sorted(kept_edges, key=_edge_is_knight):
        y0, x0 = pts[u]
        y1, x1 = pts[v]
        cid = comp_id[u]
        cands = _candidate_bridge_pixels(y0, x0, y1, x1)

        safe_cands: List[Tuple[Tuple[int, int], Tuple[int, int, int, float]]] = []
        for by, bx in cands:
            if not (0 <= by < h and 0 <= bx < w):
                continue
            if out[by, bx] == 1:
                if owner[by, bx] == cid:
                    safe_cands.append(((by, bx), (0, 0, 0, -1.0)))
                continue

            touches_other = False
            same_nbs = 0
            bump_over2 = 0
            for dy, dx in N8_DYDX_ONLY:
                ny, nx = by + dy, bx + dx
                if 0 <= ny < h and 0 <= nx < w and out[ny, nx] == 1:
                    nb_own = int(owner[ny, nx])
                    if nb_own != -1 and nb_own != cid:
                        touches_other = True
                        break
                    same_nbs += 1
                    nb_deg = sum(
                        1
                        for ddy, ddx in N8_DYDX_ONLY
                        if 0 <= ny + ddy < h and 0 <= nx + ddx < w and out[ny + ddy, nx + ddx] == 1
                    )
                    if nb_deg >= 2 and (ny, nx) != (y0, x0) and (ny, nx) != (y1, x1):
                        bump_over2 += 1
            if touches_other:
                continue

            forms_2x2 = 0
            out[by, bx] = 1
            for qy in (by - 1, by):
                for qx in (bx - 1, bx):
                    if 0 <= qy and qy + 1 < h and 0 <= qx and qx + 1 < w:
                        if int(out[qy : qy + 2, qx : qx + 2].sum()) == 4:
                            forms_2x2 += 1
            out[by, bx] = 0

            dist_line = _point_to_segment_dist(float(by), float(bx), float(y0), float(x0), float(y1), float(x1))
            score = (forms_2x2, bump_over2, max(0, same_nbs - 2), dist_line)
            safe_cands.append(((by, bx), score))

        if not safe_cands:
            unbridged_gaps.append(((x0 + x1) // 2, (y0 + y1) // 2))
            continue

        best_by, best_bx = min(safe_cands, key=lambda item: item[1])[0]
        if out[best_by, best_bx] == 0:
            out[best_by, best_bx] = 1
            is_bridge[best_by, best_bx] = True
            owner[best_by, best_bx] = cid
        cand_refcount[(best_by, best_bx)] = cand_refcount.get((best_by, best_bx), 0) + 1
        if abs(y1 - y0) + abs(x1 - x0) == 3 and len(cands) == 2:
            knight_placed.append((u, v, (best_by, best_bx)))

    _refine_knight_bridges(bw, out, is_bridge, owner, pts, comp_id, knight_placed, cand_refcount)
    return out, is_bridge, unbridged_gaps


def enforce_strict_1px_bridges_only(out: np.ndarray, orig_bw: np.ndarray, is_bridge: np.ndarray) -> np.ndarray:
    """Remove redundant L-corner / 2x2 bridge pixels only; never delete an original input dot."""
    h, w = out.shape
    work = out.copy()
    bridge_mask = is_bridge.copy()
    changed = True
    while changed:
        changed = False
        by_ys, by_xs = np.nonzero(bridge_mask & (work == 1))
        for y, x in zip(by_ys.tolist(), by_xs.tolist()):
            if orig_bw[y, x] == 1:
                continue
            win = np.zeros((3, 3), dtype=np.uint8)
            y0, y1 = max(0, y - 1), min(h, y + 2)
            x0, x1 = max(0, x - 1), min(w, x + 2)
            win[(y0 - (y - 1)) : (y1 - (y - 1)), (x0 - (x - 1)) : (x1 - (x - 1))] = work[y0:y1, x0:x1]

            comps, deg = _ring8_components(win)
            if deg < 2 or comps != 1:
                continue

            N, E, S, W_n = int(win[0, 1]), int(win[1, 2]), int(win[2, 1]), int(win[1, 0])
            is_l_corner = (N and E) or (E and S) or (S and W_n) or (W_n and N)
            in_2x2 = (
                (N and int(win[0, 2]) and E)
                or (E and int(win[2, 2]) and S)
                or (S and int(win[2, 0]) and W_n)
                or (W_n and int(win[0, 0]) and N)
            )
            if is_l_corner or in_2x2:
                work[y, x] = 0
                bridge_mask[y, x] = False
                changed = True

    return work


def run_strict_checks(
    orig_bw: np.ndarray,
    out_bw: np.ndarray,
    n_strokes_before: int,
    unbridged_gaps: List[Tuple[int, int]],
    expected_size: Tuple[int, int],
) -> Dict[str, Any]:
    """Verify exact dot preservation, zero 2x2 blocks, zero stroke merges, and exact dimensions."""
    h, w = out_bw.shape
    orig_count = int(np.count_nonzero(orig_bw == 1))
    preserved_count = int(np.count_nonzero((orig_bw == 1) & (out_bw == 1)))
    preserved_pct = (100.0 * preserved_count / orig_count) if orig_count > 0 else 100.0
    added_pixels = int(np.count_nonzero((orig_bw == 0) & (out_bw == 1)))

    if h >= 2 and w >= 2:
        sums2x2 = (
            out_bw[:-1, :-1].astype(np.uint8)
            + out_bw[:-1, 1:].astype(np.uint8)
            + out_bw[1:, :-1].astype(np.uint8)
            + out_bw[1:, 1:].astype(np.uint8)
        )
        blocks_2x2 = int(np.count_nonzero(sums2x2 == 4))
    else:
        blocks_2x2 = 0

    pad = np.pad(out_bw, 1)
    P2, P3, P4, P5, P6, P7, P8, P9 = (
        pad[:-2, 1:-1], pad[:-2, 2:], pad[1:-1, 2:], pad[2:, 2:],
        pad[2:, 1:-1], pad[2:, :-2], pad[1:-1, :-2], pad[:-2, :-2],
    )
    nb_ring = [P2, P3, P4, P5, P6, P7, P8, P9, P2]
    deg = sum(nb_ring[:8])
    crossings_a8 = sum(((nb_ring[i] == 0) & (nb_ring[i + 1] == 1)).astype(np.int32) for i in range(8))

    junction_mask = (out_bw == 1) & (crossings_a8 >= 3)
    hi_ys, hi_xs = np.nonzero((out_bw == 1) & (deg >= 3) & (~junction_mask))
    for y, x in zip(hi_ys.tolist(), hi_xs.tolist()):
        comps, _ = _ring8_components(pad[y : y + 3, x : x + 3])
        if comps >= 3:
            junction_mask[y, x] = True

    j_pad = np.pad(junction_mask.astype(np.uint8), 1)
    near_junction = sum(j_pad[1 + dy : h + 1 + dy, 1 + dx : w + 1 + dx] for dy in (-1, 0, 1) for dx in (-1, 0, 1)) > 0
    non_junc_thick = int(np.count_nonzero((out_bw == 1) & (deg > 2) & (~near_junction)))

    n_after_lbl, _ = cv2.connectedComponents(out_bw.astype(np.uint8), connectivity=8)
    n_after = max(0, int(n_after_lbl) - 1)
    strokes_merged = max(0, int(n_strokes_before) - n_after)

    passed = (
        preserved_count == orig_count
        and blocks_2x2 == 0
        and strokes_merged == 0
        and (w, h) == expected_size
    )

    return {
        "original_dots": orig_count,
        "original_dots_preserved_pct": round(preserved_pct, 2),
        "added_pixels": added_pixels,
        "blocks_2x2": blocks_2x2,
        "non_junction_thick_pixels": non_junc_thick,
        "max_line_width": 1 if (blocks_2x2 == 0 and non_junc_thick == 0) else 2,
        "strokes_before": int(n_strokes_before),
        "components_after": n_after,
        "strokes_merged": strokes_merged,
        "unbridged_gaps_count": len(unbridged_gaps),
        "unbridged_gaps": [[int(x), int(y)] for x, y in unbridged_gaps],
        "size": [int(w), int(h)],
        "passed": bool(passed),
    }


def convert_dotted_array_to_1px(orig_bw: np.ndarray) -> Tuple[np.ndarray, Dict[str, Any]]:
    """Reconstruct a binary 1-on/1-off dotted array into a continuous 1-px array + check report."""
    h, w = orig_bw.shape
    pts, kept_edges, comp_id, n_strokes = build_and_prune_dot_graph(orig_bw)
    bridged, is_bridge, unbridged_gaps = bridge_edges_safely(orig_bw, pts, kept_edges, comp_id)
    cleaned = enforce_strict_1px_bridges_only(bridged, orig_bw, is_bridge)
    report = run_strict_checks(orig_bw, cleaned, n_strokes, unbridged_gaps, expected_size=(w, h))
    return cleaned.astype(np.uint8), report


def convert_dotted_bytes_to_1px(raw_bytes: bytes) -> Dict[str, Any]:
    """Full byte-in -> grid-out dotted conversion pipeline with validation."""
    bw, w, h = binarize_dotted_bytes(raw_bytes)
    ok_dot, reason = is_valid_dotted_input(bw)
    if not ok_dot:
        return {
            "ok": False,
            "warning": reason,
            "width": w,
            "height": h,
        }

    out_bw, report = convert_dotted_array_to_1px(bw)
    if not report["passed"]:
        return {
            "ok": False,
            "warning": "Strict 1-px topology validation failed on reconstructed dotted image.",
            "width": w,
            "height": h,
            "report": report,
        }

    return {
        "ok": True,
        "grid": out_bw,
        "orig_bw": bw,
        "width": w,
        "height": h,
        "report": report,
    }


def _relax_and_resample_skeleton(
    skel: np.ndarray,
    target_w: int,
    target_h: int,
    smooth_strength: float = 0.45,
) -> np.ndarray:
    """Apply topology-preserving Laplacian smoothing to deg-2 curve nodes and scale edges via Bresenham."""
    from dotline.engine.geometry import rasterize_bresenham

    src_h, src_w = skel.shape
    work = (skel > 0).astype(np.uint8)
    ys, xs = np.nonzero(work == 1)
    if ys.size == 0:
        return np.zeros((target_h, target_w), dtype=np.uint8)

    pts_idx = np.full((src_h, src_w), -1, dtype=np.int32)
    pts = list(zip(xs.tolist(), ys.tolist()))  # (x, y)
    for i, (x, y) in enumerate(pts):
        pts_idx[y, x] = i

    adj: List[List[int]] = [[] for _ in pts]
    edges: List[Tuple[int, int]] = []
    for i, (x, y) in enumerate(pts):
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                if dy == 0 and dx == 0:
                    continue
                ny, nx = y + dy, x + dx
                if 0 <= ny < src_h and 0 <= nx < src_w:
                    j = int(pts_idx[ny, nx])
                    if j >= 0:
                        adj[i].append(j)
                        if i < j:
                            edges.append((i, j))

    # Label connected components to guard against pushing deg-2 points across parallel 2-px gaps
    _, comp_lbl = cv2.connectedComponents(work, connectivity=8)

    fx = np.array([float(p[0]) for p in pts], dtype=np.float64)
    fy = np.array([float(p[1]) for p in pts], dtype=np.float64)
    alpha = float(np.clip(smooth_strength, 0.0, 1.0)) * 0.48
    n_passes = 2 if alpha > 0.05 else 0

    for _ in range(n_passes):
        nx_f = fx.copy()
        ny_f = fy.copy()
        for i, nbrs in enumerate(adj):
            if len(nbrs) != 2:
                continue
            a, b = nbrs[0], nbrs[1]
            cand_x = fx[i] + alpha * (0.5 * (fx[a] + fx[b]) - fx[i])
            cand_y = fy[i] + alpha * (0.5 * (fy[a] + fy[b]) - fy[i])
            ix = int(round(cand_x))
            iy = int(round(cand_y))
            if not (0 <= ix < src_w and 0 <= iy < src_h):
                continue
            my_cid = int(comp_lbl[pts[i][1], pts[i][0]])
            y0, y1 = max(0, iy - 1), min(src_h, iy + 2)
            x0, x1 = max(0, ix - 1), min(src_w, ix + 2)
            patch = comp_lbl[y0:y1, x0:x1]
            if np.any((patch > 0) & (patch != my_cid)):
                continue
            nx_f[i] = cand_x
            ny_f[i] = cand_y
        fx, fy = nx_f, ny_f

    sx = (target_w - 1) / max(1, src_w - 1) if target_w != src_w else 1.0
    sy = (target_h - 1) / max(1, src_h - 1) if target_h != src_h else 1.0

    out = np.zeros((target_h, target_w), dtype=np.uint8)
    for i, nbrs in enumerate(adj):
        if len(nbrs) == 0:
            tx = max(0, min(target_w - 1, int(round(fx[i] * sx))))
            ty = max(0, min(target_h - 1, int(round(fy[i] * sy))))
            out[ty, tx] = 1

    for i, j in edges:
        x0 = max(0, min(target_w - 1, int(round(fx[i] * sx))))
        y0 = max(0, min(target_h - 1, int(round(fy[i] * sy))))
        x1 = max(0, min(target_w - 1, int(round(fx[j] * sx))))
        y1 = max(0, min(target_h - 1, int(round(fy[j] * sy))))
        for bx, by in rasterize_bresenham(x0, y0, x1, y1):
            if 0 <= bx < target_w and 0 <= by < target_h:
                out[by, bx] = 1
    return out


def polish_dotted_to_smooth_1px(
    image_or_bytes: Any,
    target_width: int | None = None,
    target_height: int | None = None,
    smooth_strength: float = 0.45,
    strip_l_corners: bool = True,
    connectivity: int = 8,
    prune_tiny_spurs: bool = True,
) -> Dict[str, Any]:
    """Reconstruct a dotted image and polish it into a strict smooth 1-px single line.

    1) Otsu-binarize at exact source WxH (no blur/dilate) and validate dotted input.
    2) Safe graph bridging (zero parallel-line merging).
    3) Release dot lock to strip 90-deg L-corners & 2-px clusters via `enforce_strict_1px`.
    4) Topology-preserving Laplacian curve relaxation + AA-free Bresenham resample to `(target_width, target_height)`.
    """
    from dotline.onepx.pipeline import enforce_strict_1px, prune_spurs

    if isinstance(image_or_bytes, (bytes, bytearray)):
        bw, src_w, src_h = binarize_dotted_bytes(bytes(image_or_bytes))
    else:
        arr = np.asarray(image_or_bytes, dtype=np.uint8)
        if arr.ndim == 3:
            gray = cv2.cvtColor(arr[:, :, :3], cv2.COLOR_RGB2GRAY)
        else:
            gray = arr
        src_h, src_w = gray.shape
        if gray.size == 0 or int(gray.min()) == int(gray.max()):
            bw = np.zeros((src_h, src_w), dtype=np.uint8)
        else:
            _, bw = cv2.threshold(gray, 0, 1, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
            bw = bw.astype(np.uint8)

    ok_dot, reason = is_valid_dotted_input(bw)
    if not ok_dot:
        return {"ok": False, "warning": reason, "width": src_w, "height": src_h}

    bridged, base_rep = convert_dotted_array_to_1px(bw)
    if not base_rep["passed"]:
        return {
            "ok": False,
            "warning": "Strict dot reconstruction check failed before polish.",
            "width": src_w,
            "height": src_h,
            "report": base_rep,
        }

    work = bridged.copy()
    if strip_l_corners:
        work = enforce_strict_1px(work > 0, connectivity=8).astype(np.uint8)
        if prune_tiny_spurs:
            work = prune_spurs(work > 0, max_spur_len=2).astype(np.uint8)
            work = enforce_strict_1px(work > 0, connectivity=8).astype(np.uint8)

    tw = int(target_width) if target_width else src_w
    th = int(target_height) if target_height else src_h
    tw = max(8, tw)
    th = max(8, th)

    if smooth_strength > 0.02 or tw != src_w or th != src_h:
        work = _relax_and_resample_skeleton(work, tw, th, smooth_strength=smooth_strength)

    conn = 4 if int(connectivity) == 4 else 8
    final_mask = enforce_strict_1px(work > 0, connectivity=conn) if (strip_l_corners or conn == 4) else (work > 0)
    final_bw = np.where(final_mask, np.uint8(1), np.uint8(0))

    # Measure final quality metrics on output canvas
    if th >= 2 and tw >= 2:
        sums2x2 = (
            final_bw[:-1, :-1].astype(np.uint8)
            + final_bw[:-1, 1:].astype(np.uint8)
            + final_bw[1:, :-1].astype(np.uint8)
            + final_bw[1:, 1:].astype(np.uint8)
        )
        blocks_2x2 = int(np.count_nonzero(sums2x2 == 4))
    else:
        blocks_2x2 = 0

    # Check non-junction pixels > 2 neighbors (at connectivity=8)
    pad = np.pad(final_bw, 1)
    P2, P3, P4, P5, P6, P7, P8, P9 = (
        pad[:-2, 1:-1], pad[:-2, 2:], pad[1:-1, 2:], pad[2:, 2:],
        pad[2:, 1:-1], pad[2:, :-2], pad[1:-1, :-2], pad[:-2, :-2],
    )
    nb_ring = [P2, P3, P4, P5, P6, P7, P8, P9, P2]
    deg = sum(nb_ring[:8])
    a8 = sum(((nb_ring[k] == 0) & (nb_ring[k + 1] == 1)).astype(np.int32) for k in range(8))
    jmask = (final_bw == 1) & (a8 >= 3)
    hi_ys, hi_xs = np.nonzero((final_bw == 1) & (deg >= 3) & (~jmask))
    for yy, xx in zip(hi_ys.tolist(), hi_xs.tolist()):
        if _ring8_components(pad[yy : yy + 3, xx : xx + 3])[0] >= 3:
            jmask[yy, xx] = True
    j_pad = np.pad(jmask.astype(np.uint8), 1)
    near_j = sum(j_pad[1 + dy : th + 1 + dy, 1 + dx : tw + 1 + dx] for dy in (-1, 0, 1) for dx in (-1, 0, 1)) > 0
    non_junc_thick = int(np.count_nonzero((final_bw == 1) & (deg > 2) & (~near_j)))
    n_after_lbl, _ = cv2.connectedComponents(final_bw, connectivity=8)
    n_after = max(0, int(n_after_lbl) - 1)

    thick_before = int(base_rep.get("non_junction_thick_pixels", 0))
    strokes_merged = max(0, int(base_rep["strokes_before"]) - n_after) if (tw == src_w and th == src_h) else 0

    return {
        "ok": True,
        "grid": final_bw,
        "width": tw,
        "height": th,
        "report": {
            "original_dots": base_rep["original_dots"],
            "blocks_2x2": blocks_2x2,
            "non_junction_thick_pixels": non_junc_thick,
            "l_corners_removed": max(0, thick_before - non_junc_thick),
            "max_line_width": 1 if (blocks_2x2 == 0 and (conn == 4 or non_junc_thick == 0)) else 2,
            "strokes_before": base_rep["strokes_before"],
            "components_after": n_after,
            "strokes_merged": strokes_merged,
            "smooth_1px_cells": int(np.count_nonzero(final_bw)),
            "connectivity": conn,
            "size": [tw, th],
        },
    }
