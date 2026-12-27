/**
 * jacquardPatternEngine.js — Zero-Dependency ES6 Textile Number-Series Pattern Engine
 *
 * Procedurally generates 2D binary weave matrices ([pick][hook], 0 = warp down, 1 = warp up)
 * and applies mathematical Jacquard number-series transformations onto any existing design matrix.
 *
 * Usable standalone in Node.js / ESM browsers OR integrated inside DotLine 1-Px Line Studio.
 */

/* ── Core Matrix Construction & Buffer Interop ─────────────────────────── */

export function createMatrix(totalHooks = 240, totalPicks = 240, fillValue = 0) {
  const w = Math.max(1, Math.round(totalHooks));
  const h = Math.max(1, Math.round(totalPicks));
  const v = fillValue ? 1 : 0;
  const rows = new Array(h);
  for (let p = 0; p < h; p++) {
    const row = new Uint8Array(w);
    if (v) row.fill(1);
    rows[p] = row;
  }
  return rows;
}

export function cloneMatrix(matrix) {
  if (!matrix || !matrix.length) return [];
  return matrix.map((row) => new Uint8Array(row));
}

export function getDimensions(matrix) {
  const totalPicks = matrix ? matrix.length : 0;
  const totalHooks = totalPicks > 0 && matrix[0] ? matrix[0].length : 0;
  return { totalHooks, totalPicks };
}

export function fromFlatBuffer(buffer, totalHooks, totalPicks) {
  const w = Math.max(1, Math.round(totalHooks));
  const h = Math.max(1, Math.round(totalPicks));
  const rows = createMatrix(w, h, 0);
  for (let p = 0; p < h; p++) {
    const off = p * w;
    for (let k = 0; k < w; k++) {
      rows[p][k] = buffer[off + k] > 0 ? 1 : 0;
    }
  }
  return rows;
}

export function toFlatBuffer(matrix) {
  const { totalHooks, totalPicks } = getDimensions(matrix);
  const out = new Uint8Array(totalHooks * totalPicks);
  for (let p = 0; p < totalPicks; p++) {
    out.set(matrix[p], p * totalHooks);
  }
  return out;
}

function setCell(matrix, hook, pick, value = 1) {
  const h = matrix.length;
  if (h === 0) return;
  const w = matrix[0].length;
  const x = Math.round(hook);
  const y = Math.round(pick);
  if (x >= 0 && x < w && y >= 0 && y < h) {
    matrix[y][x] = value ? 1 : 0;
  }
}

function plotBresenham(matrix, x0, y0, x1, y1, value = 1) {
  let cx = Math.round(x0);
  let cy = Math.round(y0);
  const tx = Math.round(x1);
  const ty = Math.round(y1);
  const dx = Math.abs(tx - cx);
  const dy = -Math.abs(ty - cy);
  const sx = cx < tx ? 1 : -1;
  const sy = cy < ty ? 1 : -1;
  let err = dx + dy;
  while (true) {
    setCell(matrix, cx, cy, value);
    if (cx === tx && cy === ty) break;
    const e2 = 2 * err;
    if (e2 >= dy) {
      err += dy;
      cx += sx;
    }
    if (e2 <= dx) {
      err += dx;
      cy += sy;
    }
  }
}

function traceClosedCurve(matrix, points, value = 1) {
  if (!points || points.length === 0) return;
  for (let i = 0; i < points.length; i++) {
    const a = points[i];
    const b = points[(i + 1) % points.length];
    plotBresenham(matrix, a[0], a[1], b[0], b[1], value);
  }
}

function tracePolyline(matrix, points, value = 1) {
  if (!points || points.length === 0) return;
  if (points.length === 1) {
    setCell(matrix, points[0][0], points[0][1], value);
    return;
  }
  for (let i = 0; i < points.length - 1; i++) {
    plotBresenham(matrix, points[i][0], points[i][1], points[i + 1][0], points[i + 1][1], value);
  }
}

/* ── 1. Pointed Draft Mirror (1..N..1 across Vertical Center Axis) ──────── */

/**
 * Mirror a left-half matrix using a pointed-draft series (1..N..1) across the vertical center axis.
 * Accepts either a dedicated left-half array (0..half-1) OR a full-width matrix with empty/overwritable right half.
 */
