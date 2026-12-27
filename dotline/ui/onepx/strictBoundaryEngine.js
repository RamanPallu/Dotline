/**
 * StrictBoundaryEngine — Zero-dependency ES6 computational geometry module
 * for Jacquard textile CAD motifs.
 *
 * Matrix cell value conventions:
 *   0 = Interior / unassigned background cavity (ready for satin/twill weave fill)
 *   1 = Boundary / outline stroke
 *   2 = Exterior background after outer flood-fill
 *
 * Topological Duality in Discrete Grids (Kong & Rosenfeld Jordan Curve Theorem):
 *   Because pixels on a square Z^2 lattice touch either across shared edges
 *   (4-connected) or across shared corners (8-connected), a closed curve and any
 *   flood-fill separated by it MUST use complementary (dual) connectivities:
 *
 *   1. Mode "strict-4-connected" (4-wall <-> 8-fill or 4-fill):
 *      - The boundary is strictly 4-connected (no diagonal corner-to-corner jumps
 *        where two `1` pixels meet only across a corner).
 *      - Result: NEITHER a 4-way NOR an 8-way flood-fill can leak through the wall!
 *        Ideal when exporting 1-px contours into CAD packages whose flood-fill or
 *        satin/twill move step may step 8-diagonally across cells.
 *
 *   2. Mode "preserve-8-connected" (8-wall <-> 4-fill duality):
 *      - Original 8-connected diagonal outlines remain untouched so ultra-fine
 *        1-px sawtooth serration tips and diagonal curves keep their sharpest silhouette.
 *      - An 8-way flood-fill WOULD leak diagonally between `(x, y)` and `(x+1, y+1)`
 *        when `(x+1, y)` and `(x, y+1)` are 0.
 *      - By strictly pairing an 8-connected wall with a 4-connected flood-fill
 *        (either a 4-way exterior border flood marking outside cells as `2`, or a
 *        4-way interior seed flood inside `(1)`), NO orthogonal step can cross a
 *        diagonal wall, maintaining leak-free separation while retaining raw 1-px tips.
 */

const DIRS_4 = [
  [0, -1],
  [1, 0],
  [0, 1],
  [-1, 0],
];

const DIRS_8 = [
  [0, -1],
  [1, -1],
  [1, 0],
  [1, 1],
  [0, 1],
  [-1, 1],
  [-1, 0],
  [-1, -1],
];

// Order of the 8 neighbors in a 3x3 ring excluding center: [N, NE, E, SE, S, SW, W, NW]
// Wait: in local 3x3 coordinates (lx, ly in 0..2), center = (1, 1).
const RING_COORDS = [
  [1, 0], // 0: N (cardinal)
  [2, 0], // 1: NE (diag)
  [2, 1], // 2: E (cardinal)
  [2, 2], // 3: SE (diag)
  [1, 2], // 4: S (cardinal)
  [0, 2], // 5: SW (diag)
  [0, 1], // 6: W (cardinal)
  [0, 0], // 7: NW (diag)
];

function isFlatGrid(grid) {
  return Boolean(grid && !Array.isArray(grid) && typeof grid.length === "number");
}

function resolveDimensions(grid, width, height) {
  if (Array.isArray(grid)) {
    const h = height !== undefined ? Math.max(0, Math.round(height)) : grid.length;
    const w = width !== undefined ? Math.max(0, Math.round(width)) : (h > 0 && grid[0] ? grid[0].length : 0);
    return { w, h };
  }
  const w = Math.max(0, Math.round(width || 0));
  const h = Math.max(0, Math.round(height || 0));
  return { w, h };
}

export function createMatrix(width, height, fill = 0) {
  const w = Math.max(0, Math.round(width));
  const h = Math.max(0, Math.round(height));
  const out = new Array(h);
  for (let y = 0; y < h; y++) {
    const row = new Uint8Array(w);
    if (fill !== 0) row.fill(fill);
    out[y] = row;
  }
  return out;
}

export function toMatrix2D(grid, width, height) {
  const { w, h } = resolveDimensions(grid, width, height);
  const out = createMatrix(w, h, 0);
  if (!grid || w === 0 || h === 0) return out;
  if (Array.isArray(grid)) {
    for (let y = 0; y < h; y++) {
      const src = grid[y];
      const dst = out[y];
      if (!src) continue;
      for (let x = 0; x < w; x++) {
        dst[x] = src[x] ? Number(src[x]) : 0;
      }
    }
  } else {
    for (let y = 0; y < h; y++) {
      const off = y * w;
      const dst = out[y];
      for (let x = 0; x < w; x++) {
        dst[x] = grid[off + x] ? Number(grid[off + x]) : 0;
      }
    }
  }
  return out;
}