export function applyPointedDraftMirror(halfMatrix, targetHooks = null) {
  const { totalHooks: inW, totalPicks: h } = getDimensions(halfMatrix);
  if (h === 0 || inW === 0) return createMatrix(1, 1, 0);

  let outW;
  let sourceHalfCount;

  if (typeof targetHooks === "number" && targetHooks > 0) {
    outW = Math.round(targetHooks);
    sourceHalfCount = Math.min(inW, Math.ceil(outW / 2));
  } else {
    // Detect whether input is a left-half-only slice (pixels extend past inW/2) or an already full-width grid
    const mid = Math.ceil(inW / 2);
    let rightActive = false;
    for (let p = 0; p < h && !rightActive; p++) {
      for (let x = mid; x < inW; x++) {
        if (halfMatrix[p][x] > 0) {
          rightActive = true;
          break;
        }
      }
    }
    if (rightActive) {
      // Dedicated half-matrix (0..inW-1) -> double using pointed-draft 1..N..1
      outW = inW * 2;
      sourceHalfCount = inW;
    } else {
      // Full-width canvas whose left side 0..floor(inW/2)-1 is mirrored cleanly across center axis
      outW = inW;
      sourceHalfCount = Math.ceil(inW / 2);
    }
  }

  const out = createMatrix(outW, h, 0);
  // Pointed-draft series index map: [0, 1, ..., N-1, (center?), N-1, ..., 1, 0]
  for (let p = 0; p < h; p++) {
    const srcRow = halfMatrix[p];
    const dstRow = out[p];
    for (let i = 0; i < sourceHalfCount && i < outW; i++) {
      const bit = srcRow[i] > 0 ? 1 : 0;
      const mirrorIdx = outW - 1 - i;
      dstRow[i] = bit;
      if (mirrorIdx >= 0 && mirrorIdx < outW) {
        dstRow[mirrorIdx] = bit;
      }
    }
  }
  return out;
}

/* ── 2. Cascading Crown (Arithmetic Expansion + Serration Tooth Series) ─ */

/**
 * Generate stacked, nested parabolic leaf/crown bands from top to bottom using:
 * - Arithmetic expansion: width = startWidth + layer * widthStep
 * - Oscillating sawtooth boundary series (+toothOut, -toothIn) along outer edges
 */
export function generateCascadingCrown(
  matrix,
  layers = 4,
  startWidth = 24,
  widthStep = 14,
  serrationTooth = 3
) {
  const { totalHooks: w, totalPicks: h } = getDimensions(matrix);
  if (w < 8 || h < 8) return matrix;

  const cx = (w - 1) * 0.5;
  const numLayers = Math.max(1, Math.round(layers));
  const toothOut = Math.max(0, Math.round(serrationTooth));
  const toothIn = Math.max(0, Math.floor(toothOut * 0.5));
  const period = Math.max(4, toothOut * 2 + 2);

  for (let layer = 0; layer < numLayers; layer++) {
    const layerWidth = Math.min(w - 6, Math.max(6, startWidth + layer * widthStep));
    const halfSpan = layerWidth * 0.5;
    const topY = Math.max(2, Math.round(h * 0.05 + layer * Math.max(4, h * 0.05)));
    const archH = Math.max(10, Math.round(h * (0.22 + layer * 0.06)));
    const botY = Math.min(h - 3, topY + archH);
    const spanY = Math.max(2, botY - topY);

    const leftPts = [];
    const rightPts = [];
    const midRibPts = [];

    for (let dy = 0; dy <= spanY; dy++) {
      const y = topY + dy;
      const u = dy / spanY; // 0 at crown peak -> 1 at base
      // Parabolic arch profile peaking at top apex and bowing smoothly downward
      const baseOffset = halfSpan * Math.pow(u, 0.62);

      // Oscillating sawtooth series along outer perimeter (+toothOut, -toothIn)
      const phase = dy % period;
      const toothDelta = phase < Math.ceil(period * 0.5)
        ? Math.round((toothOut * phase) / Math.max(1, Math.ceil(period * 0.5)))
        : -Math.round((toothIn * (phase - Math.ceil(period * 0.5))) / Math.max(1, Math.floor(period * 0.5)));

      const edgeOffset = Math.max(0, baseOffset + (dy > 2 && dy < spanY - 1 ? toothDelta : 0));
      leftPts.push([Math.round(cx - edgeOffset), y]);
      rightPts.push([Math.round(cx + edgeOffset), y]);

      // Nested inner leaf contour (arithmetic inset)
      if (dy % 1 === 0 && halfSpan >= 8) {
        const innerOffset = Math.max(0, baseOffset * 0.62);
        midRibPts.push([Math.round(cx - innerOffset), y, Math.round(cx + innerOffset)]);
      }
    }

    tracePolyline(matrix, leftPts, 1);
    tracePolyline(matrix, rightPts, 1);
    // Close crown skirt across base so applyWeaveFill treats each band as a closed region
    const baseL = leftPts[leftPts.length - 1];
    const baseR = rightPts[rightPts.length - 1];
    plotBresenham(matrix, baseL[0], baseL[1], Math.round(cx), Math.max(topY + 2, botY - Math.round(spanY * 0.14)), 1);
    plotBresenham(matrix, Math.round(cx), Math.max(topY + 2, botY - Math.round(spanY * 0.14)), baseR[0], baseR[1], 1);

    if (midRibPts.length > 2 && layer % 2 === 0) {
      tracePolyline(matrix, midRibPts.map(([lx, y]) => [lx, y]), 1);
      tracePolyline(matrix, midRibPts.map(([, y, rx]) => [rx, y]), 1);
    }
  }
  return matrix;
}

/* ── 3. Mirrored Paisley Core (Tear-Drop + Log Spiral + Double Contour) ─ */

/**
 * Plot a mirrored paisley / betel-leaf core with logarithmic spiral curl tip,
 * parallel 2-hook double-contour border, and internal vein channels.
 */
export function generateMirroredPaisleyCore(
  matrix,
  centerX = null,
  centerY = null,
  radiusX = 36,
  radiusY = 52,
  spiralCurl = 0.28
) {
  const { totalHooks: w, totalPicks: h } = getDimensions(matrix);
  if (w < 8 || h < 8) return matrix;

  const cx = centerX !== null ? Math.round(centerX) : Math.round((w - 1) * 0.5);
  const cy = centerY !== null ? Math.round(centerY) : Math.round(h * 0.5);
  const rx = Math.max(6, radiusX);
  const ry = Math.max(8, radiusY);
  const curl = Math.max(0.05, Math.min(0.8, spiralCurl));

  const sampleContour = (scaleRx, scaleRy, tipShift = 0) => {
    const pts = [];
    const steps = 120;
    for (let i = 0; i < steps; i++) {
      const t = (2 * Math.PI * i) / steps;
      // Parametric tear-drop / betel-leaf profile: pointed at top (t=0), plump belly at bottom (t=PI)
      const xRaw = scaleRx * Math.sin(t) * Math.sin(t * 0.5);
      const yRaw = -scaleRy * Math.cos(t);
      pts.push([Math.round(cx + xRaw), Math.round(cy + yRaw + tipShift)]);
    }
    return pts;
  };

  // Outer perimeter & 2-hook parallel inset contour
  const outer = sampleContour(rx, ry, 0);
  const inner = sampleContour(Math.max(3, rx - 3), Math.max(4, ry - 3), 0);
  traceClosedCurve(matrix, outer, 1);
  traceClosedCurve(matrix, inner, 1);

  // Midpoint rib & bilateral mirrored logarithmic spiral tips
  const stemTopY = Math.round(cy - ry * 0.72);
  const stemBotY = Math.round(cy + ry * 0.85);
  plotBresenham(matrix, cx, stemTopY, cx, stemBotY, 1);

  // Symmetrical lateral leaf veins
  const veinCount = Math.max(3, Math.min(6, Math.round(ry / 14)));
  for (let v = 1; v <= veinCount; v++) {
    const frac = v / (veinCount + 1);
    const sy = Math.round(stemBotY - frac * (stemBotY - stemTopY) * 0.88);
    const span = Math.max(3, Math.round(rx * 0.55 * Math.sin(frac * Math.PI)));
    const tipY = Math.round(sy - span * 0.55);
    plotBresenham(matrix, cx, sy, cx - span, tipY, 1);
    plotBresenham(matrix, cx, sy, cx + span, tipY, 1);
  }

  // Logarithmic spiral curls at apex (mirrored symmetrically across cx)
  const spStartR = Math.max(4, Math.min(rx, ry) * 0.24);
  const apexY = Math.round(cy - ry);
  const leftSpiral = [];
  const rightSpiral = [];
  for (let step = 0; step <= 48; step++) {
    const theta = (step / 48) * (2.1 * Math.PI);
    const r = spStartR * Math.exp(-curl * theta);
    const dx = Math.round(r * (1 - Math.cos(theta)) + theta * 0.7);
    const dy = Math.round(r * Math.sin(theta));
    leftSpiral.push([cx - dx, apexY - dy]);
    rightSpiral.push([cx + dx, apexY - dy]);
  }
  tracePolyline(matrix, leftSpiral, 1);
  tracePolyline(matrix, rightSpiral, 1);

  return matrix;
}