export function toFlatBuffer(matrix2d, width, height) {
  const { w, h } = resolveDimensions(matrix2d, width, height);
  const flat = new Uint8Array(w * h);
  if (!matrix2d) return flat;
  if (!Array.isArray(matrix2d)) {
    flat.set(matrix2d.subarray ? matrix2d.subarray(0, w * h) : matrix2d.slice(0, w * h));
    return flat;
  }
  for (let y = 0; y < h; y++) {
    const src = matrix2d[y];
    if (!src) continue;
    const off = y * w;
    for (let x = 0; x < w; x++) {
      flat[off + x] = src[x] ? Number(src[x]) : 0;
    }
  }
  return flat;
}

function matchReturnShape(matrix2d, originalGrid, w, h) {
  if (isFlatGrid(originalGrid)) {
    return toFlatBuffer(matrix2d, w, h);
  }
  return matrix2d;
}

/**
 * 4-connected Bresenham rasterizer between integer points `(x0, y0)` and `(x1, y1)`.
 * Whenever a diagonal move `(|dx|=1, |dy|=1)` would occur, inserts one orthogonal
 * elbow pixel so the resulting line never leaves corner-to-corner gaps.
 */
export function bresenham4Connected(x0, y0, x1, y1, preferXFirst = true) {
  let cx = Math.round(x0);
  let cy = Math.round(y0);
  const tx = Math.round(x1);
  const ty = Math.round(y1);

  const pts = [[cx, cy]];
  const adx = Math.abs(tx - cx);
  const ady = Math.abs(ty - cy);
  const sx = cx < tx ? 1 : -1;
  const sy = cy < ty ? 1 : -1;
  let err = adx - ady;

  while (cx !== tx || cy !== ty) {
    const e2 = 2 * err;
    const stepX = e2 > -ady;
    const stepY = e2 < adx;
    if (stepX && stepY) {
      if (preferXFirst) {
        cx += sx;
        pts.push([cx, cy]);
        err -= ady;
        cy += sy;
        pts.push([cx, cy]);
        err += adx;
      } else {
        cy += sy;
        pts.push([cx, cy]);
        err += adx;
        cx += sx;
        pts.push([cx, cy]);
        err -= ady;
      }
    } else if (stepX) {
      err -= ady;
      cx += sx;
      pts.push([cx, cy]);
    } else if (stepY) {
      err += adx;
      cy += sy;
      pts.push([cx, cy]);
    }
  }
  return pts;
}

/**
 * Run a 4-way BFS over `grid === 0` starting from a 1-cell virtual halo outside
 * `[0..w-1] x [0..h-1]`, returning a Uint8Array of size `w * h` where `1` means
 * reachable from the exterior without crossing a wall (`grid > 0`).
 * Cells with `ext[idx] === 0` and `grid === 0` are strictly enclosed interiors.
 */
function compute4WayExteriorMask(mat, w, h) {
  const pw = w + 2;
  const ph = h + 2;
  const ext = new Uint8Array(pw * ph);
  const qx = new Int32Array(pw * ph);
  const qy = new Int32Array(pw * ph);
  let head = 0;
  let tail = 0;

  ext[0] = 1;
  qx[tail] = 0;
  qy[tail] = 0;
  tail++;

  while (head < tail) {
    const px = qx[head];
    const py = qy[head];
    head++;

    for (let d = 0; d < 4; d++) {
      const nx = px + DIRS_4[d][0];
      const ny = py + DIRS_4[d][1];
      if (nx < 0 || ny < 0 || nx >= pw || ny >= ph) continue;
      const nIdx = ny * pw + nx;
      if (ext[nIdx]) continue;
      const gx = nx - 1;
      const gy = ny - 1;
      if (gx >= 0 && gy >= 0 && gx < w && gy < h && mat[gy][gx] > 0) continue;
      ext[nIdx] = 1;
      qx[tail] = nx;
      qy[tail] = ny;
      tail++;
    }
  }

  const out = new Uint8Array(w * h);
  for (let y = 0; y < h; y++) {
    const pOff = (y + 1) * pw + 1;
    const oOff = y * w;
    for (let x = 0; x < w; x++) {
      out[oOff + x] = ext[pOff + x];
    }
  }
  return out;
}

/**
 * Label each 8-connected contour component (`mat[y][x] === 1`) and compute its
 * centroid `(cx, cy)` and signed contour winding `(dx*(cy-y) - dy*(cx-x))` proxy.
 */