/* ── 4. Radial Petal Fan (Angular Stepping Series along Lower Perimeter) ── */

/**
 * Place symmetrical scalloped petals along the lower perimeter using:
 * angle = centerAngle + k * angleStepDeg
 */
export function generateRadialPetalFan(
  matrix,
  centerX = null,
  centerY = null,
  petalCount = 7,
  angleStepDeg = 22,
  innerRadius = 18,
  outerRadius = 48
) {
  const { totalHooks: w, totalPicks: h } = getDimensions(matrix);
  if (w < 8 || h < 8) return matrix;

  const cx = centerX !== null ? Math.round(centerX) : Math.round((w - 1) * 0.5);
  const cy = centerY !== null ? Math.round(centerY) : Math.round(h * 0.58);
  const count = Math.max(1, Math.round(petalCount));
  const rIn = Math.max(2, innerRadius);
  const rOut = Math.max(rIn + 4, outerRadius);
  const halfAngleDeg = Math.min(angleStepDeg * 0.48, 20);

  for (let k = 0; k < count; k++) {
    const offset = k - (count - 1) * 0.5;
    const midDeg = 90 + offset * angleStepDeg; // 90 deg = straight down (+Y axis)
    const aStart = ((midDeg - halfAngleDeg) * Math.PI) / 180;
    const aMid = (midDeg * Math.PI) / 180;
    const aEnd = ((midDeg + halfAngleDeg) * Math.PI) / 180;

    const petalPts = [];
    const arcSteps = 16;
    // Left flank from inner hub out to outer petal rim
    for (let s = 0; s <= arcSteps; s++) {
      const f = s / arcSteps;
      const rr = rIn + f * (rOut - rIn);
      const bulge = Math.sin(f * Math.PI) * (halfAngleDeg * 0.35 * (Math.PI / 180));
      const ang = aStart - bulge * (1 - f * 0.4);
      petalPts.push([cx + rr * Math.cos(ang), cy + rr * Math.sin(ang)]);
    }
    // Scalloped tip arc
    for (let s = 1; s < arcSteps; s++) {
      const f = s / arcSteps;
      const ang = aStart + f * (aEnd - aStart);
      const tipBoost = Math.sin(f * Math.PI) * (rOut - rIn) * 0.22;
      const rr = rOut + tipBoost;
      petalPts.push([cx + rr * Math.cos(ang), cy + rr * Math.sin(ang)]);
    }
    // Right flank back down to inner hub
    for (let s = arcSteps; s >= 0; s--) {
      const f = s / arcSteps;
      const rr = rIn + f * (rOut - rIn);
      const bulge = Math.sin(f * Math.PI) * (halfAngleDeg * 0.35 * (Math.PI / 180));
      const ang = aEnd + bulge * (1 - f * 0.4);
      petalPts.push([cx + rr * Math.cos(ang), cy + rr * Math.sin(ang)]);
    }
    // Inner base close along innerRadius
    petalPts.push([cx + rIn * Math.cos(aMid), cy + rIn * Math.sin(aMid)]);
    traceClosedCurve(matrix, petalPts, 1);
  }

  // Optional base hub ring connecting radial petals cleanly
  const hubPts = [];
  for (let i = 0; i < 48; i++) {
    const a = (2 * Math.PI * i) / 48;
    hubPts.push([cx + rIn * Math.cos(a), cy + rIn * Math.sin(a)]);
  }
  traceClosedCurve(matrix, hubPts, 1);
  return matrix;
}

/* ── 5. Modular Satin / Twill Weave Fill Inside Closed Regions ─────────── */

function computeClosedInteriorMask(boundaryMatrix) {
  const { totalHooks: w, totalPicks: h } = getDimensions(boundaryMatrix);
  if (w === 0 || h === 0) return [];

  const exterior = new Uint8Array(w * h);
  const stack = [];
  const pushIfOpen = (x, y) => {
    const idx = y * w + x;
    if (boundaryMatrix[y][x] === 0 && exterior[idx] === 0) {
      exterior[idx] = 1;
      stack.push(idx);
    }
  };

  for (let x = 0; x < w; x++) {
    pushIfOpen(x, 0);
    pushIfOpen(x, h - 1);
  }
  for (let y = 0; y < h; y++) {
    pushIfOpen(0, y);
    pushIfOpen(w - 1, y);
  }

  while (stack.length > 0) {
    const idx = stack.pop();
    const x = idx % w;
    const y = (idx - x) / w;
    if (x > 0) pushIfOpen(x - 1, y);
    if (x + 1 < w) pushIfOpen(x + 1, y);
    if (y > 0) pushIfOpen(x, y - 1);
    if (y + 1 < h) pushIfOpen(x, y + 1);
  }

  // Check whether closed empty pockets exist; if boundaryMatrix is instead solid filled petals, use inner solid cells
  let hollowCount = 0;
  let solidInteriorCount = 0;
  const fillMask = createMatrix(w, h, 0);

  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      if (boundaryMatrix[y][x] === 0 && exterior[y * w + x] === 0) {
        fillMask[y][x] = 1;
        hollowCount++;
      }
    }
  }

  if (hollowCount === 0) {
    for (let y = 1; y < h - 1; y++) {
      for (let x = 1; x < w - 1; x++) {
        if (
          boundaryMatrix[y][x] > 0 &&
          boundaryMatrix[y - 1][x] > 0 &&
          boundaryMatrix[y + 1][x] > 0 &&
          boundaryMatrix[y][x - 1] > 0 &&
          boundaryMatrix[y][x + 1] > 0
        ) {
          fillMask[y][x] = 1;
          solidInteriorCount++;
        }
      }
    }
  }

  return hollowCount > 0 || solidInteriorCount > 0 ? fillMask : fillMask;
}

/**
 * Fill closed motif interiors using modular satin/twill number series:
 *   rowShift(pick) = (prevHook + moveNumber) % satinEnd
 * Guarantees no consecutive weft float (`0` run) inside filled weave exceeds `satinEnd - 1` hooks.
 */
export function applyWeaveFill(matrix, boundaryMask = null, satinEnd = 5, moveNumber = 2) {
  const { totalHooks: w, totalPicks: h } = getDimensions(matrix);
  if (w === 0 || h === 0) return matrix;

  const end = Math.max(2, Math.round(satinEnd));
  const move = Math.max(1, Math.round(moveNumber));
  const maskSource = boundaryMask || matrix;
  const fillMask = computeClosedInteriorMask(maskSource);

  let prevHook = 0;
  for (let pick = 0; pick < h; pick++) {
    if (pick > 0) {
      prevHook = (prevHook + move) % end;
    }
    const dstRow = matrix[pick];
    const mRow = fillMask[pick];
    for (let hook = 0; hook < w; hook++) {
      if (mRow[hook] > 0) {
        const modIdx = (hook - prevHook + end * 1024) % end;
        dstRow[hook] = modIdx === 0 ? 1 : 0;
      }
    }
  }
  return matrix;
}

/* ── 6. Enforce Maximum Float Length Validation & Tie-Down Pass ────────── */