function computeOutlineComponents(mat, w, h) {
  const compId = new Int32Array(w * h).fill(-1);
  const centroids = [];
  const qx = new Int32Array(w * h);
  const qy = new Int32Array(w * h);

  let cid = 0;
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      const startIdx = y * w + x;
      if (mat[y][x] !== 1 || compId[startIdx] !== -1) continue;
      let head = 0;
      let tail = 0;
      compId[startIdx] = cid;
      qx[tail] = x;
      qy[tail] = y;
      tail++;

      let sumX = 0;
      let sumY = 0;
      while (head < tail) {
        const cx = qx[head];
        const cy = qy[head];
        head++;
        sumX += cx;
        sumY += cy;
        for (let d = 0; d < 8; d++) {
          const nx = cx + DIRS_8[d][0];
          const ny = cy + DIRS_8[d][1];
          if (nx < 0 || ny < 0 || nx >= w || ny >= h) continue;
          const nIdx = ny * w + nx;
          if (mat[ny][nx] === 1 && compId[nIdx] === -1) {
            compId[nIdx] = cid;
            qx[tail] = nx;
            qy[tail] = ny;
            tail++;
          }
        }
      }
      centroids.push({ cx: sumX / tail, cy: sumY / tail, count: tail });
      cid++;
    }
  }
  return { compId, centroids };
}

/**
 * Pick the interior-side bridging corner `(c1` vs `c2)` for a diagonal `2x2` pair:
 * 1) Strict closed-region check via 4-way exterior mask (handles concave motifs/curls).
 * 2) Component centroid proximity (keeps outer serrated/sawtooth tips unbloated).
 * 3) Deterministic staircase tie-breaker for equidistant straight 45-deg diagonals.
 */
function pickInteriorCorner(c1, c2, extMask, w, h, compId, centroids, diagA, diagB) {
  const idx1 = c1[1] * w + c1[0];
  const idx2 = c2[1] * w + c2[0];
  const in1 = extMask[idx1] === 0;
  const in2 = extMask[idx2] === 0;
  if (in1 !== in2) {
    return in1 ? c1 : c2;
  }

  const cIdx = compId[diagA[1] * w + diagA[0]] >= 0 ? compId[diagA[1] * w + diagA[0]] : compId[diagB[1] * w + diagB[0]];
  if (cIdx >= 0 && centroids[cIdx]) {
    const { cx, cy } = centroids[cIdx];
    const d1Sq = (c1[0] - cx) * (c1[0] - cx) + (c1[1] - cy) * (c1[1] - cy);
    const d2Sq = (c2[0] - cx) * (c2[0] - cx) + (c2[1] - cy) * (c2[1] - cy);
    if (Math.abs(d1Sq - d2Sq) > 1e-6) {
      return d1Sq < d2Sq ? c1 : c2;
    }
  }

  // Uniform deterministic orientation for straight open 45-degree lines
  if (c1[1] !== c2[1]) return c1[1] < c2[1] ? c1 : c2;
  return c1[0] < c2[0] ? c1 : c2;
}

/**
 * Return true if `mat[y][x] === 1` is redundant for 4-connectivity:
 * - Has `deg4 >= 2` (NEVER removes degree-1 sharp tips or endpoints!)
 * - All ON 4-neighbors lie within ONE single 4-connected component in `(3x3) \ {center}`,
 *   so removing `(x, y)` breaks zero 4-paths and introduces zero leaks.
 */
function isRedundant4Elbow(mat, x, y, w, h) {
  const cardIdx = [];
  for (let i = 0; i < 8; i += 2) {
    const gx = x + RING_COORDS[i][0] - 1;
    const gy = y + RING_COORDS[i][1] - 1;
    if (gx >= 0 && gy >= 0 && gx < w && gy < h && mat[gy][gx] === 1) {
      cardIdx.push(i);
    }
  }
  if (cardIdx.length < 2) return false;

  const rimOn = new Uint8Array(8);
  for (let i = 0; i < 8; i++) {
    const gx = x + RING_COORDS[i][0] - 1;
    const gy = y + RING_COORDS[i][1] - 1;
    if (gx >= 0 && gy >= 0 && gx < w && gy < h && mat[gy][gx] === 1) {
      rimOn[i] = 1;
    }
  }

  // 4-connected BFS around rim indices (consecutive slots mod 8 share a 4-edge!)
  const visited = new Uint8Array(8);
  const stack = [cardIdx[0]];
  visited[cardIdx[0]] = 1;
  while (stack.length > 0) {
    const u = stack.pop();
    const prev = (u + 7) & 7;
    const next = (u + 1) & 7;
    if (rimOn[prev] && !visited[prev]) {
      visited[prev] = 1;
      stack.push(prev);
    }
    if (rimOn[next] && !visited[next]) {
      visited[next] = 1;
      stack.push(next);
    }
  }

  for (let k = 0; k < cardIdx.length; k++) {
    if (!visited[cardIdx[k]]) return false;
  }
  return true;
}

function hasBlockingDiagonalGapIfRemoved(mat, x, y, w, h) {
  // Check local 2x2 windows containing (x, y) if removing (x, y) would re-expose a diagonal gap
  const cur = mat[y][x];
  mat[y][x] = 0;
  let createsGap = false;
  const x0 = Math.max(0, x - 1);
  const y0 = Math.max(0, y - 1);
  const x1 = Math.min(w - 2, x);
  const y1 = Math.min(h - 2, y);
  for (let yy = y0; yy <= y1 && !createsGap; yy++) {
    for (let xx = x0; xx <= x1; xx++) {
      const a = mat[yy][xx] === 1 ? 1 : 0;
      const b = mat[yy][xx + 1] === 1 ? 1 : 0;
      const c = mat[yy + 1][xx] === 1 ? 1 : 0;
      const d = mat[yy + 1][xx + 1] === 1 ? 1 : 0;
      if ((a && d && !b && !c) || (b && c && !a && !d)) {
        createsGap = true;
        break;
      }
    }
  }
  mat[y][x] = cur;
  return createsGap;
}

function countDeg8(mat, x, y, w, h) {
  let c = 0;
  for (let d = 0; d < 8; d++) {
    const nx = x + DIRS_8[d][0];
    const ny = y + DIRS_8[d][1];
    if (nx >= 0 && ny >= 0 && nx < w && ny < h && mat[ny][nx] === 1) c++;
  }
  return c;
}

/**
 * 1. Convert 8-connected diagonal outline pixels into a strict 1-px 4-connected boundary
 *    with interior-biased corner insertion and zero 2x2 solid blocks.
 */
export function toStrict1PxFourConnected(grid, width, height) {
  const { w, h } = resolveDimensions(grid, width, height);
  const raw = toMatrix2D(grid, w, h);
  if (w < 2 || h < 2) return matchReturnShape(raw, grid, w, h);

  // Normalize non-background interior/outline cleanly: preserve `1` outline, keep any `2` if present?
  // For boundary processing, work on outline layer `1` (`> 0` where background is `0`).
  const mat = createMatrix(w, h, 0);
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      mat[y][x] = raw[y][x] === 1 ? 1 : 0;
    }
  }

  const extMask = compute4WayExteriorMask(mat, w, h);
  const { compId, centroids } = computeOutlineComponents(mat, w, h);
  const isBridge = new Uint8Array(w * h);

  // Step 1 & 2: Diagonal Bridging + Interior-Biased Corner Insertion
  for (let pass = 0; pass < 2; pass++) {
    let added = false;
    for (let y = 0; y < h - 1; y++) {
      for (let x = 0; x < w - 1; x++) {
        const v00 = mat[y][x];
        const v10 = mat[y][x + 1];
        const v01 = mat[y + 1][x];
        const v11 = mat[y + 1][x + 1];

        if (v00 === 1 && v11 === 1 && v10 === 0 && v01 === 0) {
          const pick = pickInteriorCorner(
            [x + 1, y],
            [x, y + 1],
            extMask,
            w,
            h,
            compId,
            centroids,
            [x, y],
            [x + 1, y + 1]
          );
          mat[pick[1]][pick[0]] = 1;
          isBridge[pick[1] * w + pick[0]] = 1;
          added = true;
        } else if (v10 === 1 && v01 === 1 && v00 === 0 && v11 === 0) {
          const pick = pickInteriorCorner(
            [x, y],
            [x + 1, y + 1],
            extMask,
            w,
            h,
            compId,
            centroids,
            [x + 1, y],
            [x, y + 1]
          );
          mat[pick[1]][pick[0]] = 1;
          isBridge[pick[1] * w + pick[0]] = 1;
          added = true;
        }
      }
    }
    if (!added) break;
  }

  // Step 3: 1-Pixel Pruning / Thinning Pass (remove redundant elbows & break all 2x2 blocks).
  // Prioritize pruning inserted bridge pixels / interior pixels before outer contour pixels.
  let changed = true;
  while (changed) {
    changed = false;
    const candidates = [];
    for (let y = 0; y < h; y++) {
      for (let x = 0; x < w; x++) {
        if (mat[y][x] !== 1) continue;
        if (!isRedundant4Elbow(mat, x, y, w, h)) continue;
        if (hasBlockingDiagonalGapIfRemoved(mat, x, y, w, h)) continue;
        const idx = y * w + x;
        const cid = compId[idx];
        let distC = 0;
        if (cid >= 0 && centroids[cid]) {
          const dx = x - centroids[cid].cx;
          const dy = y - centroids[cid].cy;
          distC = dx * dx + dy * dy;
        }
        candidates.push({
          x,
          y,
          bridgeBias: isBridge[idx] ? 0 : 1,
          interiorBias: extMask[idx] === 0 ? 0 : 1,
          deg8: countDeg8(mat, x, y, w, h),
          distC,
        });
      }
    }

    candidates.sort((a, b) => {
      if (a.bridgeBias !== b.bridgeBias) return a.bridgeBias - b.bridgeBias;
      if (a.interiorBias !== b.interiorBias) return a.interiorBias - b.interiorBias;
      if (a.deg8 !== b.deg8) return b.deg8 - a.deg8;
      return a.distC - b.distC;
    });

    for (let i = 0; i < candidates.length; i++) {
      const { x, y } = candidates[i];
      if (mat[y][x] !== 1) continue;
      if (!isRedundant4Elbow(mat, x, y, w, h)) continue;
      if (hasBlockingDiagonalGapIfRemoved(mat, x, y, w, h)) continue;
      mat[y][x] = 0;
      isBridge[y * w + x] = 0;
      changed = true;
    }
  }

  return matchReturnShape(mat, grid, w, h);
}