/**
 * Scan every pick row for consecutive `1`s or `0`s exceeding `maxFloat`
 * and insert deterministic stitch tie-down points so no float exceeds `maxFloat`.
 */
export function enforceMaxFloatLimit(matrix, maxFloat = 7) {
  const { totalHooks: w, totalPicks: h } = getDimensions(matrix);
  if (w === 0 || h === 0) return matrix;

  const limit = Math.max(2, Math.round(maxFloat));
  for (let pick = 0; pick < h; pick++) {
    const row = matrix[pick];
    let curVal = row[0] > 0 ? 1 : 0;
    let runLen = 1;
    for (let hook = 1; hook < w; hook++) {
      const v = row[hook] > 0 ? 1 : 0;
      if (v === curVal) {
        runLen++;
        if (runLen > limit) {
          // Insert opposite stitch tie-down point
          const flipped = curVal === 1 ? 0 : 1;
          row[hook] = flipped;
          curVal = flipped;
          runLen = 1;
        }
      } else {
        curVal = v;
        runLen = 1;
      }
    }
  }
  return matrix;
}

/* ── Run-Length Encoding (RLE) Weaver Callouts Exporter ────────────────── */

export function exportRLELines(matrix, options = {}) {
  const { totalHooks: w, totalPicks: h } = getDimensions(matrix);
  const pickOrigin = options.pickOrigin === "bottom" ? "bottom" : "top";
  const lines = [];
  for (let idx = 0; idx < h; idx++) {
    const p = pickOrigin === "bottom" ? h - 1 - idx : idx;
    const row = matrix[p];
    const parts = [];
    if (w > 0) {
      let cur = row[0] > 0 ? 1 : 0;
      let count = 1;
      for (let x = 1; x < w; x++) {
        const v = row[x] > 0 ? 1 : 0;
        if (v === cur) {
          count++;
        } else {
          parts.push(`${count} ${cur === 1 ? "up" : "down"}`);
          cur = v;
          count = 1;
        }
      }
      parts.push(`${count} ${cur === 1 ? "up" : "down"}`);
    }
    lines.push(`Pick ${idx + 1}: ${parts.join(", ")}`);
  }
  return lines;
}

export function exportRLE(matrix, options = {}) {
  return exportRLELines(matrix, options).join("\n");
}

/* ── Master Medallion Composer & Input Series Adapter ──────────────────── */

export function computeMatrixStats(matrix) {
  const { totalHooks: w, totalPicks: h } = getDimensions(matrix);
  let activeHoles = 0;
  let maxWeftUp = 0;
  let maxWeftDown = 0;

  for (let p = 0; p < h; p++) {
    const row = matrix[p];
    let cur = -1;
    let run = 0;
    for (let k = 0; k < w; k++) {
      const v = row[k] > 0 ? 1 : 0;
      if (v === 1) activeHoles++;
      if (v === cur) {
        run++;
      } else {
        cur = v;
        run = 1;
      }
      if (v === 1 && run > maxWeftUp) maxWeftUp = run;
      if (v === 0 && run > maxWeftDown) maxWeftDown = run;
    }
  }
  return {
    totalHooks: w,
    totalPicks: h,
    activeHoles,
    densityPct: Number(((activeHoles / Math.max(1, w * h)) * 100).toFixed(2)),
    maxFloatUp: maxWeftUp,
    maxFloatDown: maxWeftDown,
  };
}

/**
 * Master composer combining Crown + Paisley Core + Radial Petal Fan + Pointed Draft Mirror
 * + Modular Satin/Twill Weave Fill + Max Float Tie-Down Enforcement.
 */
export function composeMedallion(config = {}) {
  const totalHooks = Math.max(24, Math.round(config.totalHooks || 240));
  const totalPicks = Math.max(24, Math.round(config.totalPicks || 240));
  const cx = config.centerX !== undefined ? config.centerX : (totalHooks - 1) * 0.5;
  const cy = config.centerY !== undefined ? config.centerY : Math.round(totalPicks * 0.52);

  let matrix = createMatrix(totalHooks, totalPicks, 0);

  generateCascadingCrown(
    matrix,
    config.layers !== undefined ? config.layers : 4,
    config.startWidth !== undefined ? config.startWidth : Math.max(12, Math.round(totalHooks * 0.14)),
    config.widthStep !== undefined ? config.widthStep : Math.max(8, Math.round(totalHooks * 0.09)),
    config.serrationTooth !== undefined ? config.serrationTooth : 3
  );

  generateMirroredPaisleyCore(
    matrix,
    cx,
    Math.round(totalPicks * 0.44),
    config.radiusX !== undefined ? config.radiusX : Math.max(10, Math.round(totalHooks * 0.16)),
    config.radiusY !== undefined ? config.radiusY : Math.max(14, Math.round(totalPicks * 0.22)),
    config.spiralCurl !== undefined ? config.spiralCurl : 0.28
  );

  generateRadialPetalFan(
    matrix,
    cx,
    Math.round(totalPicks * 0.62),
    config.petalCount !== undefined ? config.petalCount : 7,
    config.angleStepDeg !== undefined ? config.angleStepDeg : 22,
    config.innerRadius !== undefined ? config.innerRadius : Math.max(6, Math.round(Math.min(totalHooks, totalPicks) * 0.07)),
    config.outerRadius !== undefined ? config.outerRadius : Math.max(16, Math.round(Math.min(totalHooks, totalPicks) * 0.22))
  );

  if (config.applyMirror !== false) {
    matrix = applyPointedDraftMirror(matrix, totalHooks);
  }

  const boundaryMask = cloneMatrix(matrix);
  const satinEnd = config.satinEnd !== undefined ? config.satinEnd : 5;
  const moveNumber = config.moveNumber !== undefined ? config.moveNumber : 2;
  applyWeaveFill(matrix, boundaryMask, satinEnd, moveNumber);

  if (config.enforceFloats !== false) {
    enforceMaxFloatLimit(matrix, config.maxFloat !== undefined ? config.maxFloat : 7);
  }

  const rleLines = exportRLELines(matrix, { pickOrigin: config.pickOrigin || "top" });
  return {
    matrix,
    width: totalHooks,
    height: totalPicks,
    flatBuffer: toFlatBuffer(matrix),
    boundaryMask,
    rleLines,
    rleText: rleLines.join("\n"),
    stats: computeMatrixStats(matrix),
  };
}

/**
 * Apply any selected number-series pattern directly onto an arbitrary input binary design buffer.
 */
export function applySeriesPatternToInput(flatBuffer, totalHooks, totalPicks, mode = "satin_fill", params = {}) {
  const w = Math.max(1, Math.round(totalHooks));
  const h = Math.max(1, Math.round(totalPicks));
  let matrix = mode === "compose_medallion"
    ? composeMedallion({ totalHooks: w, totalPicks: h, ...params }).matrix
    : fromFlatBuffer(flatBuffer, w, h);

  if (mode === "pointed_mirror") {
    matrix = applyPointedDraftMirror(matrix, w);
  } else if (mode === "crown_overlay") {
    generateCascadingCrown(
      matrix,
      params.layers !== undefined ? params.layers : 4,
      params.startWidth !== undefined ? params.startWidth : Math.max(12, Math.round(w * 0.14)),
      params.widthStep !== undefined ? params.widthStep : Math.max(8, Math.round(w * 0.09)),
      params.serrationTooth !== undefined ? params.serrationTooth : 3
    );
  } else if (mode === "paisley_overlay") {
    generateMirroredPaisleyCore(
      matrix,
      (w - 1) * 0.5,
      Math.round(h * 0.48),
      params.radiusX !== undefined ? params.radiusX : Math.max(10, Math.round(w * 0.18)),
      params.radiusY !== undefined ? params.radiusY : Math.max(14, Math.round(h * 0.24)),
      params.spiralCurl !== undefined ? params.spiralCurl : 0.28
    );
  } else if (mode === "petal_fan_overlay") {
    generateRadialPetalFan(
      matrix,
      (w - 1) * 0.5,
      Math.round(h * 0.62),
      params.petalCount !== undefined ? params.petalCount : 7,
      params.angleStepDeg !== undefined ? params.angleStepDeg : 22,
      params.innerRadius !== undefined ? params.innerRadius : Math.max(6, Math.round(Math.min(w, h) * 0.08)),
      params.outerRadius !== undefined ? params.outerRadius : Math.max(16, Math.round(Math.min(w, h) * 0.24))
    );
  } else if (mode === "satin_fill") {
    const mask = cloneMatrix(matrix);
    applyWeaveFill(
      matrix,
      mask,
      params.satinEnd !== undefined ? params.satinEnd : 5,
      params.moveNumber !== undefined ? params.moveNumber : 2
    );
  } else if (mode === "max_float") {
    enforceMaxFloatLimit(matrix, params.maxFloat !== undefined ? params.maxFloat : 7);
  }

  return {
    matrix,
    flatBuffer: toFlatBuffer(matrix),
    rleText: exportRLE(matrix, { pickOrigin: params.pickOrigin || "top" }),
    stats: computeMatrixStats(matrix),
  };
}