function isOpenContourEndpoint(mat, x, y, w, h) {
  if (mat[y][x] !== 1) return false;
  let deg8 = 0;
  let deg4 = 0;
  const nbs = [];
  for (let d = 0; d < 8; d++) {
    const nx = x + DIRS_8[d][0];
    const ny = y + DIRS_8[d][1];
    if (nx >= 0 && ny >= 0 && nx < w && ny < h && mat[ny][nx] === 1) {
      deg8++;
      nbs.push([nx, ny, d]);
      if (d % 2 === 0) deg4++;
    }
  }
  if (deg8 === 1) return true;
  // Also recognize an already-4-connected staircase end: deg4 === 1 and deg8 === 2
  // where the 2 neighbors touch orthogonally (one cardinal + its adjacent diagonal)
  if (deg4 === 1 && deg8 === 2) {
    const diff = Math.abs(nbs[0][2] - nbs[1][2]);
    if (diff === 1 || diff === 7) return true;
  }
  return false;
}

function bridgeOpenEndpoints(mat, w, h, maxGap) {
  if (!maxGap || maxGap <= 0) return 0;
  const endpoints = [];
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      if (isOpenContourEndpoint(mat, x, y, w, h)) {
        endpoints.push([x, y]);
      }
    }
  }
  if (endpoints.length < 2) return 0;

  const { centroids, compId } = computeOutlineComponents(mat, w, h);
  const candidates = [];
  const maxCenterDist = (maxGap + 1) * 1.45;

  for (let i = 0; i < endpoints.length; i++) {
    const [x0, y0] = endpoints[i];
    for (let j = i + 1; j < endpoints.length; j++) {
      const [x1, y1] = endpoints[j];
      const dist = Math.hypot(x1 - x0, y1 - y0);
      if (dist < 1.2 || dist > maxCenterDist) continue;
      // Avoid bridging directly back onto an 8-neighbor of the same point
      if (Math.max(Math.abs(x1 - x0), Math.abs(y1 - y0)) <= 1) continue;

      const pts = bresenham4Connected(x0, y0, x1, y1, true);
      let emptyCount = 0;
      for (let k = 1; k < pts.length - 1; k++) {
        const [bx, by] = pts[k];
        if (mat[by][bx] === 0) emptyCount++;
      }
      if (emptyCount < 1 || emptyCount > maxGap) continue;

      const cid = compId[y0 * w + x0];
      let preferX = true;
      if (cid >= 0 && centroids[cid]) {
        const ptsAlt = bresenham4Connected(x0, y0, x1, y1, false);
        const midA = pts[Math.floor(pts.length / 2)];
        const midB = ptsAlt[Math.floor(ptsAlt.length / 2)];
        const dA = (midA[0] - centroids[cid].cx) ** 2 + (midA[1] - centroids[cid].cy) ** 2;
        const dB = (midB[0] - centroids[cid].cx) ** 2 + (midB[1] - centroids[cid].cy) ** 2;
        preferX = dA <= dB;
      }
      const chosenPts = bresenham4Connected(x0, y0, x1, y1, preferX);
      candidates.push({ i, j, dist, emptyCount, pts: chosenPts });
    }
  }

  candidates.sort((a, b) => (a.emptyCount !== b.emptyCount ? a.emptyCount - b.emptyCount : a.dist - b.dist));
  const used = new Uint8Array(endpoints.length);
  let bridgedCount = 0;
  for (let k = 0; k < candidates.length; k++) {
    const c = candidates[k];
    if (used[c.i] || used[c.j]) continue;
    for (let p = 0; p < c.pts.length; p++) {
      const [bx, by] = c.pts[p];
      mat[by][bx] = 1;
    }
    used[c.i] = 1;
    used[c.j] = 1;
    bridgedCount++;
  }
  return bridgedCount;
}