/* ── ASCII & HTML5 Canvas Visual Preview Helpers ───────────────────────── */

export function renderASCIIPreview(matrix, maxCols = 80, maxRows = 48, upChar = "#", downChar = ".") {
  const { totalHooks: w, totalPicks: h } = getDimensions(matrix);
  if (w === 0 || h === 0) return "";
  const cols = Math.min(w, Math.max(8, Math.round(maxCols)));
  const rows = Math.min(h, Math.max(8, Math.round(maxRows)));
  const out = [];
  for (let ry = 0; ry < rows; ry++) {
    const py0 = Math.floor((ry * h) / rows);
    const py1 = Math.max(py0 + 1, Math.floor(((ry + 1) * h) / rows));
    let line = "";
    for (let cx = 0; cx < cols; cx++) {
      const hx0 = Math.floor((cx * w) / cols);
      const hx1 = Math.max(hx0 + 1, Math.floor(((cx + 1) * w) / cols));
      let hit = false;
      for (let py = py0; py < py1 && !hit; py++) {
        for (let hx = hx0; hx < hx1; hx++) {
          if (matrix[py][hx] > 0) {
            hit = true;
            break;
          }
        }
      }
      line += hit ? upChar : downChar;
    }
    out.push(line);
  }
  return out.join("\n");
}

export function renderToCanvas(matrix, canvas, options = {}) {
  if (!canvas || typeof canvas.getContext !== "function") return null;
  const { totalHooks: w, totalPicks: h } = getDimensions(matrix);
  if (w === 0 || h === 0) return null;

  const scale = Math.max(1, Math.round(options.scale || 1));
  const upColor = options.upColor || [17, 20, 18];
  const downColor = options.downColor || [255, 255, 255];

  canvas.width = w * scale;
  canvas.height = h * scale;
  const ctx = canvas.getContext("2d");
  ctx.imageSmoothingEnabled = false;

  const off = typeof document !== "undefined" && scale > 1 ? document.createElement("canvas") : canvas;
  off.width = w;
  off.height = h;
  const octx = off.getContext("2d");
  const imgData = octx.createImageData(w, h);
  for (let p = 0; p < h; p++) {
    const row = matrix[p];
    for (let k = 0; k < w; k++) {
      const idx = (p * w + k) * 4;
      const c = row[k] > 0 ? upColor : downColor;
      imgData.data[idx] = c[0];
      imgData.data[idx + 1] = c[1];
      imgData.data[idx + 2] = c[2];
      imgData.data[idx + 3] = 255;
    }
  }
  octx.putImageData(imgData, 0, 0);
  if (off !== canvas) {
    ctx.drawImage(off, 0, 0, w * scale, h * scale);
  }
  return canvas;
}

export default {
  createMatrix,
  cloneMatrix,
  getDimensions,
  fromFlatBuffer,
  toFlatBuffer,
  applyPointedDraftMirror,
  generateCascadingCrown,
  generateMirroredPaisleyCore,
  generateRadialPetalFan,
  applyWeaveFill,
  enforceMaxFloatLimit,
  exportRLELines,
  exportRLE,
  computeMatrixStats,
  composeMedallion,
  applySeriesPatternToInput,
  renderASCIIPreview,
  renderToCanvas,
};