/**
 * Flood exterior background from border `(0, 0)` + outer frame cells (`=== 0`)
 * marking reachable exterior pixels as `2`. Uses 4-way connectivity (`connectivity = 4`)
 * by default so diagonal 8-connected tips in "preserve-8-connected" mode never leak,
 * while 4-connected boundaries block both 4-way and 8-way floods cleanly.
 */
export function floodExteriorBackground(mat, w, h, connectivity = 4) {
  const dirs = connectivity === 8 ? DIRS_8 : DIRS_4;
  const qx = new Int32Array(w * h);
  const qy = new Int32Array(w * h);
  let head = 0;
  let tail = 0;

  const trySeed = (sx, sy) => {
    if (mat[sy][sx] === 0) {
      mat[sy][sx] = 2;
      qx[tail] = sx;
      qy[tail] = sy;
      tail++;
    }
  };

  for (let x = 0; x < w; x++) {
    trySeed(x, 0);
    if (h > 1) trySeed(x, h - 1);
  }
  for (let y = 1; y < h - 1; y++) {
    trySeed(0, y);
    if (w > 1) trySeed(w - 1, y);
  }

  while (head < tail) {
    const cx = qx[head];
    const cy = qy[head];
    head++;
    for (let d = 0; d < dirs.length; d++) {
      const nx = cx + dirs[d][0];
      const ny = cy + dirs[d][1];
      if (nx < 0 || ny < 0 || nx >= w || ny >= h) continue;
      if (mat[ny][nx] === 0) {
        mat[ny][nx] = 2;
        qx[tail] = nx;
        qy[tail] = ny;
        tail++;
      }
    }
  }
  return mat;
}

/**
 * Helper for interior-seeded region fill (4-way by default so 8-connected diagonal walls
 * stay 100% leak-proof; returns filled coordinate count and whether border was hit).
 */
export function floodFillInteriorSeed(grid, width, height, seedX, seedY, fillValue = 3, connectivity = 4) {
  const { w, h } = resolveDimensions(grid, width, height);
  const mat = toMatrix2D(grid, w, h);
  const sx = Math.round(seedX);
  const sy = Math.round(seedY);
  if (sx < 0 || sy < 0 || sx >= w || sy >= h || mat[sy][sx] !== 0) {
    return { grid: matchReturnShape(mat, grid, w, h), filledCount: 0, hitBorder: false };
  }
  const dirs = connectivity === 8 ? DIRS_8 : DIRS_4;
  const qx = new Int32Array(w * h);
  const qy = new Int32Array(w * h);
  let head = 0;
  let tail = 0;
  let hitBorder = false;

  mat[sy][sx] = fillValue;
  qx[tail] = sx;
  qy[tail] = sy;
  tail++;

  while (head < tail) {
    const cx = qx[head];
    const cy = qy[head];
    head++;
    if (cx === 0 || cy === 0 || cx === w - 1 || cy === h - 1) hitBorder = true;
    for (let d = 0; d < dirs.length; d++) {
      const nx = cx + dirs[d][0];
      const ny = cy + dirs[d][1];
      if (nx < 0 || ny < 0 || nx >= w || ny >= h) continue;
      if (mat[ny][nx] === 0) {
        mat[ny][nx] = fillValue;
        qx[tail] = nx;
        qy[tail] = ny;
        tail++;
      }
    }
  }

  return { grid: matchReturnShape(mat, grid, w, h), filledCount: tail, hitBorder };
}

/**
 * 2. Endpoint Auto-Closure + Mode-Aware Watertight Flood-Fill:
 *    - Bridges open endpoints within `maxGap` (<= 3 px default) using 4-connected Bresenham.
 *    - `mode === 'strict-4-connected'`: converts outline to strict 1-px 4-connected boundary
 *      via `toStrict1PxFourConnected()`, then marks exterior `2` using 4-way flood-fill.
 *      (Because the wall is 4-connected, even 8-way weave fills cannot leak out.)
 *    - `mode === 'preserve-8-connected'`: keeps original 8-connected diagonal outlines & sharp tips
 *      untouched and enforces `(8-wall, 4-fill)` duality via 4-way exterior flood marking `2`
 *      so diagonal tips never bloat and never leak.
 */
export function closeAndFillMotif(grid, width, height, mode = "strict-4-connected", maxGap = 3) {
  const { w, h } = resolveDimensions(grid, width, height);
  let mat = createMatrix(w, h, 0);
  const raw = toMatrix2D(grid, w, h);
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      mat[y][x] = raw[y][x] === 1 ? 1 : 0;
    }
  }

  bridgeOpenEndpoints(mat, w, h, maxGap);

  if (mode === "strict-4-connected") {
    mat = toStrict1PxFourConnected(mat, w, h);
  }

  // Mark exterior cells as `2` via 4-way border flood-fill cleanly in both modes
  floodExteriorBackground(mat, w, h, 4);

  return matchReturnShape(mat, grid, w, h);
}

/**
 * 3. Validate watertightness (`0` = interior, `1` = outline, `2` = exterior) and zero `2x2` blocks.
 */
export function validateWatertight(grid, width, height) {
  const raw = grid && !Array.isArray(grid) && grid.grid ? grid.grid : grid;
  const { w, h } = resolveDimensions(raw, width, height);
  const mat = toMatrix2D(raw, w, h);

  let outlineCount = 0;
  let interiorCount = 0;
  let exteriorCount = 0;
  const leakedBorderCoords = [];
  const blocks2x2 = [];

  for (let y = 0; y < h; y++) {
    const row = mat[y];
    for (let x = 0; x < w; x++) {
      const v = row[x];
      if (v === 1) {
        outlineCount++;
      } else if (v === 2) {
        exteriorCount++;
      } else {
        interiorCount++;
        if (x === 0 || y === 0 || x === w - 1 || y === h - 1) {
          leakedBorderCoords.push({ x, y });
        }
      }

      if (x < w - 1 && y < h - 1) {
        if (v === 1 && row[x + 1] === 1 && mat[y + 1][x] === 1 && mat[y + 1][x + 1] === 1) {
          blocks2x2.push({ x, y });
        }
      }
    }
  }

  const watertight =
    outlineCount > 0 &&
    interiorCount > 0 &&
    leakedBorderCoords.length === 0 &&
    blocks2x2.length === 0;

  return {
    watertight,
    leakedBorderCoords,
    blocks2x2,
    outlineCount,
    interiorCount,
    exteriorCount,
  };
}

/**
 * Convenience pipeline helper returning `{ grid, outlineBinary, validation }`.
 */
export function analyzeAndSealMotif(grid, width, height, mode = "strict-4-connected", maxGap = 3) {
  const { w, h } = resolveDimensions(grid, width, height);
  const sealed = closeAndFillMotif(grid, w, h, mode, maxGap);
  const validation = validateWatertight(sealed, w, h);
  const mat = toMatrix2D(sealed, w, h);
  const outline2d = createMatrix(w, h, 0);
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      outline2d[y][x] = mat[y][x] === 1 ? 1 : 0;
    }
  }
  return {
    grid: sealed,
    outlineBinary: matchReturnShape(outline2d, grid, w, h),
    validation,
    mode,
  };
}

/* ── ASCII Fixture Parsing, Rendering & Self-Test ─────────────────────── */

export const SAWTOOTH_LEAF_ASCII_FIXTURE = [
  ".................",
  "........1........",
  ".......1.1.......",
  "......1...1......",
  ".....1.....1.....",
  "....11.....11....",
  ".....1.....1.....",
  "....1.......1....",
  "...1.........1...",
  "....1.......1....",
  "...11.......11...",
  "....1.......1....",
  ".....1.....1.....",
  "......1...1......",
  ".......1.1.......",
  "........1........",
  ".................",
];

export function parseASCIIGrid(linesOrText) {
  const lines = Array.isArray(linesOrText)
    ? linesOrText
    : String(linesOrText).trim().split(/\r?\n/);
  const h = lines.length;
  const w = h > 0 ? lines[0].length : 0;
  const mat = createMatrix(w, h, 0);
  for (let y = 0; y < h; y++) {
    const line = lines[y];
    for (let x = 0; x < Math.min(w, line.length); x++) {
      const ch = line[x];
      mat[y][x] = ch === "1" || ch === "#" ? 1 : ch === "2" ? 2 : 0;
    }
  }
  return { matrix: mat, width: w, height: h };
}

export function renderASCIIGrid(grid, width, height) {
  const { w, h } = resolveDimensions(grid, width, height);
  const mat = toMatrix2D(grid, w, h);
  const rows = [];
  for (let y = 0; y < h; y++) {
    let s = "";
    for (let x = 0; x < w; x++) {
      const v = mat[y][x];
      s += v === 1 ? "1" : v === 2 ? "~" : ".";
    }
    rows.push(s);
  }
  return rows.join("\n");
}

/**
 * Self-contained verification test: converts the sharp sawtooth leaf tip fixture
 * into strict 1-px 4-connected outline, floods exterior cleanly without leaking,
 * verifies symmetry & crisp tip retention, and confirms `validateWatertight()` passes.
 */
export function runSawtoothSelfTest() {
  const { matrix: raw, width: w, height: h } = parseASCIIGrid(SAWTOOTH_LEAF_ASCII_FIXTURE);

  // Test 1: Strict 4-connected mode
  const strictOut = closeAndFillMotif(raw, w, h, "strict-4-connected", 3);
  const strictVal = validateWatertight(strictOut, w, h);
  if (!strictVal.watertight) {
    throw new Error(`Sawtooth leaf strict-4-connected failed watertight check: ${JSON.stringify(strictVal)}`);
  }
  // Verify top tip (8, 1) and bottom tip (8, 15) stay outline (1) while adjacent outer cells are flooded exterior (2)
  if (strictOut[1][8] !== 1 || strictOut[1][7] !== 2 || strictOut[1][9] !== 2) {
    throw new Error("Sawtooth apex was blunted or bloated outward.");
  }
  if (strictOut[15][8] !== 1 || strictOut[15][7] !== 2 || strictOut[15][9] !== 2) {
    throw new Error("Sawtooth bottom apex was blunted or bloated outward.");
  }
  // Verify left/right horizontal symmetry is preserved
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      if (strictOut[y][x] !== strictOut[y][w - 1 - x]) {
        throw new Error(`Symmetry lost at (${x}, ${y}) vs (${w - 1 - x}, ${y})`);
      }
    }
  }

  // Test 2: Also verify 8-way exterior flood cannot leak across the strict-4-connected boundary
  const clone8 = toMatrix2D(strictOut, w, h);
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      if (clone8[y][x] === 2) clone8[y][x] = 0;
    }
  }
  floodExteriorBackground(clone8, w, h, 8);
  const val8 = validateWatertight(clone8, w, h);
  if (!val8.watertight || val8.interiorCount !== strictVal.interiorCount) {
    throw new Error(`Strict 4-connected wall leaked under 8-way flood: ${JSON.stringify(val8)}`);
  }

  // Test 3: Preserve-8-connected mode preserves raw 1-px diagonals AND stays leak-free under 4-way duality
  const p8Out = closeAndFillMotif(raw, w, h, "preserve-8-connected", 3);
  const p8Val = validateWatertight(p8Out, w, h);
  if (!p8Val.watertight) {
    throw new Error(`Preserve-8-connected mode failed watertight check: ${JSON.stringify(p8Val)}`);
  }

  return {
    passed: true,
    width: w,
    height: h,
    strictValidation: strictVal,
    preserve8Validation: p8Val,
    asciiStrict: renderASCIIGrid(strictOut, w, h),
    asciiPreserve8: renderASCIIGrid(p8Out, w, h),
  };
}

// Optional standalone Node CLI execution without causing side effects on import
if (typeof process !== "undefined" && Array.isArray(process.argv) && process.argv[1] && process.argv[1].endsWith("strictBoundaryEngine.js")) {
  const res = runSawtoothSelfTest();
  console.log("=== Sawtooth Leaf Strict 4-Connected Self-Test ===");
  console.log(res.asciiStrict);
  console.log("strictValidation:", res.strictValidation);
  console.log("preserve8Validation:", res.preserve8Validation);
}

export default {
  createMatrix,
  toMatrix2D,
  toFlatBuffer,
  bresenham4Connected,
  floodExteriorBackground,
  floodFillInteriorSeed,
  toStrict1PxFourConnected,
  closeAndFillMotif,
  validateWatertight,
  analyzeAndSealMotif,
  SAWTOOTH_LEAF_ASCII_FIXTURE,
  parseASCIIGrid,
  renderASCIIGrid,
  runSawtoothSelfTest,
};
