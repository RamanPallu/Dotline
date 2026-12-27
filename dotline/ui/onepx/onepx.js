/* ──────────────────────────────────────────────────────────────────────────
 * DotLine — 1-Px Line CAD Studio (Items 1-5: Numbering, Faint Lines,
 * Tiled 6000x20000 Viewport, Guided In-Place Error Fixer & Download Suite)
 * ────────────────────────────────────────────────────────────────────────── */
(function (root) {
  "use strict";

  const ZOOM_LEVELS = [0.25, 0.5, 1, 2, 4, 8, 16, 32, 64];

  const TOOL_HINTS = {
    pencil: "1-px Pencil (B) — Click cell or drag path",
    eraser: "1-px Eraser (E) — Clear cells to white ground",
    line: "Straight Line (L) — Click start & drag to draw AA-free Bresenham line",
    bezier: "Cubic Bezier Curve (U) — Drag Blue anchors & Green handles · Enter to Apply",
    fill: "Flood Fill Region (F) — Fill or clear closed motif petal (mirrors if active)",
    bridge: "Join-Gap (J) — Click 1st endpoint, then 2nd endpoint",
    recover: "Recover Brush (R) — Paint faint areas to boost-extract & snap to 1 px",
    eyedropper: "Color Picker (C) — Click artwork to add ink color for extraction",
    select: "Select Rect (X) — Drag rectangle for Section Export or Zoom Selection",
    pan: "Pan (Space / Middle-drag) — Move view; Arrows move 1/10 cells",
  };

  function makeDefaultState() {
    return {
      initialized: false,
      projectId: null,
      name: "Saree_1Px_Design",
      ends: 400,
      picks: 300,
      originalWidth: 400,
      originalHeight: 300,
      sizeLocked: true,
      hasOriginal: false,
      grid: new Uint8Array(400 * 300),
      mip4: null,
      mip4W: 0,
      mip4H: 0,
      mip16: null,
      mip16W: 0,
      mip16H: 0,
      missedMask: null,
      missedCount: 0,
      showMissedLines: false,

      // Conversion & Light Line extraction (Item 2)
      autoDetectedMode: "centerline",
      lineMode: "centerline",
      connectivity: 8,
      lineWidth: 1,
      detail: 50,
      lightSensitivity: 60,
      minFaintLen: 6,
      keepFaintConnectedOnly: true,
      enableRidgeFilter: true,
      colorExtractEnabled: false,
      extractColors: [],
      colorTolerance: 38,

      // Dotted -> 1-Px & Strict Watertight Boundary Engine
      boundaryMode: "strict-4-connected",
      maxCloseGap: 3,
      watertightFillGrid: null,
      watertightReport: null,
      showWatertightOverlay: false,
      dot2lineReport: null,

      // CAD Numbering Pattern & Saree Bands (Item 4)
      endOrigin: "left",
      pickOrigin: "bottom",
      groupStepEnds: 8,
      groupStepPicks: 8,
      cellRatioMode: "square", // "square" | "point_paper"
      epi: 192,
      ppi: 60,
      hookStart: 1,
      selvedgeOffset: 0,
      showHooksOnRuler: false,
      repeatEnds: null,
      repeatPicks: null,
      endBands: [],
      pickBands: [],
      bandWarnings: [],
      numberingPresets: [],

      // Viewport, Zoom, Split & Tools (Items 3 & 5)
      activeTab: "convert",
      viewMode: "pixel", // "pixel" | "split" | "regions"
      ghostOpacity: 30,
      splitRatio: 0.5,
      splitDragging: false,
      showLoupe: false,
      loupeCells: 21,
      tool: "pencil",
      snapTo1Px: true,
      zoom: 1,
      panX: 28,
      panY: 28,
      showGrid: true,
      canUndo: false,
      canRedo: false,
      undoDepth: 0,

      // Interactive gestures
      mirrorMode: "none", // "none" | "h" | "v" | "quad"
      drawValue: 1, // 1 = Draw Ink Line | 0 = Carve White 1-px Ground Cut
      bezierCurve: null, // { p0:{x,y}, c1:{x,y}, c2:{x,y}, p3:{x,y}, activeHandle:null }
      isPanning: false,
      miniMapDragging: false,
      spaceDown: false,
      drawing: false,
      strokeDirty: false,
      strokePts: [],
      lineStart: null,
      lastCell: null,
      hoverCell: null,
      bridgeStart: null,
      selectStart: null,
      selectionRect: null, // {x0, y0, x1, y1}

      // Guided In-Place Error Fixer (Item 5), Hook Optimizer & Punch-Card Prep
      validation: null,
      hooksSummary: null,
      punchSummary: null,
      lastPunchImprovement: null,
      lastPunchGraphInfo: null,
      collapsedGroups: {},
      activeIssueIdx: -1,
      suggestedFix: null,
      focusMarker: null,

      // Image Caches
      ghostImg: null,
      ghostLoaded: false,
      origPixelsCanvas: null,
      regionsImg: null,
      regionsLoaded: false,
      pixelDirty: true,
      pollTimer: null,
      previewTimer: null,
    };
  }

  const state = makeDefaultState();
  const doc = root.document || null;
  const $ = (id) => (doc ? doc.getElementById(id) : null);

  function setHidden(el, hidden) {
    if (!el || !el.classList) return;
    if (hidden) el.classList.add("hidden");
    else el.classList.remove("hidden");
  }

  function decodeBase64Bytes(b64) {
    if (!b64 || typeof atob !== "function") return new Uint8Array(0);
    const bin = atob(b64);
    const arr = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) arr[i] = bin.charCodeAt(i);
    return arr;
  }

  function encodeBase64Bytes(u8) {
    let bin = "";
    const chunk = 0x8000;
    for (let i = 0; i < u8.length; i += chunk) {
      bin += String.fromCharCode.apply(null, u8.subarray(i, Math.min(i + chunk, u8.length)));
    }
    return typeof btoa === "function" ? btoa(bin) : "";
  }

  async function apiJson(url, method, body) {
    if (typeof fetch !== "function") throw new Error("fetch unavailable");
    const opts = { method: method || "GET", headers: {} };
    if (body !== undefined) {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(body);
    }
    const res = await fetch(url, opts);
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || `Request failed (${res.status})`);
    return data;
  }

  function getDpr() {
    return Math.max(1, Number(root.devicePixelRatio) || 1);
  }

  /* ── Shared Pixel-Exact Coordinate Transform (N1, N2, N3, N5, Z1, T3, T4, T5) ── */
  function getTransform() {
    const dpr = getDpr();
    let z = Math.max(0.25, Math.min(64, Number(state.zoom) || 1));
    // Z1: At >= 400%, use whole-number pixel scales so cells remain razor crisp
    if (z >= 4) z = Math.max(4, Math.round(z));
    const ratioY = state.cellRatioMode === "point_paper" ? Math.max(0.2, (Number(state.epi) || 192) / Math.max(1, Number(state.ppi) || 60)) : 1.0;

    let cellDevW, cellDevH;
    if (z >= 4) {
      cellDevW = Math.max(1, Math.round(z * dpr));
      cellDevH = Math.max(1, Math.round(z * ratioY * dpr));
    } else {
      cellDevW = z * dpr;
      cellDevH = z * ratioY * dpr;
    }
    const devOriginX = Math.round((Number(state.panX) || 0) * dpr);
    const devOriginY = Math.round((Number(state.panY) || 0) * dpr);

    return {
      dpr,
      z,
      ratioY,
      cellDevW,
      cellDevH,
      sx: cellDevW / dpr,
      sy: cellDevH / dpr,
      devOriginX,
      devOriginY,
      panCssX: devOriginX / dpr,
      panCssY: devOriginY / dpr,
      devX: (gx) => devOriginX + Math.round(gx * cellDevW),
      devY: (gy) => devOriginY + Math.round(gy * cellDevH),
      cssX: (gx) => (devOriginX + Math.round(gx * cellDevW)) / dpr,
      cssY: (gy) => (devOriginY + Math.round(gy * cellDevH)) / dpr,
    };
  }

  function toEndNum(x, endsOverride, originOverride) {
    const ends = endsOverride !== undefined ? endsOverride : state.ends;
    const origin = originOverride !== undefined ? originOverride : state.endOrigin;
    return origin === "right" ? ends - x : x + 1;
  }

  function fromEndNum(endNum, endsOverride, originOverride) {
    const ends = endsOverride !== undefined ? endsOverride : state.ends;
    const origin = originOverride !== undefined ? originOverride : state.endOrigin;
    return origin === "right" ? ends - endNum : endNum - 1;
  }

  function toPickNum(y, picksOverride, originOverride) {
    const picks = picksOverride !== undefined ? picksOverride : state.picks;
    const origin = originOverride !== undefined ? originOverride : state.pickOrigin;
    return origin === "bottom" ? picks - y : y + 1;
  }

  function fromPickNum(pickNum, picksOverride, originOverride) {
    const picks = picksOverride !== undefined ? picksOverride : state.picks;
    const origin = originOverride !== undefined ? originOverride : state.pickOrigin;
    return origin === "bottom" ? picks - pickNum : pickNum - 1;
  }

  function hookForEnd(endNum) {
    return (Number(state.hookStart) || 1) + (endNum - 1) + (Number(state.selvedgeOffset) || 0);
  }

  function sectionForCoord(endNum, pickNum) {
    let eb = "";
    for (const b of state.endBands || []) {
      if (endNum >= Number(b.start) && endNum <= Number(b.end)) {
        eb = b.name || "";
        break;
      }
    }
    let pb = "";
    for (const b of state.pickBands || []) {
      if (pickNum >= Number(b.start) && pickNum <= Number(b.end)) {
        pb = b.name || "";
        break;
      }
    }
    if (eb && pb) return `${eb} · ${pb}`;
    return eb || pb || "Body";
  }

  function screenToCell(clientX, clientY) {
    const vp = $("onepxViewport");
    if (!vp) return null;
    const rect = vp.getBoundingClientRect();
    const tf = getTransform();
    const devCursorX = (clientX - rect.left) * tf.dpr;
    const devCursorY = (clientY - rect.top) * tf.dpr;
    const gx = (devCursorX - tf.devOriginX) / tf.cellDevW;
    const gy = (devCursorY - tf.devOriginY) / tf.cellDevH;
    const x = Math.floor(gx);
    const y = Math.floor(gy);
    if (x < 0 || y < 0 || x >= state.ends || y >= state.picks) return null;
    const end = toEndNum(x);
    const pick = toPickNum(y);
    return {
      x,
      y,
      end,
      pick,
      hook: hookForEnd(end),
      section: sectionForCoord(end, pick),
      value: state.grid[y * state.ends + x] ? 1 : 0,
    };
  }

  /* ── Debug Self-Check: Sample 1000 random cells -> verify image pixel === ruler coordinate (N1, T4) ── */
  function verifyNumberingAlignment(samples) {
    const vp = $("onepxViewport");
    if (!vp) return { ok: false, tested: 0, mismatches: 1, reason: "Viewport missing" };
    const rect = vp.getBoundingClientRect();
    const tf = getTransform();
    const n = samples || 1000;
    let mismatches = 0;
    for (let i = 0; i < n; i++) {
      // Deterministic stratified coverage of corners + interior
      const rx = i === 0 ? 0 : i === 1 ? state.ends - 1 : Math.floor(((i * 997) % Math.max(1, state.ends * 13)) % state.ends);
      const ry = i === 0 ? 0 : i === 1 ? state.picks - 1 : Math.floor(((i * 613) % Math.max(1, state.picks * 17)) % state.picks);
      const cx = rect.left + (tf.devX(rx) + tf.cellDevW * 0.5) / tf.dpr;
      const cy = rect.top + (tf.devY(ry) + tf.cellDevH * 0.5) / tf.dpr;
      const cell = screenToCell(cx, cy);
      if (!cell || cell.x !== rx || cell.y !== ry || cell.end !== toEndNum(rx) || cell.pick !== toPickNum(ry)) {
        mismatches++;
      }
    }
    const badge = $("onepxAlignBadge");
    if (badge) {
      badge.textContent = mismatches === 0 ? `Align OK (${n})` : `Align Err (${mismatches})`;
      badge.classList.toggle("bad", mismatches > 0);
    }
    return { ok: mismatches === 0, tested: n, mismatches, dpr: tf.dpr, zoom: state.zoom };
  }

  function mirrorCoords(x, y, m = state.mirrorMode) {
    const pts = [[x, y]];
    if (m === "h" || m === "quad") pts.push([state.ends - 1 - x, y]);
    if (m === "v" || m === "quad") pts.push([x, state.picks - 1 - y]);
    if (m === "quad") pts.push([state.ends - 1 - x, state.picks - 1 - y]);
    return pts;
  }

  function rasterizeCubicBezierCells(p0, c1, c2, p3) {
    const span =
      Math.hypot(p3.x - p0.x, p3.y - p0.y) +
      Math.hypot(c1.x - p0.x, c1.y - p0.y) +
      Math.hypot(c2.x - c1.x, c2.y - c1.y) +
      Math.hypot(p3.x - c2.x, p3.y - c2.y);
    const steps = Math.max(24, Math.min(256, Math.ceil(span * 1.8)));
    const seen = new Set();
    const pts = [];
    let px = Math.round(p0.x), py = Math.round(p0.y);
    for (let i = 1; i <= steps; i++) {
      const t = i / steps;
      const mt = 1 - t;
      const nx = Math.round(mt * mt * mt * p0.x + 3 * mt * mt * t * c1.x + 3 * mt * t * t * c2.x + t * t * t * p3.x);
      const ny = Math.round(mt * mt * mt * p0.y + 3 * mt * mt * t * c1.y + 3 * mt * t * t * c2.y + t * t * t * p3.y);
      for (const [bx, by] of bresenhamLine(px, py, nx, ny)) {
        const key = `${bx},${by}`;
        if (!seen.has(key)) { seen.add(key); pts.push([bx, by]); }
      }
      px = nx; py = ny;
    }
    return pts;
  }

  function bresenhamLine(x0, y0, x1, y1) {
    const pts = [];
    let cx = x0, cy = y0;
    const dx = Math.abs(x1 - x0), dy = Math.abs(y1 - y0);
    const sx = x0 < x1 ? 1 : -1, sy = y0 < y1 ? 1 : -1;
    let err = dx - dy;
    while (true) {
      pts.push([cx, cy]);
      if (cx === x1 && cy === y1) break;
      const e2 = 2 * err;
      if (e2 > -dy) { err -= dy; cx += sx; }
      if (e2 < dx) { err += dx; cy += sy; }
    }
    return pts;
  }

  function rebuildMipMaps() {
    const w = state.ends, h = state.picks, g = state.grid;
    if (w * h < 400000) {
      state.mip4 = null;
      state.mip16 = null;
      return;
    }
    const w4 = Math.ceil(w / 4), h4 = Math.ceil(h / 4);
    const m4 = new Uint8Array(w4 * h4);
    for (let y = 0; y < h; y++) {
      const my = (y >> 2) * w4;
      const row = y * w;
      for (let x = 0; x < w; x++) {
        if (g[row + x]) m4[my + (x >> 2)] = 1;
      }
    }
    state.mip4 = m4; state.mip4W = w4; state.mip4H = h4;

    const w16 = Math.ceil(w4 / 4), h16 = Math.ceil(h4 / 4);
    const m16 = new Uint8Array(w16 * h16);
    for (let y = 0; y < h4; y++) {
      const my = (y >> 2) * w16;
      const row = y * w4;
      for (let x = 0; x < w4; x++) {
        if (m4[row + x]) m16[my + (x >> 2)] = 1;
      }
    }
    state.mip16 = m16; state.mip16W = w16; state.mip16H = h16;
  }

  function showProgress(msg, pct) {
    const msgEl = $("onepxJobMsg");
    const fillEl = $("onepxJobFill");
    if (msgEl) msgEl.textContent = msg || "Processing…";
    if (fillEl) fillEl.style.width = `${Math.max(0, Math.min(100, pct || 0))}%`;
    setHidden($("onepxJobBanner"), false);
  }

  function hideProgress() {
    setHidden($("onepxJobBanner"), true);
  }

  function buildCalibrationPayload(overrides) {
    return Object.assign(
      {
        size_locked: Boolean(state.sizeLocked),
        target_ends: Number(state.ends),
        target_picks: Number(state.picks),
        end_origin: state.endOrigin,
        pick_origin: state.pickOrigin,
        grid_step: Number(state.groupStepEnds) || 8,
        group_step_ends: Number(state.groupStepEnds) || 8,
        group_step_picks: Number(state.groupStepPicks) || 8,
        cell_ratio_mode: state.cellRatioMode,
        epi: Number(state.epi) || 192,
        ppi: Number(state.ppi) || 60,
        hook_start: Number(state.hookStart) || 1,
        selvedge_offset: Number(state.selvedgeOffset) || 0,
        show_hooks_on_ruler: Boolean(state.showHooksOnRuler),
        repeat_ends: state.repeatEnds ? Number(state.repeatEnds) : null,
        repeat_picks: state.repeatPicks ? Number(state.repeatPicks) : null,
        end_bands: state.endBands,
        pick_bands: state.pickBands,
        aspect_correction: false,
      },
      overrides || {}
    );
  }

  function buildPipelinePayload(overrides) {
    const conn = Number(state.connectivity) === 4 ? 4 : 8;
    return Object.assign(
      {
        line_mode: state.lineMode,
        auto_line_mode: false,
        connectivity: conn,
        cad_fill_mode: conn === 4 ? "8-way" : "4-way",
        line_width: Math.max(1, Math.min(3, Number(state.lineWidth) || 1)),
        simplicity_detail: Number(state.detail) / 100,
        light_line_sensitivity: Number(state.lightSensitivity),
        min_faint_len: Number(state.minFaintLen) || 6,
        keep_faint_connected_only: Boolean(state.keepFaintConnectedOnly),
        enable_ridge_filter: Boolean(state.enableRidgeFilter),
        color_extract_enabled: Boolean(state.colorExtractEnabled),
        extract_colors: state.extractColors,
        color_tolerance: Number(state.colorTolerance) || 38,
        threshold_mode: "auto",
        use_detail_macro: true,
        enable_straighten: false,
        separate_touching_lines: false,
      },
      overrides || {}
    );
  }

  function cacheOriginalLookupCanvas(img) {
    if (!doc || !doc.createElement || !img) return;
    try {
      const c = doc.createElement("canvas");
      const maxD = 1200;
      const scale = Math.min(1, maxD / Math.max(img.width || 1, img.height || 1));
      c.width = Math.max(1, Math.round((img.width || state.ends) * scale));
      c.height = Math.max(1, Math.round((img.height || state.picks) * scale));
      const ctx = c.getContext("2d");
      ctx.imageSmoothingEnabled = false;
      ctx.drawImage(img, 0, 0, c.width, c.height);
      state.origPixelsCanvas = { canvas: c, ctx, w: c.width, h: c.height };
    } catch (_) {}
  }

  function sampleOriginalRgb(x, y) {
    const cache = state.origPixelsCanvas;
    if (!cache || !cache.ctx) return null;
    const sx = Math.min(cache.w - 1, Math.max(0, Math.floor((x / Math.max(1, state.ends)) * cache.w)));
    const sy = Math.min(cache.h - 1, Math.max(0, Math.floor((y / Math.max(1, state.picks)) * cache.h)));
    try {
      const d = cache.ctx.getImageData(sx, sy, 1, 1).data;
      return [d[0], d[1], d[2]];
    } catch (_) {
      return null;
    }
  }

  function applyProjectResponse(data, fitView) {
    if (!data || !data.project) return;
    const p = data.project;
    state.projectId = p.project_id;
    state.name = p.name || state.name;
    state.ends = Number(p.ends) || state.ends;
    state.picks = Number(p.picks) || state.picks;
    state.originalWidth = Number(p.original_width) || state.ends;
    state.originalHeight = Number(p.original_height) || state.picks;
    state.hasOriginal = Boolean(p.has_original);
    state.canUndo = Boolean(p.can_undo);
    state.canRedo = Boolean(p.can_redo);
    state.undoDepth = Number(p.undo_depth || 0);
    state.autoDetectedMode = p.auto_detected_mode || p.pipeline?.line_mode || "centerline";

    if (p.calibration) {
      const c = p.calibration;
      state.sizeLocked = c.size_locked !== undefined ? Boolean(c.size_locked) : true;
      state.endOrigin = c.end_origin || "left";
      state.pickOrigin = c.pick_origin || "bottom";
      state.groupStepEnds = Number(c.group_step_ends || c.grid_step || 8);
      state.groupStepPicks = Number(c.group_step_picks || c.grid_step || 8);
      state.cellRatioMode = c.cell_ratio_mode || "square";
      state.epi = Number(c.epi || 192);
      state.ppi = Number(c.ppi || 60);
      state.hookStart = Number(c.hook_start || 1);
      state.selvedgeOffset = Number(c.selvedge_offset || 0);
      state.showHooksOnRuler = Boolean(c.show_hooks_on_ruler);
      state.repeatEnds = c.repeat_ends || null;
      state.repeatPicks = c.repeat_picks || null;
      if (c.mirror_mode !== undefined) state.mirrorMode = c.mirror_mode || "none";
      state.endBands = c.end_bands || [];
      state.pickBands = c.pick_bands || [];
    }

    if (data.calibration_check && data.calibration_check.band_warnings) {
      state.bandWarnings = data.calibration_check.band_warnings;
    }

    if (p.pipeline) {
      const pl = p.pipeline;
      state.lineMode = pl.line_mode || state.lineMode;
      state.connectivity = Number(pl.connectivity) === 4 ? 4 : 8;
      state.lineWidth = Math.max(1, Math.min(3, Number(pl.line_width) || 1));
      if (pl.simplicity_detail !== undefined) state.detail = Math.round(Number(pl.simplicity_detail) * 100);
      if (pl.light_line_sensitivity !== undefined) state.lightSensitivity = Number(pl.light_line_sensitivity);
      if (pl.min_faint_len !== undefined) state.minFaintLen = Number(pl.min_faint_len);
      if (pl.keep_faint_connected_only !== undefined) state.keepFaintConnectedOnly = Boolean(pl.keep_faint_connected_only);
      if (pl.enable_ridge_filter !== undefined) state.enableRidgeFilter = Boolean(pl.enable_ridge_filter);
      if (pl.color_extract_enabled !== undefined) state.colorExtractEnabled = Boolean(pl.color_extract_enabled);
      if (pl.extract_colors) state.extractColors = pl.extract_colors;
      if (pl.color_tolerance !== undefined) state.colorTolerance = Number(pl.color_tolerance);
    }

    if (data.grid_b64) {
      const decoded = decodeBase64Bytes(data.grid_b64);
      state.grid = decoded.length === state.ends * state.picks ? decoded : new Uint8Array(state.ends * state.picks);
      rebuildMipMaps();
      state.pixelDirty = true;
    }

    if (data.original_b64 && typeof root.Image === "function") {
      const img = new root.Image();
      state.ghostLoaded = false;
      img.onload = () => {
        state.ghostLoaded = true;
        cacheOriginalLookupCanvas(img);
        render();
      };
      img.src = data.original_b64;
      state.ghostImg = img;
    }

    state.regionsImg = null;
    state.regionsLoaded = false;
    state.watertightFillGrid = null;
    state.watertightReport = null;
    state.showWatertightOverlay = false;
    if (data.dot2line_report !== undefined) state.dot2lineReport = data.dot2line_report;
    state.validation = data.validation || state.validation;
    if (data.hooks_summary) state.hooksSummary = data.hooks_summary;
    if (data.punch_summary) state.punchSummary = data.punch_summary;
    if (data.punch_improvement) state.lastPunchImprovement = data.punch_improvement;
    if (data.punch_graph) state.lastPunchGraphInfo = data.punch_graph;

    if (state.showMissedLines && state.hasOriginal) {
      refreshMissedLinesOverlay();
    }

    syncControlsFromState();
    renderBandsEditor();
    renderValidation();
    renderHooksSummary();
    renderPunchSummary();
    if (state.activeIssueIdx >= 0 && state.validation?.issues?.[state.activeIssueIdx]) {
      loadSuggestedFix(state.validation.issues[state.activeIssueIdx]);
    } else if (state.activeIssueIdx >= (state.validation?.issues?.length || 0)) {
      state.activeIssueIdx = -1;
      state.suggestedFix = null;
      setHidden($("onepxFixGuideBox"), true);
    }

    if (fitView) fit();
    else if (state.viewMode === "regions") loadRegionPreview();
    else render();

    verifyNumberingAlignment(250);
  }

  function setSegmentedActive(containerId, attr, val) {
    const el = $(containerId);
    if (!el || !el.querySelectorAll) return;
    el.querySelectorAll(".seg-btn").forEach((btn) => {
      if (btn.dataset && btn.dataset[attr] !== undefined) {
        btn.classList.toggle("active", String(btn.dataset[attr]) === String(val));
      }
    });
  }

  function updateFilenamePreview() {
    const el = $("onepxFilenamePreview");
    if (!el) return;
    const slug = (state.name || "Saree_1Px_Design").replace(/\s+/g, "_");
    const epi = Math.round(Number(state.epi) || 192);
    const ppi = Math.round(Number(state.ppi) || 60);
    el.textContent = `${slug}_${state.ends}ex${state.picks}p_${epi}x${ppi}_${state.lineWidth}px.bmp`;
  }

  function renderColorSwatches() {
    const box = $("onepxColorSwatches");
    if (!box) return;
    box.innerHTML = (state.extractColors || [])
      .map((c) => `<span class="onepx-swatch" style="background:rgb(${c[0]},${c[1]},${c[2]})" title="RGB(${c[0]},${c[1]},${c[2]})"></span>`)
      .join("");
  }

  function renderDot2LineReport() {
    const box = $("onepxDotReportBox");
    if (!box) return;
    const rep = state.dot2lineReport;
    if (!rep) {
      box.textContent = "Accepts 1-on/1-off dotted .bmp (cardinal, diagonal & knight steps; zero merging)";
      return;
    }
    if (rep.warning) {
      box.textContent = `⚠ ${rep.warning}`;
      return;
    }
    box.textContent =
      `Dots ${rep.original_dots_preserved_pct}% (${rep.original_dots}) · +${rep.added_pixels}px · ` +
      `2×2:${rep.blocks_2x2} · Merges:${rep.strokes_merged} · Unbridged:${rep.unbridged_gaps_count}`;
  }

  function renderWatertightStatus() {
    const el = $("onepxWatertightStatus");
    if (!el) return;
    const r = state.watertightReport;
    if (!r) {
      setHidden(el, true);
      return;
    }
    setHidden(el, false);
    el.classList.toggle("bad", !r.watertight);
    const badge = r.watertight ? "✅ WATERTIGHT" : "❌ LEAK / 2×2 DETECTED";
    el.textContent =
      `${badge} · Outline ${r.outlineCount}px · Sealed Interior ${r.interiorCount}px · ` +
      `Exterior ${r.exteriorCount}px · Border Leaks ${r.leakedBorderCoords.length} · 2×2 Clumps ${r.blocks2x2.length}`;
  }

  function syncControlsFromState() {
    const nameInput = $("onepxDesignName");
    if (nameInput && doc && doc.activeElement !== nameInput) nameInput.value = state.name;

    const origEl = $("onepxOrigDim");
    if (origEl) origEl.textContent = `Original: ${state.originalWidth}×${state.originalHeight}`;
    const outEl = $("onepxOutDim");
    if (outEl) outEl.textContent = `Output: ${state.ends}×${state.picks}`;

    const lockBtn = $("btnOnepxSizeLock");
    if (lockBtn) {
      lockBtn.textContent = state.sizeLocked ? "🔒" : "🔓";
      lockBtn.classList.toggle("locked", state.sizeLocked);
      lockBtn.classList.toggle("unlocked", !state.sizeLocked);
    }
    setHidden($("onepxSizeEditWrap"), state.sizeLocked);

    const endsEl = $("onepxEnds"), picksEl = $("onepxPicks");
    if (endsEl && doc && doc.activeElement !== endsEl) endsEl.value = String(state.ends);
    if (picksEl && doc && doc.activeElement !== picksEl) picksEl.value = String(state.picks);

    const autoBadge = $("onepxAutoModeBadge");
    if (autoBadge) autoBadge.textContent = `Auto: ${state.autoDetectedMode === "outline" ? "Outline" : "Centreline"}`;

    setSegmentedActive("onepxLineModeGroup", "mode", state.lineMode);
    setSegmentedActive("onepxConnGroup", "conn", state.connectivity);
    setSegmentedActive("onepxLineWidthGroup", "lw", state.lineWidth);
    setSegmentedActive("onepxViewGroup", "oview", state.viewMode);
    setSegmentedActive("onepxCellRatioGroup", "ratio", state.cellRatioMode);
    setSegmentedActive("onepxBoundaryModeGroup", "bmode", state.boundaryMode);
    const bBadge = $("onepxBoundaryBadge");
    if (bBadge) bBadge.textContent = state.boundaryMode === "preserve-8-connected" ? "8-Tip Dual" : "4-Way Seal";
    const gapEl = $("onepxMaxCloseGap");
    if (gapEl && doc && doc.activeElement !== gapEl) gapEl.value = String(state.maxCloseGap);
    renderDot2LineReport();
    renderWatertightStatus();

    const setVal = (id, val) => { const el = $(id); if (el) el.value = String(val); };
    const setText = (id, txt) => { const el = $(id); if (el) el.textContent = String(txt); };
    const setChk = (id, b) => { const el = $(id); if (el) el.checked = Boolean(b); };

    setVal("rngOnepxDetail", state.detail);
    setText("valOnepxDetail", `${state.detail}%`);
    setVal("rngOnepxLightSens", state.lightSensitivity);
    setText("valOnepxLightSens", `${state.lightSensitivity}%`);
    setVal("onepxMinFaintLen", state.minFaintLen);
    setVal("onepxColorTol", state.colorTolerance);
    setChk("chkOnepxFaintConnOnly", state.keepFaintConnectedOnly);
    setChk("chkOnepxRidgeFilter", state.enableRidgeFilter);
    setChk("chkOnepxColorExtract", state.colorExtractEnabled);
    renderColorSwatches();

    setVal("onepxGhostOpacity", state.ghostOpacity);
    setText("valOnepxGhost", `${state.ghostOpacity}%`);
    setChk("chkOnepxMissedLines", state.showMissedLines);
    setChk("chkOnepxLoupe", state.showLoupe);
    setChk("chkOnepxSnap1px", state.snapTo1Px);

    setVal("onepxEndOrigin", state.endOrigin);
    setVal("onepxPickOrigin", state.pickOrigin);
    setVal("onepxStepEndsSel", [8, 10, 12, 16].includes(state.groupStepEnds) ? state.groupStepEnds : "custom");
    setVal("onepxStepPicksSel", [8, 10, 12, 16].includes(state.groupStepPicks) ? state.groupStepPicks : "custom");
    setVal("onepxStepEndsCustom", state.groupStepEnds);
    setVal("onepxStepPicksCustom", state.groupStepPicks);
    setVal("onepxEpi", state.epi);
    setVal("onepxPpi", state.ppi);
    setVal("onepxHookStart", state.hookStart);
    setVal("onepxSelvedgeOffset", state.selvedgeOffset);
    setChk("chkOnepxShowHooks", state.showHooksOnRuler);
    if (state.repeatEnds) setVal("onepxRepeatEnds", state.repeatEnds);
    if (state.repeatPicks) setVal("onepxRepeatPicks", state.repeatPicks);

    const undoBtn = $("btnOnepxUndo"), redoBtn = $("btnOnepxRedo");
    if (undoBtn) undoBtn.disabled = !state.canUndo;
    if (redoBtn) redoBtn.disabled = !state.canRedo;
    setText("onepxUndoCount", `${state.undoDepth}/250 Undo`);

    const dock = $("onepxToolDock");
    if (dock && dock.querySelectorAll) {
      dock.querySelectorAll("[data-otool]").forEach((btn) => btn.classList.toggle("active", btn.dataset.otool === state.tool));
    }

    const mirBtn = $("btnOnepxMirrorMode");
    const mirBadge = $("onepxMirrorBadge");
    if (mirBtn && mirBtn.classList) mirBtn.classList.toggle("active", state.mirrorMode !== "none");
    if (mirBadge) {
      mirBadge.textContent = state.mirrorMode === "quad" ? "4×" : state.mirrorMode.toUpperCase();
      setHidden(mirBadge, state.mirrorMode === "none");
    }
    setText("valOnepxDrawVal", state.drawValue === 0 ? "CUT:0" : "VAL:1");
    setHidden($("onepxBezierBar"), !state.bezierCurve);

    const hint = $("onepxStatusHint");
    if (hint) {
      hint.textContent = state.tool === "bridge" && state.bridgeStart
        ? `Join-Gap: End ${toEndNum(state.bridgeStart.x)} Pick ${toPickNum(state.bridgeStart.y)} — click 2nd endpoint`
        : (TOOL_HINTS[state.tool] || "");
    }

    setText("onepxZoomVal", `${Math.round(state.zoom * 100)}%`);
    const zSel = $("onepxZoomSelect");
    if (zSel && ZOOM_LEVELS.includes(state.zoom)) zSel.value = String(state.zoom);

    const selInfo = $("onepxSecSelInfo");
    if (selInfo) {
      if (state.selectionRect) {
        const s = normalizeSelectionRect(state.selectionRect);
        const e1 = toEndNum(s.x0), e2 = toEndNum(s.x1);
        const p1 = toPickNum(s.y0), p2 = toPickNum(s.y1);
        selInfo.textContent = `Selected: Ends ${Math.min(e1, e2)}–${Math.max(e1, e2)}, Picks ${Math.min(p1, p2)}–${Math.max(p1, p2)} (${s.x1 - s.x0 + 1}×${s.y1 - s.y0 + 1})`;
      } else {
        selInfo.textContent = "No rectangle selected (use Select X, or export all bands)";
      }
    }

    setHidden($("onepxLoupeCanvas"), !state.showLoupe);
    setHidden($("onepxSplitCanvas"), state.viewMode !== "split");
    setHidden($("onepxSplitDivider"), state.viewMode !== "split");
    updateFilenamePreview();
  }

  function renderBandsEditor() {
    const list = $("onepxBandsList");
    const warn = $("onepxBandsCheckMsg");
    if (warn) {
      if ((state.bandWarnings || []).length > 0) {
        warn.textContent = state.bandWarnings.join(" ");
        setHidden(warn, false);
      } else {
        setHidden(warn, true);
      }
    }
    if (!list) return;
    list.innerHTML = (state.endBands || [])
      .map(
        (b, idx) => `
      <div class="onepx-band-row">
        <span class="onepx-band-chip" style="background:${b.color || "#dff3e7"}"></span>
        <span>${b.name}</span>
        <input type="number" min="1" value="${b.start}" data-band-idx="${idx}" data-band-field="start" />
        <input type="number" min="1" value="${b.end}" data-band-idx="${idx}" data-band-field="end" />
      </div>`
      )
      .join("");

    if (list.querySelectorAll) {
      list.querySelectorAll("[data-band-idx]").forEach((inp) => {
        inp.addEventListener("change", () => {
          const idx = Number(inp.dataset.bandIdx);
          const field = inp.dataset.bandField;
          if (state.endBands[idx]) {
            state.endBands[idx][field] = Math.max(1, Number(inp.value) || 1);
            pushCalibrationUpdate();
          }
        });
      });
    }
  }

  function formatStatusBadge(status) {
    if (status === "errors") return { text: "❌ Errors", cls: "errors" };
    if (status === "warnings") return { text: "⚠️ Warnings", cls: "warnings" };
    return { text: "✅ CAD-READY", cls: "ready" };
  }

  function renderHooksSummary() {
    const hk = state.hooksSummary;
    const grid = $("onepxHookStatsGrid");
    const recs = $("onepxHookRecsList");
    const badge = $("onepxNativeBadge");
    if (badge) badge.textContent = hk && hk.native_engine ? "Native C11" : "Python Fallback";
    if (!hk || !grid) return;

    grid.innerHTML = [
      { label: "Unique Hooks", val: `${hk.unique_hooks_needed} / ${hk.machine_hooks}` },
      { label: "Dead / Cast-Out", val: `${hk.dead_columns} ends` },
      { label: "Duplicate Saved", val: `${hk.duplicate_tie_savings} ends` },
      { label: "Mirror Tie Fit", val: `${Math.round((hk.symmetry_ratio || 0) * 100)}% (~${hk.mirror_fold_hooks_needed} hk)` },
      { label: "Recommended Tie", val: `${hk.harness_tie_mode}` },
      { label: "Max Float (W/Wf)", val: `${hk.max_warp_float} / ${hk.max_weft_float}` },
    ]
      .map((m) => `<div class="onepx-metric-card"><span class="onepx-metric-label">${m.label}</span><span class="onepx-metric-val">${m.val}</span></div>`)
      .join("");

    if (recs) {
      recs.innerHTML = (hk.recommendations || [])
        .map((r) => `<div class="onepx-issue-item"><div class="onepx-issue-desc">${r}</div></div>`)
        .join("");
    }
  }

  async function refreshHooksOptimization(mode) {
    if (!state.projectId) return;
    try {
      const data = await apiJson(`/api/onepx/project/${state.projectId}/optimize-hooks`, "POST", mode ? { mode } : {});
      if (data.project) {
        applyProjectResponse(data, false);
      } else if (data.hooks_summary) {
        state.hooksSummary = data.hooks_summary;
        renderHooksSummary();
      }
    } catch (err) {
      alert(`Hook optimization failed: ${err.message}`);
    }
  }

  function renderPunchSummary() {
    const ps = state.punchSummary;
    const box = $("onepxPunchStatusBox");
    const badge = $("onepxCardSpecBadge");
    if (badge) badge.textContent = ps && ps.card_spec ? ps.card_spec.name : "Card Auto-Fit";
    if (!ps || !box) return;

    const imp = state.lastPunchImprovement;
    const cards = [
      { label: "Punched Cards", val: `${ps.active_cards} / ${ps.total_cards}` },
      { label: "Blank / Consec-Dup", val: `${ps.blank_cards} / ${ps.duplicate_consecutive_cards}` },
      { label: "Max Float (W/Wf)", val: `${ps.max_warp_float} / ${ps.max_weft_float}` },
      { label: "Total Pattern Holes", val: `${ps.total_holes}` },
    ];
    if (imp) {
      cards.push({ label: "Jaggies Smoothed", val: `${imp.jaggies_smoothed}` });
      cards.push({ label: "Issues Improved", val: `${imp.issues_before} → ${imp.issues_after}` });
    }
    const pg = state.lastPunchGraphInfo;
    if (pg) {
      cards.push({ label: "Weave Boundary Cuts", val: `${pg.boundary_cuts_fixed}` });
      cards.push({ label: "Closed Motif Fill", val: `${pg.closed_interior_pixels} px` });
    }
    box.innerHTML = cards
      .map((m) => `<div class="onepx-metric-card"><span class="onepx-metric-label">${m.label}</span><span class="onepx-metric-val">${m.val}</span></div>`)
      .join("");
  }

  async function applyGuideToPunchWeave() {
    if (!state.projectId) {
      await ensureProject();
      if (!state.projectId) return;
    }
    try {
      const weaveId = $("onepxWeaveSelect")?.value || "damask_twill_3_1";
      const sssScale = Number($("onepxSssScale")?.value || 1);
      const data = await apiJson(`/api/onepx/project/${state.projectId}/punch-graph`, "POST", {
        weave_id: weaveId,
        sss_scale: sssScale,
        apply_to_canvas: true,
      });
      state.lastPunchGraphInfo = data.punch_graph || null;
      applyProjectResponse(data, false);
    } catch (err) {
      alert(`Guide -> Punch conversion failed: ${err.message}`);
    }
  }

  async function improveForGraphAndPunch() {
    if (!state.projectId) {
      await ensureProject();
      if (!state.projectId) return;
    }
    try {
      const bindFloats = Boolean($("chkOnepxBindFloats")?.checked);
      const data = await apiJson(`/api/onepx/project/${state.projectId}/improve-punch`, "POST", {
        auto_bind_long_floats: bindFloats,
        max_float_len: 8,
        bind_weave: "satin_8",
        apply: true,
      });
      state.lastPunchImprovement = data.punch_improvement || null;
      applyProjectResponse(data, false);
    } catch (err) {
      alert(`Graph & Punch improvement failed: ${err.message}`);
    }
  }

  /* ── Grouped Validation List + Guided Before/After Fix UI (Item 5) ── */
  function renderValidation() {
    const rep = state.validation;
    const summaryGrid = $("onepxSummaryGrid");
    const issuesList = $("onepxIssuesList");
    const checkBanner = $("onepxCheckBanner");
    const statusBadge = $("onepxStatusBadge");
    if (!rep) return;

    const badge = formatStatusBadge(rep.status);
    [checkBanner, statusBadge].forEach((el) => {
      if (!el) return;
      el.textContent = badge.text;
      el.classList.remove("ready", "warnings", "errors");
      el.classList.add(badge.cls);
    });

    const s = rep.summary || {};
    if (summaryGrid) {
      const wovenStr = s.woven_width_in ? `${Number(s.woven_width_in).toFixed(2)}″×${Number(s.woven_height_in).toFixed(2)}″` : "—";
      summaryGrid.innerHTML = [
        { label: "Size (E×P)", val: `${state.ends}×${state.picks}` },
        { label: "Woven Ratio", val: `${wovenStr}` },
        { label: "Colours / Density", val: `${s.color_count || 2} · ${Number(s.density_pct || 0).toFixed(1)}%` },
        { label: "Regions / Ends", val: `${s.closed_regions || 0} reg · ${s.open_ends || 0} open` },
      ]
        .map((m) => `<div class="onepx-metric-card"><span class="onepx-metric-label">${m.label}</span><span class="onepx-metric-val">${m.val}</span></div>`)
        .join("");
    }

    if (!issuesList) return;
    const issues = rep.issues || [];
    if (issues.length === 0) {
      issuesList.innerHTML = '<div class="onepx-issue-item"><div class="onepx-issue-top"><span>✅ Zero Issues</span></div><div class="onepx-issue-desc">Clean 1-px CAD graph ready for weave punch & export.</div></div>';
      setHidden($("onepxFixGuideBox"), true);
      return;
    }

    // Group issues by code with counts
    const groups = {};
    issues.forEach((it, idx) => {
      if (!groups[it.code]) groups[it.code] = { category: it.category || it.code, code: it.code, items: [] };
      groups[it.code].items.push({ it, idx });
    });

    let html = "";
    Object.values(groups).forEach((grp) => {
      const collapsed = Boolean(state.collapsedGroups[grp.code]);
      html += `<div class="onepx-group-header" data-grp-toggle="${grp.code}"><span>${grp.category} (${grp.items.length})</span><span>${collapsed ? "▸" : "▾"}</span></div>`;
      if (!collapsed) {
        grp.items.forEach(({ it, idx }) => {
          const x = it.details?.x !== undefined ? Number(it.details.x) : fromEndNum(Number(it.end || 1));
          const y = it.details?.y !== undefined ? Number(it.details.y) : fromPickNum(Number(it.pick || 1));
          const sev = it.severity === "error" ? "error" : "warning";
          const activeCls = idx === state.activeIssueIdx ? " active" : "";
          const tip = (it.details?.tooltip || it.message || "").replace(/"/g, "&quot;");
          html += `
            <button type="button" class="onepx-issue-item ${sev}${activeCls}" data-issue-idx="${idx}" title="${tip}">
              <div class="onepx-issue-top">
                <span>${sev === "error" ? "❌" : "⚠️"} ${it.category || it.code}</span>
                <span class="onepx-issue-coords">E:${toEndNum(x)} P:${toPickNum(y)}</span>
              </div>
              <div class="onepx-issue-desc">${it.message || ""}</div>
            </button>`;
        });
      }
    });
    issuesList.innerHTML = html;

    if (issuesList.querySelectorAll) {
      issuesList.querySelectorAll("[data-grp-toggle]").forEach((el) => {
        el.addEventListener("click", () => {
          const c = el.dataset.grpToggle;
          state.collapsedGroups[c] = !state.collapsedGroups[c];
          renderValidation();
        });
      });
      issuesList.querySelectorAll("[data-issue-idx]").forEach((btn) => {
        btn.addEventListener("click", () => selectIssueByIndex(Number(btn.dataset.issueIdx)));
      });
    }
  }

  function renderBeforeAfterPatch(canvasId, b64, pw, ph) {
    const c = $(canvasId);
    if (!c || !c.getContext) return;
    const ctx = c.getContext("2d");
    const arr = decodeBase64Bytes(b64);
    ctx.imageSmoothingEnabled = false;
    ctx.fillStyle = "#ffffff";
    ctx.fillRect(0, 0, c.width, c.height);
    if (arr.length < pw * ph) return;
    const cellW = Math.floor(c.width / Math.max(1, pw));
    const cellH = Math.floor(c.height / Math.max(1, ph));
    const cell = Math.max(2, Math.min(cellW, cellH));
    const ox = Math.floor((c.width - pw * cell) / 2);
    const oy = Math.floor((c.height - ph * cell) / 2);
    ctx.fillStyle = "#111412";
    for (let y = 0; y < ph; y++) {
      for (let x = 0; x < pw; x++) {
        if (arr[y * pw + x] > 0) ctx.fillRect(ox + x * cell, oy + y * cell, cell, cell);
      }
    }
  }

  async function loadSuggestedFix(issue) {
    if (!state.projectId || !issue) return;
    setHidden($("onepxFixGuideBox"), false);
    const exp = $("onepxFixExplain");
    if (exp) exp.textContent = issue.details?.tooltip || issue.message || "";
    try {
      const sug = await apiJson(`/api/onepx/project/${state.projectId}/suggest-fix`, "POST", { issue, apply: false });
      state.suggestedFix = sug;
      if (exp) exp.textContent = `${issue.details?.tooltip || ""}\n\nFix: ${sug.description || ""}`;
      renderBeforeAfterPatch("onepxFixBeforeCanvas", sug.before_patch_b64, sug.width, sug.height);
      renderBeforeAfterPatch("onepxFixAfterCanvas", sug.after_patch_b64, sug.width, sug.height);
      const warnEl = $("onepxFixWarnMsg");
      if (warnEl) {
        if (sug.moved_warning) {
          warnEl.textContent = sug.moved_warning;
          setHidden(warnEl, false);
        } else setHidden(warnEl, true);
      }
    } catch (_) {}
  }

  function selectIssueByIndex(idx) {
    const issues = state.validation?.issues || [];
    if (!issues.length) return;
    const clamped = ((idx % issues.length) + issues.length) % issues.length;
    state.activeIssueIdx = clamped;
    const issue = issues[clamped];
    zoomToIssue(issue, 8); // E1: 800% default error zoom
    renderValidation();
    loadSuggestedFix(issue);
  }

  async function acceptSuggestedFix() {
    const issues = state.validation?.issues || [];
    const issue = issues[state.activeIssueIdx];
    if (!state.projectId || !issue) return;
    try {
      const data = await apiJson(`/api/onepx/project/${state.projectId}/suggest-fix`, "POST", { issue, apply: true });
      applyProjectResponse(data, false);
      const nextIssues = state.validation?.issues || [];
      if (nextIssues.length > 0) selectIssueByIndex(Math.min(state.activeIssueIdx, nextIssues.length - 1));
    } catch (err) {
      alert(`Apply fix failed: ${err.message}`);
    }
  }

  function skipSuggestedFix() {
    selectIssueByIndex(state.activeIssueIdx + 1);
  }

  function zoomToCoord(x, y, label, targetZoom) {
    const vp = $("onepxViewport");
    const cx = Math.max(0, Math.min(state.ends - 1, Math.round(Number(x) || 0)));
    const cy = Math.max(0, Math.min(state.picks - 1, Math.round(Number(y) || 0)));
    state.focusMarker = {
      x: cx,
      y: cy,
      end: toEndNum(cx),
      pick: toPickNum(cy),
      label: label || "Focus",
    };
    if (state.viewMode === "regions") {
      state.viewMode = "pixel";
    }
    const desired = targetZoom || 12;
    if (state.zoom < desired) state.zoom = Math.max(4, Math.round(desired));
    const tf = getTransform();
    if (vp) {
      const vw = vp.clientWidth || 600, vh = vp.clientHeight || 400;
      state.panX = Math.round(vw / 2 - (cx + 0.5) * tf.sx);
      state.panY = Math.round(vh / 2 - (cy + 0.5) * tf.sy);
    }
    syncControlsFromState();
    render();
  }

  function zoomToIssue(issue, targetZoom) {
    if (!issue) return;
    const x = issue.details?.x !== undefined ? Number(issue.details.x) : fromEndNum(Number(issue.end || 1));
    const y = issue.details?.y !== undefined ? Number(issue.details.y) : fromPickNum(Number(issue.pick || 1));
    zoomToCoord(x, y, issue.category || issue.code || "Issue", targetZoom || 8);
  }

  /* ── Dual-Canvas Retina-Aligned Renderer (4.N1-N7 + 3.Z3-Z8 6000x20000 60fps) ── */
  function renderRulers(tf, vw, vh) {
    const topCanvas = $("onepxRulerTop");
    const leftCanvas = $("onepxRulerLeft");
    const dpr = tf.dpr;
    const stepE = Math.max(2, Number(state.groupStepEnds) || 8);
    const stepP = Math.max(2, Number(state.groupStepPicks) || 8);
    const majE = stepE * 10;
    const majP = stepP * 10;

    let labelEveryE = stepE;
    while (labelEveryE * tf.sx < 34 && labelEveryE < 4000) labelEveryE *= 2;
    let labelEveryP = stepP;
    while (labelEveryP * tf.sy < 26 && labelEveryP < 4000) labelEveryP *= 2;

    if (topCanvas && topCanvas.getContext) {
      const targetW = Math.round(vw * dpr), targetH = Math.round(40 * dpr);
      if (topCanvas.width !== targetW || topCanvas.height !== targetH) {
        topCanvas.width = targetW; topCanvas.height = targetH;
      }
      const ctx = topCanvas.getContext("2d");
      if (ctx.setTransform) ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.fillStyle = "#fbfaf7";
      ctx.fillRect(0, 0, vw, 40);

      // Top 14px Saree End Bands (N6)
      for (const b of state.endBands || []) {
        const sIdx = fromEndNum(Number(b.start)), eIdx = fromEndNum(Number(b.end));
        const xA = tf.cssX(Math.min(sIdx, eIdx)), xB = tf.cssX(Math.max(sIdx, eIdx) + 1);
        const cx0 = Math.max(0, xA), cx1 = Math.min(vw, xB);
        if (cx1 > cx0) {
          ctx.fillStyle = b.color || "#dff3e7";
          ctx.fillRect(cx0, 0, cx1 - cx0, 14);
          if (cx1 - cx0 > 26) {
            ctx.fillStyle = "#1f2923";
            ctx.font = "600 9px ui-monospace, Menlo, monospace";
            ctx.textAlign = "center";
            ctx.textBaseline = "middle";
            ctx.fillText(String(b.name || ""), (cx0 + cx1) / 2, 7);
          }
        }
      }

      const xMin = Math.max(0, Math.floor(-tf.devOriginX / tf.cellDevW));
      const xMax = Math.min(state.ends - 1, Math.ceil((vw * dpr - tf.devOriginX) / tf.cellDevW));
      ctx.textBaseline = "top";
      ctx.textAlign = "center";

      for (let x = xMin; x <= xMax; x++) {
        const endNum = toEndNum(x);
        const is100 = endNum % 100 === 0 || endNum % majE === 0;
        const isStep = endNum % stepE === 0;
        const isFirst = endNum === 1;
        if (!is100 && !isStep && !isFirst && tf.sx < 10) continue;

        const pxMid = (tf.devX(x) + 0.5 * tf.cellDevW) / dpr;
        ctx.beginPath();
        ctx.strokeStyle = is100 ? "#0f5132" : isStep ? "#5c6660" : "#b8b1a3";
        ctx.lineWidth = is100 ? 1.8 : 1;
        ctx.moveTo(pxMid, is100 ? 15 : isStep ? 24 : 31);
        ctx.lineTo(pxMid, 40);
        ctx.stroke();

        if (is100 || (isStep && endNum % labelEveryE === 0) || (isFirst && tf.sx >= 2)) {
          ctx.fillStyle = is100 ? "#0f5132" : "#3a423d";
          ctx.font = is100 ? "700 10px ui-monospace, Menlo, monospace" : "500 9px ui-monospace, Menlo, monospace";
          const lbl = state.showHooksOnRuler ? `H${hookForEnd(endNum)}` : String(endNum);
          ctx.fillText(lbl, pxMid, 16);
        }
      }

      if (state.hoverCell) {
        const hx0 = tf.cssX(state.hoverCell.x), hx1 = tf.cssX(state.hoverCell.x + 1);
        ctx.fillStyle = "rgba(15, 81, 50, 0.22)";
        ctx.fillRect(hx0, 14, Math.max(2, hx1 - hx0), 26);
      }
      ctx.fillStyle = "#d4cbb9";
      ctx.fillRect(0, 39, vw, 1);
    }

    if (leftCanvas && leftCanvas.getContext) {
      const targetW = Math.round(62 * dpr), targetH = Math.round(vh * dpr);
      if (leftCanvas.width !== targetW || leftCanvas.height !== targetH) {
        leftCanvas.width = targetW; leftCanvas.height = targetH;
      }
      const ctx = leftCanvas.getContext("2d");
      if (ctx.setTransform) ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.fillStyle = "#fbfaf7";
      ctx.fillRect(0, 0, 62, vh);

      // Left 16px Pick Bands (N6)
      for (const b of state.pickBands || []) {
        const sIdx = fromPickNum(Number(b.start)), eIdx = fromPickNum(Number(b.end));
        const yA = tf.cssY(Math.min(sIdx, eIdx)), yB = tf.cssY(Math.max(sIdx, eIdx) + 1);
        const cy0 = Math.max(0, yA), cy1 = Math.min(vh, yB);
        if (cy1 > cy0) {
          ctx.fillStyle = b.color || "#cfe2ff";
          ctx.fillRect(0, cy0, 16, cy1 - cy0);
        }
      }

      const yMin = Math.max(0, Math.floor(-tf.devOriginY / tf.cellDevH));
      const yMax = Math.min(state.picks - 1, Math.ceil((vh * dpr - tf.devOriginY) / tf.cellDevH));
      ctx.textBaseline = "middle";
      ctx.textAlign = "right";

      for (let y = yMin; y <= yMax; y++) {
        const pickNum = toPickNum(y);
        const is100 = pickNum % 100 === 0 || pickNum % majP === 0;
        const isStep = pickNum % stepP === 0;
        const isFirst = pickNum === 1;
        if (!is100 && !isStep && !isFirst && tf.sy < 10) continue;

        const pyMid = (tf.devY(y) + 0.5 * tf.cellDevH) / dpr;
        ctx.beginPath();
        ctx.strokeStyle = is100 ? "#0f5132" : isStep ? "#5c6660" : "#b8b1a3";
        ctx.lineWidth = is100 ? 1.8 : 1;
        ctx.moveTo(is100 ? 48 : isStep ? 53 : 56, pyMid);
        ctx.lineTo(62, pyMid);
        ctx.stroke();

        if (is100 || (isStep && pickNum % labelEveryP === 0) || (isFirst && tf.sy >= 2)) {
          ctx.fillStyle = is100 ? "#0f5132" : "#3a423d";
          ctx.font = is100 ? "700 10px ui-monospace, Menlo, monospace" : "500 9px ui-monospace, Menlo, monospace";
          ctx.fillText(String(pickNum), 46, pyMid);
        }
      }

      if (state.hoverCell) {
        const hy0 = tf.cssY(state.hoverCell.y), hy1 = tf.cssY(state.hoverCell.y + 1);
        ctx.fillStyle = "rgba(15, 81, 50, 0.22)";
        ctx.fillRect(16, hy0, 46, Math.max(2, hy1 - hy0));
      }
      ctx.fillStyle = "#d4cbb9";
      ctx.fillRect(61, 0, 1, vh);
    }
  }

  function renderPixelLayer(tf, vw, vh) {
    const canvas = $("onepxCanvas");
    if (!canvas || !canvas.getContext) return;
    const devW = Math.max(1, Math.round(vw * tf.dpr));
    const devH = Math.max(1, Math.round(vh * tf.dpr));
    if (canvas.width !== devW || canvas.height !== devH) {
      canvas.width = devW; canvas.height = devH;
    }

    const ctx = canvas.getContext("2d");
    if (ctx.setTransform) ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.imageSmoothingEnabled = false;
    ctx.fillStyle = "#e5e0d4";
    ctx.fillRect(0, 0, devW, devH);

    const ax = tf.devX(0), ay = tf.devY(0);
    const aw = Math.max(1, tf.devX(state.ends) - ax);
    const ah = Math.max(1, tf.devY(state.picks) - ay);
    ctx.fillStyle = state.viewMode === "weave" ? "#1e2320" : "#ffffff";
    ctx.fillRect(ax, ay, aw, ah);

    // Optional original ghost image underneath
    if (state.viewMode !== "regions" && state.viewMode !== "weave" && state.ghostOpacity > 0 && state.ghostImg && state.ghostLoaded) {
      ctx.save();
      ctx.imageSmoothingEnabled = false;
      ctx.globalAlpha = Math.max(0, Math.min(1, state.ghostOpacity / 100));
      ctx.drawImage(state.ghostImg, ax, ay, aw, ah);
      ctx.restore();
    }

    if (state.viewMode === "regions" && state.regionsImg && state.regionsLoaded) {
      ctx.save();
      ctx.imageSmoothingEnabled = false;
      ctx.drawImage(state.regionsImg, ax, ay, aw, ah);
      ctx.restore();
      return;
    }

    // Visible-only tile rasterization (O(visible) -> 60fps even on 6000x20000, T8!)
    const x0 = Math.max(0, Math.floor(-tf.devOriginX / tf.cellDevW));
    const x1 = Math.min(state.ends - 1, Math.ceil((devW - tf.devOriginX) / tf.cellDevW));
    const y0 = Math.max(0, Math.floor(-tf.devOriginY / tf.cellDevH));
    const y1 = Math.min(state.picks - 1, Math.ceil((devH - tf.devOriginY) / tf.cellDevH));
    const g = state.grid;
    const w = state.ends;

    if (state.viewMode === "weave" && tf.cellDevW >= 4.0 && tf.cellDevH >= 4.0) {
      // Interactive Warp-over-Weft / Weft-over-Warp Silk Yarn Interlacing Simulation (ResearchGate Fig. 3d)
      for (let y = y0; y <= y1; y++) {
        const py0 = tf.devY(y);
        const ch = Math.max(4, tf.devY(y + 1) - py0);
        const padH = Math.max(1, Math.round(ch * 0.16));
        const ty = py0 + padH;
        const th = Math.max(2, ch - padH * 2);
        const rowOff = y * w;
        for (let x = x0; x <= x1; x++) {
          const px0 = tf.devX(x);
          const cw = Math.max(4, tf.devX(x + 1) - px0);
          const padW = Math.max(1, Math.round(cw * 0.16));
          const tx = px0 + padW;
          const tw = Math.max(2, cw - padW * 2);
          if (g[rowOff + x] > 0) {
            ctx.fillStyle = "#521322";
            ctx.fillRect(px0, ty + 1, cw, Math.max(1, th - 2));
            ctx.fillStyle = "#eec66c";
            ctx.fillRect(tx, py0, tw, ch);
            ctx.fillStyle = "#f9e3a8";
            ctx.fillRect(tx, py0, Math.max(1, Math.floor(tw * 0.28)), ch);
          } else {
            ctx.fillStyle = "#8a6d2e";
            ctx.fillRect(tx + 1, py0, Math.max(1, tw - 2), ch);
            ctx.fillStyle = "#842038";
            ctx.fillRect(px0, ty, cw, th);
            ctx.fillStyle = "#b03250";
            ctx.fillRect(px0, ty, cw, Math.max(1, Math.floor(th * 0.28)));
          }
        }
      }
    } else if (tf.cellDevW >= 2.0 && tf.cellDevH >= 2.0) {
      ctx.fillStyle = state.viewMode === "weave" ? "#eec66c" : "#111412";
      for (let y = y0; y <= y1; y++) {
        const py0 = tf.devY(y);
        const py1 = tf.devY(y + 1);
        const ch = Math.max(1, py1 - py0);
        const rowOff = y * w;
        for (let x = x0; x <= x1; x++) {
          if (g[rowOff + x] > 0) {
            const px0 = tf.devX(x);
            const cw = Math.max(1, tf.devX(x + 1) - px0);
            ctx.fillRect(px0, py0, cw, ch);
          }
        }
      }
    } else {
      // Zoomed-out path: sample only visible viewport pixel rects directly from mip/grid
      const rx0 = Math.max(0, ax), ry0 = Math.max(0, ay);
      const rx1 = Math.min(devW, ax + aw), ry1 = Math.min(devH, ay + ah);
      const rw = rx1 - rx0, rh = ry1 - ry0;
      if (rw > 0 && rh > 0) {
        ctx.fillStyle = state.viewMode === "weave" ? "#eec66c" : "#111412";
        const useMip16 = tf.cellDevW <= 0.12 && state.mip16;
        const useMip4 = !useMip16 && tf.cellDevW <= 0.45 && state.mip4;
        for (let py = ry0; py < ry1; py++) {
          const gy = Math.min(state.picks - 1, Math.max(0, Math.floor((py - tf.devOriginY) / tf.cellDevH)));
          for (let px = rx0; px < rx1; px++) {
            const gx = Math.min(state.ends - 1, Math.max(0, Math.floor((px - tf.devOriginX) / tf.cellDevW)));
            const hit = useMip16
              ? state.mip16[(gy >> 4) * state.mip16W + (gx >> 4)]
              : useMip4
              ? state.mip4[(gy >> 2) * state.mip4W + (gx >> 2)]
              : g[gy * w + gx];
            if (hit > 0) ctx.fillRect(px, py, 1, 1);
          }
        }
      }
    }

    // Missed Lines BLUE diagnostic overlay (Item 2.L3)
    if (state.showMissedLines && state.missedMask && state.missedMask.length === state.ends * state.picks) {
      const m = state.missedMask;
      ctx.fillStyle = "rgba(37, 99, 235, 0.78)";
      for (let y = y0; y <= y1; y++) {
        const py0 = tf.devY(y), ch = Math.max(1, tf.devY(y + 1) - py0);
        const rowOff = y * w;
        for (let x = x0; x <= x1; x++) {
          if (m[rowOff + x] > 0) {
            const px0 = tf.devX(x), cw = Math.max(1, tf.devX(x + 1) - px0);
            ctx.fillRect(px0, py0, cw, ch);
          }
        }
      }
    }

    // Watertight Flood-Fill cavity & exterior diagnostic tint (StrictBoundaryEngine)
    if (state.showWatertightOverlay && state.watertightFillGrid && state.watertightFillGrid.length === state.ends * state.picks) {
      const wf = state.watertightFillGrid;
      const stride = tf.cellDevW >= 1.5 ? 1 : Math.max(1, Math.floor(1.5 / Math.max(0.05, tf.cellDevW)));
      for (let y = y0; y <= y1; y += stride) {
        const py0 = tf.devY(y);
        const ch = Math.max(1, tf.devY(Math.min(state.picks, y + stride)) - py0);
        const rowOff = y * w;
        for (let x = x0; x <= x1; x += stride) {
          const v = wf[rowOff + x];
          if (v === 2) {
            ctx.fillStyle = "rgba(14, 165, 233, 0.14)";
            const px0 = tf.devX(x), cw = Math.max(1, tf.devX(Math.min(state.ends, x + stride)) - px0);
            ctx.fillRect(px0, py0, cw, ch);
          } else if (v === 0) {
            ctx.fillStyle = state.watertightReport?.watertight ? "rgba(245, 158, 11, 0.25)" : "rgba(220, 38, 38, 0.18)";
            const px0 = tf.devX(x), cw = Math.max(1, tf.devX(Math.min(state.ends, x + stride)) - px0);
            ctx.fillRect(px0, py0, cw, ch);
          }
        }
      }
    }

    // Split Compare original left half (Item 3.Z7)
    const splitC = $("onepxSplitCanvas");
    if (state.viewMode === "split" && splitC && splitC.getContext && state.ghostImg && state.ghostLoaded) {
      if (splitC.width !== devW || splitC.height !== devH) { splitC.width = devW; splitC.height = devH; }
      const sctx = splitC.getContext("2d");
      const splitPx = Math.round(devW * state.splitRatio);
      if (sctx.setTransform) sctx.setTransform(1, 0, 0, 1, 0, 0);
      sctx.clearRect(0, 0, devW, devH);
      sctx.save();
      sctx.beginPath();
      sctx.rect(0, 0, splitPx, devH);
      sctx.clip();
      sctx.fillStyle = "#ffffff";
      sctx.fillRect(ax, ay, aw, ah);
      sctx.imageSmoothingEnabled = false;
      sctx.drawImage(state.ghostImg, ax, ay, aw, ah);
      sctx.restore();
      const div = $("onepxSplitDivider");
      if (div) div.style.left = `${Math.round(vw * state.splitRatio)}px`;
    }
  }

  function renderOverlayLayer(tf, vw, vh) {
    const oc = $("onepxOverlayCanvas");
    if (!oc || !oc.getContext) return;
    const dpr = tf.dpr;
    const devW = Math.max(1, Math.round(vw * dpr)), devH = Math.max(1, Math.round(vh * dpr));
    if (oc.width !== devW || oc.height !== devH) { oc.width = devW; oc.height = devH; }

    const ctx = oc.getContext("2d");
    if (ctx.setTransform) ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.clearRect(0, 0, devW, devH);

    const ax = tf.devX(0), ay = tf.devY(0);
    const aw = tf.devX(state.ends) - ax, ah = tf.devY(state.picks) - ay;
    const xStart = Math.max(0, Math.floor(-tf.devOriginX / tf.cellDevW));
    const xEnd = Math.min(state.ends, Math.ceil((devW - tf.devOriginX) / tf.cellDevW));
    const yStart = Math.max(0, Math.floor(-tf.devOriginY / tf.cellDevH));
    const yEnd = Math.min(state.picks, Math.ceil((devH - tf.devOriginY) / tf.cellDevH));

    // Exact CAD Gridlines aligned directly with devX/devY (N1, N4)
    if (state.showGrid && tf.z >= 4) {
      const stepE = Math.max(2, Number(state.groupStepEnds) || 8);
      const stepP = Math.max(2, Number(state.groupStepPicks) || 8);
      const majE = stepE * 10, majP = stepP * 10;

      // Fine 1-cell grid
      ctx.beginPath();
      ctx.strokeStyle = "rgba(15, 81, 50, 0.16)";
      ctx.lineWidth = Math.max(1, Math.round(dpr));
      for (let x = xStart; x <= xEnd; x++) {
        const px = tf.devX(x) + 0.5;
        ctx.moveTo(px, tf.devY(yStart));
        ctx.lineTo(px, tf.devY(yEnd));
      }
      for (let y = yStart; y <= yEnd; y++) {
        const py = tf.devY(y) + 0.5;
        ctx.moveTo(tf.devX(xStart), py);
        ctx.lineTo(tf.devX(xEnd), py);
      }
      ctx.stroke();

      // Bold interval group lines (8 / 10 / 12 / 16 / custom)
      ctx.beginPath();
      ctx.strokeStyle = "rgba(15, 81, 50, 0.45)";
      ctx.lineWidth = Math.max(1.5, 1.5 * dpr);
      for (let x = xStart; x <= xEnd; x++) {
        const bEnd = state.endOrigin === "right" ? state.ends - x : x;
        if (bEnd > 0 && bEnd % stepE === 0 && bEnd % majE !== 0 && bEnd % 100 !== 0) {
          const px = tf.devX(x) + 0.5;
          ctx.moveTo(px, tf.devY(yStart));
          ctx.lineTo(px, tf.devY(yEnd));
        }
      }
      for (let y = yStart; y <= yEnd; y++) {
        const bPick = state.pickOrigin === "bottom" ? state.picks - y : y;
        if (bPick > 0 && bPick % stepP === 0 && bPick % majP !== 0 && bPick % 100 !== 0) {
          const py = tf.devY(y) + 0.5;
          ctx.moveTo(tf.devX(xStart), py);
          ctx.lineTo(tf.devX(xEnd), py);
        }
      }
      ctx.stroke();

      // Extra-bold major lines (10x block or 100)
      ctx.beginPath();
      ctx.strokeStyle = "rgba(15, 81, 50, 0.85)";
      ctx.lineWidth = Math.max(2, 2.2 * dpr);
      for (let x = xStart; x <= xEnd; x++) {
        const bEnd = state.endOrigin === "right" ? state.ends - x : x;
        if (bEnd > 0 && (bEnd % majE === 0 || bEnd % 100 === 0)) {
          const px = tf.devX(x) + 0.5;
          ctx.moveTo(px, tf.devY(yStart));
          ctx.lineTo(px, tf.devY(yEnd));
        }
      }
      for (let y = yStart; y <= yEnd; y++) {
        const bPick = state.pickOrigin === "bottom" ? state.picks - y : y;
        if (bPick > 0 && (bPick % majP === 0 || bPick % 100 === 0)) {
          const py = tf.devY(y) + 0.5;
          ctx.moveTo(tf.devX(xStart), py);
          ctx.lineTo(tf.devX(xEnd), py);
        }
      }
      ctx.stroke();
    }

    // Optional Repeat dashed boundaries (N7)
    if (state.repeatEnds || state.repeatPicks) {
      ctx.save();
      ctx.strokeStyle = "#b45309";
      ctx.lineWidth = Math.max(1.5, 1.5 * dpr);
      if (ctx.setLineDash) ctx.setLineDash([6 * dpr, 4 * dpr]);
      ctx.beginPath();
      if (state.repeatEnds && state.repeatEnds > 0) {
        for (let r = state.repeatEnds; r < state.ends; r += state.repeatEnds) {
          const gx = state.endOrigin === "right" ? state.ends - r : r;
          const px = tf.devX(gx);
          ctx.moveTo(px, ay);
          ctx.lineTo(px, ay + ah);
        }
      }
      if (state.repeatPicks && state.repeatPicks > 0) {
        for (let r = state.repeatPicks; r < state.picks; r += state.repeatPicks) {
          const gy = state.pickOrigin === "bottom" ? state.picks - r : r;
          const py = tf.devY(gy);
          ctx.moveTo(ax, py);
          ctx.lineTo(ax + aw, py);
        }
      }
      ctx.stroke();
      ctx.restore();
    }

    // Artboard border
    ctx.strokeStyle = "#7a7263";
    ctx.lineWidth = Math.max(1, dpr);
    ctx.strokeRect(ax + 0.5, ay + 0.5, aw, ah);

    // Selection Rect (D3 / Z5)
    if (state.selectionRect) {
      const s = normalizeSelectionRect(state.selectionRect);
      const sx0 = tf.devX(s.x0), sy0 = tf.devY(s.y0);
      const sw = tf.devX(s.x1 + 1) - sx0, sh = tf.devY(s.y1 + 1) - sy0;
      ctx.save();
      ctx.fillStyle = "rgba(15, 81, 50, 0.12)";
      ctx.fillRect(sx0, sy0, sw, sh);
      ctx.strokeStyle = "#0f5132";
      ctx.lineWidth = Math.max(1.5, 1.5 * dpr);
      if (ctx.setLineDash) ctx.setLineDash([4 * dpr, 3 * dpr]);
      ctx.strokeRect(sx0, sy0, sw, sh);
      ctx.restore();
    }

    // Mirror Symmetry Center Axes overlay (Ref Video 00:02-00:16)
    if (state.mirrorMode !== "none") {
      ctx.save();
      ctx.strokeStyle = "rgba(37, 99, 235, 0.78)";
      ctx.lineWidth = Math.max(1.5, 1.5 * dpr);
      if (ctx.setLineDash) ctx.setLineDash([5 * dpr, 4 * dpr]);
      ctx.beginPath();
      if (state.mirrorMode === "h" || state.mirrorMode === "quad") {
        const mx = tf.devX(state.ends * 0.5);
        ctx.moveTo(mx, ay); ctx.lineTo(mx, ay + ah);
      }
      if (state.mirrorMode === "v" || state.mirrorMode === "quad") {
        const my = tf.devY(state.picks * 0.5);
        ctx.moveTo(ax, my); ctx.lineTo(ax + aw, my);
      }
      ctx.stroke();
      ctx.restore();
    }

    // Join-Gap or Straight Line live preview (E3, mirrored if active)
    if ((state.tool === "bridge" && state.bridgeStart && state.hoverCell) || (state.tool === "line" && state.lineStart && state.hoverCell)) {
      const p0 = state.tool === "bridge" ? state.bridgeStart : state.lineStart;
      const pts = bresenhamLine(p0.x, p0.y, state.hoverCell.x, state.hoverCell.y);
      ctx.fillStyle = state.drawValue === 0 && state.tool === "line" ? "rgba(255, 255, 255, 0.9)" : "rgba(15, 81, 50, 0.65)";
      for (const [px, py] of pts) {
        for (const [mx, my] of mirrorCoords(px, py)) {
          if (mx >= 0 && my >= 0 && mx < state.ends && my < state.picks) {
            ctx.fillRect(tf.devX(mx), tf.devY(my), Math.max(2, tf.cellDevW), Math.max(2, tf.cellDevH));
          }
        }
      }
    }

    // Interactive Cubic Bezier Curve overlay with Blue Anchors & Green Tangent Handles (Ref Video 00:35-00:46)
    if (state.bezierCurve) {
      const b = state.bezierCurve;
      const bPts = rasterizeCubicBezierCells(b.p0, b.c1, b.c2, b.p3);
      for (const [bx, by] of bPts) {
        for (const [mx, my] of mirrorCoords(bx, by)) {
          if (mx >= 0 && my >= 0 && mx < state.ends && my < state.picks) {
            ctx.fillStyle = state.drawValue === 0 ? "#ffffff" : "#0f5132";
            ctx.fillRect(tf.devX(mx), tf.devY(my), Math.max(2, tf.cellDevW), Math.max(2, tf.cellDevH));
            if (state.drawValue === 0) {
              ctx.strokeStyle = "rgba(37, 99, 235, 0.65)";
              ctx.lineWidth = Math.max(1, dpr);
              ctx.strokeRect(tf.devX(mx), tf.devY(my), Math.max(2, tf.cellDevW), Math.max(2, tf.cellDevH));
            }
          }
        }
      }

      const toDev = (pt) => [tf.devX(pt.x) + tf.cellDevW * 0.5, tf.devY(pt.y) + tf.cellDevH * 0.5];
      const [dx0, dy0] = toDev(b.p0), [dc1x, dc1y] = toDev(b.c1), [dc2x, dc2y] = toDev(b.c2), [dx3, dy3] = toDev(b.p3);
      ctx.save();
      ctx.strokeStyle = "rgba(22, 163, 74, 0.9)";
      ctx.lineWidth = Math.max(1.4, 1.4 * dpr);
      ctx.beginPath();
      ctx.moveTo(dx0, dy0); ctx.lineTo(dc1x, dc1y);
      ctx.moveTo(dx3, dy3); ctx.lineTo(dc2x, dc2y);
      ctx.stroke();

      const rG = Math.max(4, 5.5 * dpr);
      for (const [gx, gy] of [[dc1x, dc1y], [dc2x, dc2y]]) {
        ctx.fillStyle = "#16a34a";
        if (typeof ctx.arc === "function") {
          ctx.beginPath(); ctx.arc(gx, gy, rG, 0, Math.PI * 2); ctx.fill();
          ctx.strokeStyle = "#ffffff"; ctx.lineWidth = Math.max(1, 1.4 * dpr); ctx.stroke();
        } else {
          ctx.fillRect(gx - rG, gy - rG, rG * 2, rG * 2);
        }
      }
      const rB = Math.max(4, 5.5 * dpr);
      for (const [bx, by] of [[dx0, dy0], [dx3, dy3]]) {
        ctx.fillStyle = "#2563eb";
        ctx.fillRect(bx - rB, by - rB, rB * 2, rB * 2);
        ctx.strokeStyle = "#ffffff"; ctx.lineWidth = Math.max(1, 1.4 * dpr);
        ctx.strokeRect(bx - rB, by - rB, rB * 2, rB * 2);
      }
      ctx.restore();
    }

    // Focused Issue RED marker (E1)
    if (state.focusMarker) {
      const fx = tf.devX(state.focusMarker.x), fy = tf.devY(state.focusMarker.y);
      const fw = Math.max(4, tf.cellDevW), fh = Math.max(4, tf.cellDevH);
      ctx.save();
      ctx.fillStyle = "rgba(220, 38, 38, 0.42)";
      ctx.fillRect(fx, fy, fw, fh);
      ctx.strokeStyle = "#dc2626";
      ctx.lineWidth = Math.max(2.5, 2.5 * dpr);
      ctx.strokeRect(fx - 4 * dpr, fy - 4 * dpr, fw + 8 * dpr, fh + 8 * dpr);
      ctx.restore();
    }

    // Watertight blocks2x2 & border leak highlights
    if (state.showWatertightOverlay && state.watertightReport) {
      const { blocks2x2 = [], leakedBorderCoords = [] } = state.watertightReport;
      if (blocks2x2.length > 0 || leakedBorderCoords.length > 0) {
        ctx.save();
        ctx.strokeStyle = "#dc2626";
        ctx.fillStyle = "rgba(220, 38, 38, 0.35)";
        ctx.lineWidth = Math.max(2, 2 * dpr);
        for (let i = 0; i < Math.min(200, blocks2x2.length); i++) {
          const b = blocks2x2[i];
          const bx = tf.devX(b.x), by = tf.devY(b.y);
          const bw = Math.max(4, tf.devX(b.x + 2) - bx), bh = Math.max(4, tf.devY(b.y + 2) - by);
          ctx.fillRect(bx, by, bw, bh);
          ctx.strokeRect(bx, by, bw, bh);
        }
        for (let i = 0; i < Math.min(200, leakedBorderCoords.length); i++) {
          const l = leakedBorderCoords[i];
          const lx = tf.devX(l.x), ly = tf.devY(l.y);
          const lw = Math.max(3, tf.cellDevW), lh = Math.max(3, tf.cellDevH);
          ctx.fillRect(lx, ly, lw, lh);
        }
        ctx.restore();
      }
    }

    // Brush / Cell cursor indicator (E3)
    if (state.hoverCell) {
      const hx = tf.devX(state.hoverCell.x), hy = tf.devY(state.hoverCell.y);
      ctx.strokeStyle = state.tool === "recover" ? "#2563eb" : "#0f5132";
      ctx.lineWidth = Math.max(1.5, 1.5 * dpr);
      ctx.strokeRect(hx, hy, Math.max(2, tf.cellDevW), Math.max(2, tf.cellDevH));
    }
  }

  function renderMiniMap(tf, vw, vh) {
    const mm = $("onepxMiniMap");
    if (!mm || !mm.getContext) return;
    const mctx = mm.getContext("2d");
    const mw = mm.width, mh = mm.height;
    mctx.fillStyle = "#fbfaf7";
    mctx.fillRect(0, 0, mw, mh);

    const scale = Math.min((mw - 8) / Math.max(1, state.ends), (mh - 8) / Math.max(1, state.picks));
    const dw = Math.max(1, Math.round(state.ends * scale));
    const dh = Math.max(1, Math.round(state.picks * scale));
    const ox = Math.floor((mw - dw) / 2), oy = Math.floor((mh - dh) / 2);

    mctx.fillStyle = "#ffffff";
    mctx.fillRect(ox, oy, dw, dh);
    mctx.strokeStyle = "#c8c1b4";
    mctx.strokeRect(ox, oy, dw, dh);

    mctx.fillStyle = "#17201b";
    for (let py = 0; py < dh; py++) {
      const gy = Math.min(state.picks - 1, Math.floor((py / dh) * state.picks));
      for (let px = 0; px < dw; px++) {
        const gx = Math.min(state.ends - 1, Math.floor((px / dw) * state.ends));
        const val = state.mip16
          ? state.mip16[(gy >> 4) * state.mip16W + (gx >> 4)]
          : state.grid[gy * state.ends + gx];
        if (val > 0) mctx.fillRect(ox + px, oy + py, 1, 1);
      }
    }

    // Current viewport box
    const vx0 = (-tf.devOriginX / tf.cellDevW) * scale;
    const vy0 = (-tf.devOriginY / tf.cellDevH) * scale;
    const vbw = ((vw * tf.dpr) / tf.cellDevW) * scale;
    const vbh = ((vh * tf.dpr) / tf.cellDevH) * scale;
    mctx.strokeStyle = "#0f5132";
    mctx.lineWidth = 1.6;
    mctx.strokeRect(ox + vx0, oy + vy0, Math.max(4, vbw), Math.max(4, vbh));
  }

  function renderLoupe() {
    const lc = $("onepxLoupeCanvas");
    if (!lc || !lc.getContext || !state.showLoupe || !state.hoverCell) return;
    const ctx = lc.getContext("2d");
    const n = state.loupeCells || 21;
    const half = Math.floor(n / 2);
    const cellPx = Math.floor(lc.width / n);
    const cx = state.hoverCell.x, cy = state.hoverCell.y;
    ctx.fillStyle = "#ffffff";
    ctx.fillRect(0, 0, lc.width, lc.height);

    for (let dy = -half; dy <= half; dy++) {
      const gy = cy + dy;
      const py = (dy + half) * cellPx;
      for (let dx = -half; dx <= half; dx++) {
        const gx = cx + dx;
        const px = (dx + half) * cellPx;
        if (gx < 0 || gy < 0 || gx >= state.ends || gy >= state.picks) {
          ctx.fillStyle = "#e5e0d4";
          ctx.fillRect(px, py, cellPx, cellPx);
        } else if (state.grid[gy * state.ends + gx] > 0) {
          ctx.fillStyle = "#111412";
          ctx.fillRect(px, py, cellPx, cellPx);
        }
        ctx.strokeStyle = "rgba(15, 81, 50, 0.22)";
        ctx.strokeRect(px + 0.5, py + 0.5, cellPx, cellPx);
      }
    }
    const mid = half * cellPx;
    ctx.strokeStyle = "#dc2626";
    ctx.lineWidth = 2;
    ctx.strokeRect(mid + 1, mid + 1, cellPx - 2, cellPx - 2);
    ctx.fillStyle = "rgba(15, 81, 50, 0.88)";
    ctx.fillRect(0, lc.height - 18, lc.width, 18);
    ctx.fillStyle = "#ffffff";
    ctx.font = "700 10px ui-monospace, Menlo, monospace";
    ctx.fillText(`E:${toEndNum(cx)}  P:${toPickNum(cy)}  V:${state.hoverCell.value}`, 6, lc.height - 5);
  }

  function render() {
    const vp = $("onepxViewport");
    if (!vp) return;
    const vw = vp.clientWidth || 600;
    const vh = vp.clientHeight || 400;
    const tf = getTransform();
    renderPixelLayer(tf, vw, vh);
    renderOverlayLayer(tf, vw, vh);
    renderRulers(tf, vw, vh);
    renderMiniMap(tf, vw, vh);
    renderLoupe();
  }

  /* ── Cursor-Centered Discrete & Smooth Zooming (Z1, Z5, T3) ── */
  function setZoom(nextZoom, anchorX, anchorY) {
    const vp = $("onepxViewport");
    const oldTf = getTransform();
    let clamped = Math.max(0.25, Math.min(64, Number(nextZoom) || 1));
    if (clamped >= 4) clamped = Math.max(4, Math.round(clamped));

    const cx = anchorX !== undefined ? anchorX : (vp ? (vp.clientWidth || 600) / 2 : 300);
    const cy = anchorY !== undefined ? anchorY : (vp ? (vp.clientHeight || 400) / 2 : 200);
    const gx = (cx * oldTf.dpr - oldTf.devOriginX) / oldTf.cellDevW;
    const gy = (cy * oldTf.dpr - oldTf.devOriginY) / oldTf.cellDevH;

    state.zoom = clamped;
    const newTf = getTransform();
    state.panX = (cx * newTf.dpr - gx * newTf.cellDevW) / newTf.dpr;
    state.panY = (cy * newTf.dpr - gy * newTf.cellDevH) / newTf.dpr;

    syncControlsFromState();
    render();
  }

  function zoomIn() {
    const next = ZOOM_LEVELS.find((z) => z > state.zoom + 0.01) || 64;
    setZoom(next);
  }

  function zoomOut() {
    const rev = [...ZOOM_LEVELS].reverse();
    const prev = rev.find((z) => z < state.zoom - 0.01) || 0.25;
    setZoom(prev);
  }

  function fit() {
    const vp = $("onepxViewport");
    const vw = vp ? vp.clientWidth || 600 : 600;
    const vh = vp ? vp.clientHeight || 400 : 400;
    const ratioY = state.cellRatioMode === "point_paper" ? (Number(state.epi) || 192) / Math.max(1, Number(state.ppi) || 60) : 1;
    const zx = (vw - 32) / Math.max(1, state.ends);
    const zy = (vh - 32) / Math.max(1, state.picks * ratioY);
    state.zoom = Math.max(0.25, Math.min(24, Math.min(zx, zy)));
    const tf = getTransform();
    state.panX = Math.round((vw - state.ends * tf.sx) / 2);
    state.panY = Math.round((vh - state.picks * tf.sy) / 2);
    syncControlsFromState();
    render();
  }

  function fitWidth() {
    const vp = $("onepxViewport");
    const vw = vp ? vp.clientWidth || 600 : 600;
    state.zoom = Math.max(0.25, Math.min(16, (vw - 24) / Math.max(1, state.ends)));
    const tf = getTransform();
    state.panX = Math.round((vw - state.ends * tf.sx) / 2);
    state.panY = 16;
    syncControlsFromState();
    render();
  }

  function normalizeSelectionRect(r) {
    return {
      x0: Math.max(0, Math.min(r.x0, r.x1)),
      y0: Math.max(0, Math.min(r.y0, r.y1)),
      x1: Math.min(state.ends - 1, Math.max(r.x0, r.x1)),
      y1: Math.min(state.picks - 1, Math.max(r.y0, r.y1)),
    };
  }

  function zoomToSelection() {
    if (!state.selectionRect) return fit();
    const s = normalizeSelectionRect(state.selectionRect);
    const vp = $("onepxViewport");
    const vw = vp ? vp.clientWidth || 600 : 600;
    const vh = vp ? vp.clientHeight || 400 : 400;
    const sw = Math.max(1, s.x1 - s.x0 + 1), sh = Math.max(1, s.y1 - s.y0 + 1);
    const zx = (vw - 40) / sw, zy = (vh - 40) / sh;
    state.zoom = Math.max(1, Math.min(32, Math.floor(Math.min(zx, zy))));
    const tf = getTransform();
    const cx = (s.x0 + s.x1 + 1) / 2, cy = (s.y0 + s.y1 + 1) / 2;
    state.panX = Math.round(vw / 2 - cx * tf.sx);
    state.panY = Math.round(vh / 2 - cy * tf.sy);
    syncControlsFromState();
    render();
  }

  /* ── Backend Actions ── */
  async function ensureProject() {
    if (state.projectId) return state.projectId;
    const data = await apiJson("/api/onepx/new", "POST", {
      name: state.name,
      calibration: buildCalibrationPayload({ target_ends: 400, target_picks: 300, size_locked: true }),
      pipeline: buildPipelinePayload(),
    });
    applyProjectResponse(data, true);
    return state.projectId;
  }

  async function loadPresets() {
    try {
      const data = await apiJson("/api/onepx/presets", "GET");
      state.numberingPresets = data.numbering_presets || [];
      const sel = $("onepxNumPreset");
      if (sel) {
        sel.innerHTML =
          '<option value="">Choose Preset…</option>' +
          state.numberingPresets.map((p) => `<option value="${p.id}">${p.name}</option>`).join("");
      }
    } catch (_) {}
  }

  async function getStrictBoundaryEngine() {
    return root.StrictBoundaryEngine || (await import("/static/onepx/strictBoundaryEngine.js"));
  }

  async function importDottedFile(file) {
    if (!file) return;
    showProgress(`Reconstructing dotted 1-px lines from ${file.name}…`, 35);
    try {
      const form = new FormData();
      form.append("file", file);
      form.append("calibration", JSON.stringify(buildCalibrationPayload({ size_locked: true })));
      form.append("pipeline", JSON.stringify(buildPipelinePayload({ line_mode: "centerline", line_width: 1 })));
      const res = await fetch("/api/onepx/dot2line", { method: "POST", body: form });
      const data = await res.json();
      if (!res.ok) {
        state.dot2lineReport = { warning: data.warning || data.error || "Not a valid 1-on/1-off dotted file." };
        syncControlsFromState();
        throw new Error(data.warning || data.error || "Dotted conversion failed");
      }
      state.focusMarker = null;
      state.activeIssueIdx = -1;
      state.dot2lineReport = data.dot2line_report || null;
      applyProjectResponse(data, true);
    } catch (err) {
      alert(`Dotted -> 1-Px warning: ${err.message}`);
    } finally {
      hideProgress();
    }
  }

  async function reconvertProjectAsDotted() {
    await ensureProject();
    if (!state.projectId || !state.hasOriginal) {
      alert("Upload a 1-on/1-off dotted .bmp/.png/.jpg image first.");
      return;
    }
    showProgress("Re-converting original image as 1-on/1-off dotted…", 45);
    try {
      const res = await fetch(`/api/onepx/project/${state.projectId}/dot2line`, { method: "POST" });
      const data = await res.json();
      if (!res.ok) {
        state.dot2lineReport = { warning: data.warning || data.error || "Input is not 1-on/1-off dotted." };
        syncControlsFromState();
        throw new Error(data.warning || data.error || "Dotted conversion rejected");
      }
      state.focusMarker = null;
      state.dot2lineReport = data.dot2line_report || null;
      applyProjectResponse(data, false);
    } catch (err) {
      alert(`Dot Re-Convert warning: ${err.message}`);
    } finally {
      hideProgress();
    }
  }

  async function enforceStrictBoundaryAction() {
    await ensureProject();
    const sbe = await getStrictBoundaryEngine();
    let updated = state.grid;
    if (state.boundaryMode === "strict-4-connected") {
      updated = sbe.toStrict1PxFourConnected(state.grid, state.ends, state.picks);
      state.connectivity = 4;
    } else {
      updated = new Uint8Array(state.grid);
    }
    const sealedPreview = sbe.closeAndFillMotif(updated, state.ends, state.picks, state.boundaryMode, 0);
    const val = sbe.validateWatertight(sealedPreview, state.ends, state.picks);

    state.grid = updated;
    const data = await apiJson(`/api/onepx/project/${state.projectId}/edit`, "POST", {
      grid_b64: encodeBase64Bytes(updated),
      calibration: buildCalibrationPayload(),
      pipeline: buildPipelinePayload({ connectivity: state.boundaryMode === "strict-4-connected" ? 4 : 8 }),
      push_undo: true,
      validate: true,
    });
    applyProjectResponse(data, false);
    state.watertightFillGrid = sealedPreview;
    state.watertightReport = val;
    state.showWatertightOverlay = true;
    syncControlsFromState();
    render();
  }

  async function autoCloseAndFillTestAction() {
    await ensureProject();
    const sbe = await getStrictBoundaryEngine();
    const sealedRes = sbe.analyzeAndSealMotif(
      state.grid,
      state.ends,
      state.picks,
      state.boundaryMode,
      state.maxCloseGap
    );
    state.grid = sealedRes.outlineBinary;
    if (state.boundaryMode === "strict-4-connected") state.connectivity = 4;

    const data = await apiJson(`/api/onepx/project/${state.projectId}/edit`, "POST", {
      grid_b64: encodeBase64Bytes(sealedRes.outlineBinary),
      calibration: buildCalibrationPayload(),
      pipeline: buildPipelinePayload({ connectivity: state.boundaryMode === "strict-4-connected" ? 4 : 8 }),
      push_undo: true,
      validate: true,
    });
    applyProjectResponse(data, false);
    state.watertightFillGrid = sealedRes.grid;
    state.watertightReport = sealedRes.validation;
    state.showWatertightOverlay = true;
    if (!sealedRes.validation.watertight) {
      const target = sealedRes.validation.blocks2x2[0] || sealedRes.validation.leakedBorderCoords[0];
      if (target) state.focusMarker = { x: target.x, y: target.y };
    } else {
      state.focusMarker = null;
    }
    syncControlsFromState();
    render();
  }

  async function validateWatertightAction() {
    await ensureProject();
    const sbe = await getStrictBoundaryEngine();
    const sealedRes = sbe.analyzeAndSealMotif(
      state.grid,
      state.ends,
      state.picks,
      state.boundaryMode,
      0
    );
    state.watertightFillGrid = sealedRes.grid;
    state.watertightReport = sealedRes.validation;
    state.showWatertightOverlay = true;
    if (!sealedRes.validation.watertight) {
      const firstIssue = sealedRes.validation.blocks2x2[0] || sealedRes.validation.leakedBorderCoords[0];
      if (firstIssue) {
        zoomToCoord(firstIssue.x, firstIssue.y, "Watertight Check", Math.max(8, state.zoom));
      }
    }
    syncControlsFromState();
    render();
  }

  async function importFile(file) {
    if (!file) return;
    showProgress(`Converting ${file.name}…`, 25);
    try {
      const form = new FormData();
      form.append("file", file);
      form.append("calibration", JSON.stringify(buildCalibrationPayload({ size_locked: true })));
      form.append("pipeline", JSON.stringify(buildPipelinePayload({ auto_line_mode: true })));
      const res = await fetch("/api/onepx/import", { method: "POST", body: form });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "Import failed");
      state.focusMarker = null;
      state.activeIssueIdx = -1;
      applyProjectResponse(data, true);
    } catch (err) {
      alert(`Import failed: ${err.message}`);
    } finally {
      hideProgress();
    }
  }

  function schedulePipelinePreview() {
    if (!state.projectId) return;
    if (state.previewTimer) clearTimeout(state.previewTimer);
    state.previewTimer = setTimeout(runPipelinePreviewNow, 110);
  }

  async function runPipelinePreviewNow() {
    if (!state.projectId) return;
    showProgress("Re-extracting from original artwork…", 45);
    try {
      const data = await apiJson(`/api/onepx/project/${state.projectId}/preview`, "POST", {
        calibration: buildCalibrationPayload(),
        pipeline: buildPipelinePayload(),
      });
      state.focusMarker = null;
      applyProjectResponse(data, false);
    } catch (err) {
      alert(`Conversion failed: ${err.message}`);
    } finally {
      hideProgress();
    }
  }

  async function pushCalibrationUpdate() {
    syncControlsFromState();
    render();
    if (!state.projectId) return;
    try {
      const data = await apiJson(`/api/onepx/project/${state.projectId}/edit`, "POST", {
        calibration: buildCalibrationPayload(),
        push_undo: false,
        validate: true,
      });
      applyProjectResponse(data, false);
    } catch (_) {}
  }

  async function applyUnlockedSize() {
    const newEnds = Math.max(8, Math.min(24000, Math.round(Number($("onepxEnds")?.value || state.ends))));
    const newPicks = Math.max(8, Math.min(24000, Math.round(Number($("onepxPicks")?.value || state.picks))));
    await ensureProject();
    showProgress(`Re-processing from original art at ${newEnds}×${newPicks}…`, 25);
    try {
      const data = await apiJson(`/api/onepx/project/${state.projectId}/apply`, "POST", {
        calibration: buildCalibrationPayload({ size_locked: false, target_ends: newEnds, target_picks: newPicks }),
        pipeline: buildPipelinePayload(),
      });
      if (data.mode === "async" && data.job_id) pollJob(data.job_id, true);
      else {
        state.focusMarker = null;
        applyProjectResponse(data, true);
        hideProgress();
      }
    } catch (err) {
      hideProgress();
      alert(`Resize failed: ${err.message}`);
    }
  }

  function pollJob(jobId, fitAfter) {
    if (state.pollTimer) clearInterval(state.pollTimer);
    state.pollTimer = setInterval(async () => {
      try {
        const st = await apiJson(`/api/onepx/jobs/${jobId}`, "GET");
        showProgress(st.message || "Processing…", Math.round((st.progress || 0) * 100));
        if (st.status === "done") {
          clearInterval(state.pollTimer); state.pollTimer = null; hideProgress();
          if (st.result) applyProjectResponse(st.result, fitAfter);
        } else if (st.status === "error") {
          clearInterval(state.pollTimer); state.pollTimer = null; hideProgress();
          alert(st.error || "Background job failed");
        }
      } catch (_) {
        clearInterval(state.pollTimer); state.pollTimer = null; hideProgress();
      }
    }, 250);
  }

  async function commitAction(actionObj) {
    if (!state.projectId) return;
    try {
      const data = await apiJson(`/api/onepx/project/${state.projectId}/edit`, "POST", {
        action: actionObj,
        push_undo: true,
        validate: true,
      });
      applyProjectResponse(data, false);
    } catch (err) {
      alert(`Edit failed: ${err.message}`);
    }
  }

  async function refreshMissedLinesOverlay() {
    if (!state.projectId) return;
    try {
      const data = await apiJson(`/api/onepx/project/${state.projectId}/missed-lines`, "POST", {});
      state.missedMask = decodeBase64Bytes(data.missed_b64);
      state.missedCount = Number(data.missed_count || 0);
      const banner = $("onepxMissedSummary");
      if (banner) {
        banner.textContent = `Missed faint/original pixels highlighted in BLUE: ${state.missedCount}. Use Recover Brush (R) to restore locally.`;
        setHidden(banner, !state.showMissedLines);
      }
      render();
    } catch (_) {}
  }

  async function loadRegionPreview() {
    if (!state.projectId || typeof root.Image !== "function") return;
    try {
      const data = await apiJson(`/api/onepx/project/${state.projectId}/region-preview`, "POST", {
        cad_fill_mode: state.connectivity === 4 ? "8-way" : "4-way",
      });
      if (data.preview_b64) {
        const img = new root.Image();
        state.regionsLoaded = false;
        img.onload = () => { state.regionsLoaded = true; render(); };
        img.src = data.preview_b64;
        state.regionsImg = img;
      }
    } catch (_) {}
  }

  async function runAutoFix(targetCode) {
    if (!state.projectId) return;
    try {
      const sum = await apiJson(`/api/onepx/project/${state.projectId}/autofix-preview`, "POST", { code: targetCode || null });
      const msg = `Apply ${targetCode || "Auto-Fix All"}?\nIssues: ${sum.issues_before} → ${sum.issues_after}\nPixels added: ${sum.added_pixels}, removed: ${sum.removed_pixels}`;
      if (typeof root.confirm === "function" && !root.confirm(msg)) return;
      const data = await apiJson(`/api/onepx/project/${state.projectId}/autofix`, "POST", { code: targetCode || null });
      state.focusMarker = null;
      applyProjectResponse(data, false);
    } catch (err) {
      alert(`Auto-Fix failed: ${err.message}`);
    }
  }

  async function undo() {
    if (!state.projectId || !state.canUndo) return;
    applyProjectResponse(await apiJson(`/api/onepx/project/${state.projectId}/undo`, "POST", {}), false);
  }

  async function redo() {
    if (!state.projectId || !state.canRedo) return;
    applyProjectResponse(await apiJson(`/api/onepx/project/${state.projectId}/redo`, "POST", {}), false);
  }

  function triggerBlobDownload(bytes, filename, mime, dataB64) {
    if (root.webkit?.messageHandlers?.dotline?.postMessage) {
      root.webkit.messageHandlers.dotline.postMessage({
        action: "saveToDownloads",
        filename: filename || "dotline_export.bmp",
        data_b64: dataB64 || encodeBase64Bytes(bytes),
      });
      return "native_downloads";
    }
    const blob = new Blob([bytes], { type: mime || "application/octet-stream" });
    const url = URL.createObjectURL(blob);
    const a = doc.createElement("a");
    a.href = url;
    a.download = filename;
    doc.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
    return "browser_downloads";
  }

  function onNativeSaved(savedFilename) {
    const vBox = $("onepxDownloadVerifyMsg");
    if (!vBox || !savedFilename) return;
    vBox.textContent = `✅ Saved directly to ~/Downloads/${savedFilename}`;
    vBox.classList.remove("bad");
    setHidden(vBox, false);
  }

  async function exportFormat(formatId) {
    await ensureProject();
    state.name = $("onepxDesignName")?.value?.trim() || state.name;
    const vBox = $("onepxDownloadVerifyMsg");
    setHidden(vBox, true);
    try {
      await apiJson(`/api/onepx/project/${state.projectId}/edit`, "POST", { name: state.name, push_undo: false, validate: false });
      const paper = $("onepxPaperSize")?.value || "A4";
      const cpp = Number($("onepxCellsPerPage")?.value || 80);
      const weaveId = $("onepxWeaveSelect")?.value || "damask_twill_3_1";
      const sssScale = Number($("onepxSssScale")?.value || 1);
      const data = await apiJson(`/api/onepx/project/${state.projectId}/export`, "POST", {
        format_id: formatId,
        dpi: state.epi,
        naming_style: "cad",
        paper_size: paper,
        cells_per_page: cpp,
        weave_id: weaveId,
        sss_scale: sssScale,
        verify: true,
        as_json: true,
      });
      const target = triggerBlobDownload(decodeBase64Bytes(data.data_b64), data.filename, data.mime_type, data.data_b64);
      if (vBox) {
        const ver = data.verification;
        const destLabel = target === "native_downloads" ? `~/Downloads/${data.filename}` : data.filename;
        vBox.textContent = ver
          ? `✅ Saved to Downloads (${destLabel}): ${ver.width}×${ver.height}, ${ver.color_count} colors.`
          : `✅ Saved to Downloads: ${destLabel}`;
        vBox.classList.remove("bad");
        setHidden(vBox, false);
      }
    } catch (err) {
      if (vBox) {
        vBox.textContent = `❌ Export / Verification error: ${err.message}`;
        vBox.classList.add("bad");
        setHidden(vBox, false);
      } else alert(err.message);
    }
  }

  async function exportSectionCropBtn(allSections) {
    await ensureProject();
    const vBox = $("onepxDownloadVerifyMsg");
    try {
      const body = allSections ? { all_sections: true, format_id: "bmp_1bit" } : (() => {
        if (!state.selectionRect) throw new Error("Draw a rectangle with Select tool (X) first.");
        const s = normalizeSelectionRect(state.selectionRect);
        return {
          end_start: toEndNum(s.x0), end_end: toEndNum(s.x1),
          pick_start: toPickNum(s.y0), pick_end: toPickNum(s.y1),
          section_name: "Custom_Selection", format_id: "bmp_1bit",
        };
      })();
      const data = await apiJson(`/api/onepx/project/${state.projectId}/export-section`, "POST", body);
      const target = triggerBlobDownload(decodeBase64Bytes(data.data_b64), data.filename, data.mime_type, data.data_b64);
      if (vBox) {
        vBox.textContent = target === "native_downloads"
          ? `✅ Saved crop to ~/Downloads/${data.filename}`
          : `✅ Crop Export Verified: ${data.filename}`;
        vBox.classList.remove("bad");
        setHidden(vBox, false);
      }
    } catch (err) {
      if (vBox) {
        vBox.textContent = `❌ ${err.message}`;
        vBox.classList.add("bad");
        setHidden(vBox, false);
      } else alert(err.message);
    }
  }

  function updateHoverStatus(cell) {
    const coordsEl = $("onepxStatusCoords");
    if (!coordsEl) return;
    if (!cell) {
      coordsEl.textContent = "End: 0  Pick: 0  Val: 0  Hook: #0  Section: —";
      return;
    }
    const rgb = state.hasOriginal ? sampleOriginalRgb(cell.x, cell.y) : null;
    const rgbStr = rgb ? `OrigRGB: (${rgb[0]},${rgb[1]},${rgb[2]})` : "";
    coordsEl.textContent = `End: ${cell.end}  Pick: ${cell.pick}  Val: ${cell.value}  Hook: #${cell.hook}  Section: ${cell.section}  ${rgbStr}`;
  }

  /* ── Canvas Pointer, Wheel, Loupe, Split & MiniMap Events ── */
  function bindCanvasEvents() {
    if (!doc) return;
    const vp = $("onepxViewport");
    if (!vp) return;

    let panStartX = 0, panStartY = 0, panOriginX = 0, panOriginY = 0;

    const hitTestBezier = (clientX, clientY) => {
      if (!state.bezierCurve) return null;
      const rect = vp.getBoundingClientRect();
      const tf = getTransform();
      const devX = (clientX - rect.left) * tf.dpr, devY = (clientY - rect.top) * tf.dpr;
      const thr = 13 * tf.dpr;
      for (const key of ["p0", "p3", "c1", "c2"]) {
        const pt = state.bezierCurve[key];
        const hx = tf.devX(pt.x) + tf.cellDevW * 0.5, hy = tf.devY(pt.y) + tf.cellDevH * 0.5;
        if (Math.hypot(devX - hx, devY - hy) <= thr) return key;
      }
      return null;
    };

    const commitOnepxBezier = async () => {
      if (!state.bezierCurve) return;
      const b = state.bezierCurve;
      state.bezierCurve = null;
      syncControlsFromState();
      render();
      await commitAction({
        tool: "bezier",
        x0: b.p0.x, y0: b.p0.y,
        cx1: b.c1.x, cy1: b.c1.y,
        cx2: b.c2.x, cy2: b.c2.y,
        x1: b.p3.x, y1: b.p3.y,
        value: state.drawValue,
        mirror_mode: state.mirrorMode,
      });
    };

    const cancelOnepxBezier = () => {
      state.bezierCurve = null;
      syncControlsFromState();
      render();
    };

    state._commitBezier = commitOnepxBezier;
    state._cancelBezier = cancelOnepxBezier;

    vp.addEventListener("pointerdown", async (e) => {
      if (e.target === $("onepxMiniMap") || e.target === $("onepxSplitDivider")) return;
      await ensureProject();
      const usePan = state.tool === "pan" || state.spaceDown || e.button === 1 || e.button === 2;
      if (usePan) {
        state.isPanning = true;
        panStartX = e.clientX; panStartY = e.clientY;
        panOriginX = state.panX; panOriginY = state.panY;
        return;
      }

      const cell = screenToCell(e.clientX, e.clientY);
      if (!cell) return;

      if (state.tool === "eyedropper") {
        const rgb = sampleOriginalRgb(cell.x, cell.y);
        if (rgb) {
          state.extractColors.push(rgb);
          state.colorExtractEnabled = true;
          syncControlsFromState();
          runPipelinePreviewNow();
        }
        return;
      }

      if (state.tool === "select") {
        state.selectStart = { x: cell.x, y: cell.y };
        state.selectionRect = { x0: cell.x, y0: cell.y, x1: cell.x, y1: cell.y };
        render();
        return;
      }

      if (state.tool === "bridge") {
        if (!state.bridgeStart) {
          state.bridgeStart = { x: cell.x, y: cell.y };
          syncControlsFromState();
          render();
        } else {
          const s = state.bridgeStart;
          state.bridgeStart = null;
          syncControlsFromState();
          await commitAction({ tool: "bridge", x0: s.x, y0: s.y, x1: cell.x, y1: cell.y });
        }
        return;
      }

      if (state.tool === "fill") {
        await commitAction({
          tool: "fill",
          x: cell.x,
          y: cell.y,
          value: state.drawValue,
          cad_fill_mode: state.connectivity === 4 ? "8-way" : "4-way",
          mirror_mode: state.mirrorMode,
        });
        return;
      }

      if (state.tool === "bezier") {
        const hit = hitTestBezier(e.clientX, e.clientY);
        if (hit && state.bezierCurve) {
          state.bezierCurve.activeHandle = hit;
        } else {
          if (state.bezierCurve) await commitOnepxBezier();
          state.bezierCurve = {
            p0: { x: cell.x, y: cell.y },
            c1: { x: cell.x, y: cell.y },
            c2: { x: cell.x, y: cell.y },
            p3: { x: cell.x, y: cell.y },
            activeHandle: "creating",
          };
          syncControlsFromState();
        }
        render();
        return;
      }

      if (state.tool === "line") {
        state.lineStart = { x: cell.x, y: cell.y };
        render();
        return;
      }

      if (state.tool === "pencil" || state.tool === "eraser" || state.tool === "recover") {
        state.drawing = true;
        state.strokeDirty = true;
        state.lastCell = { x: cell.x, y: cell.y };
        state.strokePts = [[cell.x, cell.y]];
        if (state.tool !== "recover") {
          const val = state.tool === "pencil" ? state.drawValue : 0;
          for (const [mx, my] of mirrorCoords(cell.x, cell.y)) {
            if (mx >= 0 && my >= 0 && mx < state.ends && my < state.picks) {
              state.grid[my * state.ends + mx] = val;
            }
          }
        }
        render();
      }
    });

    vp.addEventListener("pointermove", (e) => {
      if (state.splitDragging) {
        const rect = vp.getBoundingClientRect();
        state.splitRatio = Math.max(0.05, Math.min(0.95, (e.clientX - rect.left) / Math.max(1, rect.width)));
        render();
        return;
      }
      if (state.isPanning) {
        state.panX = panOriginX + (e.clientX - panStartX);
        state.panY = panOriginY + (e.clientY - panStartY);
        render();
        return;
      }

      const cell = screenToCell(e.clientX, e.clientY);
      state.hoverCell = cell;

      const loupe = $("onepxLoupeCanvas");
      if (loupe && state.showLoupe && cell) {
        const rect = vp.getBoundingClientRect();
        const lx = Math.min(rect.width - 196, Math.max(8, e.clientX - rect.left + 18));
        const ly = Math.min(rect.height - 196, Math.max(8, e.clientY - rect.top + 18));
        loupe.style.left = `${lx}px`;
        loupe.style.top = `${ly}px`;
      }

      if (state.bezierCurve && state.bezierCurve.activeHandle && cell) {
        const b = state.bezierCurve;
        const h = b.activeHandle;
        if (h === "creating") {
          b.p3 = { x: cell.x, y: cell.y };
          const dx = b.p3.x - b.p0.x, dy = b.p3.y - b.p0.y;
          b.c1 = { x: Math.round(b.p0.x + dx / 3 - dy * 0.16), y: Math.round(b.p0.y + dy / 3 + dx * 0.16) };
          b.c2 = { x: Math.round(b.p0.x + (2 * dx) / 3 - dy * 0.16), y: Math.round(b.p0.y + (2 * dy) / 3 + dx * 0.16) };
        } else {
          b[h] = { x: cell.x, y: cell.y };
        }
      } else if (state.selectStart && cell) {
        state.selectionRect = { x0: state.selectStart.x, y0: state.selectStart.y, x1: cell.x, y1: cell.y };
        syncControlsFromState();
      } else if (state.drawing && cell) {
        const prev = state.lastCell || cell;
        const pts = bresenhamLine(prev.x, prev.y, cell.x, cell.y);
        const val = state.tool === "pencil" ? state.drawValue : 0;
        for (const [px, py] of pts) {
          state.strokePts.push([px, py]);
          if (state.tool !== "recover") {
            for (const [mx, my] of mirrorCoords(px, py)) {
              if (mx >= 0 && my >= 0 && mx < state.ends && my < state.picks) {
                state.grid[my * state.ends + mx] = val;
              }
            }
          }
        }
        state.lastCell = { x: cell.x, y: cell.y };
      }

      updateHoverStatus(cell);
      render();
    });

    const finishGesture = async () => {
      state.isPanning = false;
      state.splitDragging = false;
      state.miniMapDragging = false;
      if (state.bezierCurve && state.bezierCurve.activeHandle) {
        state.bezierCurve.activeHandle = null;
        render();
      }
      if (state.selectStart) {
        state.selectStart = null;
        syncControlsFromState();
      }
      if (state.lineStart && state.hoverCell) {
        const s = state.lineStart, eCell = state.hoverCell;
        state.lineStart = null;
        await commitAction({
          tool: "line", x0: s.x, y0: s.y, x1: eCell.x, y1: eCell.y,
          value: state.drawValue, mirror_mode: state.mirrorMode, snap_to_1px: state.snapTo1Px,
        });
      }
      if (state.drawing) {
        state.drawing = false;
        state.lastCell = null;
        const pts = state.strokePts;
        state.strokePts = [];
        if (state.strokeDirty && pts.length > 0) {
          state.strokeDirty = false;
          const xs = pts.map((p) => p[0]), ys = pts.map((p) => p[1]);
          const dirty = [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
          await commitAction({
            tool: state.tool, points: pts, value: state.tool === "pencil" ? state.drawValue : 0,
            mirror_mode: state.mirrorMode, snap_to_1px: state.snapTo1Px, dirty_bbox: dirty,
          });
        }
      }
    };
    vp.addEventListener("pointerup", finishGesture);
    vp.addEventListener("pointerleave", () => { state.hoverCell = null; updateHoverStatus(null); render(); });

    // Split bar drag (Item 3.Z7)
    $("onepxSplitDivider")?.addEventListener("pointerdown", (e) => {
      e.stopPropagation();
      state.splitDragging = true;
    });

    // Mini-map pan jump & drag (Item 3.Z4)
    const mm = $("onepxMiniMap");
    if (mm) {
      const panFromMiniMap = (e) => {
        const rect = mm.getBoundingClientRect();
        const scale = Math.min((mm.width - 8) / Math.max(1, state.ends), (mm.height - 8) / Math.max(1, state.picks));
        const ox = (mm.width - state.ends * scale) / 2, oy = (mm.height - state.picks * scale) / 2;
        const gx = (e.clientX - rect.left - ox) / scale;
        const gy = (e.clientY - rect.top - oy) / scale;
        const vw = vp.clientWidth || 600, vh = vp.clientHeight || 400;
        const tf = getTransform();
        state.panX = Math.round(vw / 2 - gx * tf.sx);
        state.panY = Math.round(vh / 2 - gy * tf.sy);
        render();
      };
      mm.addEventListener("pointerdown", (e) => { e.stopPropagation(); state.miniMapDragging = true; panFromMiniMap(e); });
      mm.addEventListener("pointermove", (e) => { if (state.miniMapDragging) panFromMiniMap(e); });
      mm.addEventListener("pointerup", () => { state.miniMapDragging = false; });
    }

    // Cursor-centered zoom wheel with discrete stops when passing boundaries (Item 3.Z1, T3)
    vp.addEventListener("wheel", (e) => {
      e.preventDefault();
      const rect = vp.getBoundingClientRect();
      const ax = e.clientX - rect.left, ay = e.clientY - rect.top;
      if (e.deltaY < 0) {
        const next = ZOOM_LEVELS.find((z) => z > state.zoom + 0.01) || 64;
        setZoom(next, ax, ay);
      } else {
        const next = [...ZOOM_LEVELS].reverse().find((z) => z < state.zoom - 0.01) || 0.25;
        setZoom(next, ax, ay);
      }
    }, { passive: false });

    vp.addEventListener("dragover", (e) => e.preventDefault());
    vp.addEventListener("drop", (e) => {
      e.preventDefault();
      const f = e.dataTransfer?.files?.[0];
      if (f) importFile(f);
    });
  }

  function bindUiControls() {
    if (!doc) return;

    // Tab switching
    $("onepxTabGroup")?.querySelectorAll("[data-otab]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.activeTab = btn.dataset.otab;
        setSegmentedActive("onepxTabGroup", "otab", state.activeTab);
        $("onepxTabConvert")?.classList.toggle("active", state.activeTab === "convert");
        $("onepxTabGrid")?.classList.toggle("active", state.activeTab === "grid");
        $("onepxTabHooks")?.classList.toggle("active", state.activeTab === "hooks");
        $("onepxTabErrors")?.classList.toggle("active", state.activeTab === "errors");
        if (state.activeTab === "hooks") refreshHooksOptimization();
      });
    });

    $("btnOnepxImport")?.addEventListener("click", () => $("onepxFileInput")?.click());
    $("onepxFileInput")?.addEventListener("change", (e) => {
      const f = e.target.files?.[0];
      if (f) importFile(f);
      e.target.value = "";
    });
    $("btnOnepxDot2LineTop")?.addEventListener("click", () => $("onepxDotFileInput")?.click());
    $("btnOnepxDot2LineImport")?.addEventListener("click", () => $("onepxDotFileInput")?.click());
    $("onepxDotFileInput")?.addEventListener("change", (e) => {
      const f = e.target.files?.[0];
      if (f) importDottedFile(f);
      e.target.value = "";
    });
    $("btnOnepxDot2LineReconvert")?.addEventListener("click", reconvertProjectAsDotted);
    $("onepxBoundaryModeGroup")?.querySelectorAll("[data-bmode]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.boundaryMode = btn.dataset.bmode === "preserve-8-connected" ? "preserve-8-connected" : "strict-4-connected";
        syncControlsFromState();
        render();
      });
    });
    $("onepxMaxCloseGap")?.addEventListener("change", (e) => {
      state.maxCloseGap = Math.max(0, Math.min(12, Number(e.target.value) || 0));
      syncControlsFromState();
    });
    $("btnOnepxEnforceStrictBoundary")?.addEventListener("click", enforceStrictBoundaryAction);
    $("btnOnepxAutoCloseFill")?.addEventListener("click", autoCloseAndFillTestAction);
    $("btnOnepxValidateWatertight")?.addEventListener("click", validateWatertightAction);
    $("btnOnepxClearWatertightOverlay")?.addEventListener("click", () => {
      state.showWatertightOverlay = false;
      syncControlsFromState();
      render();
    });
    $("onepxDesignName")?.addEventListener("input", (e) => {
      state.name = e.target.value.trim() || "Saree_1Px_Design";
      updateFilenamePreview();
    });

    $("btnOnepxSizeLock")?.addEventListener("click", async () => {
      state.sizeLocked = !state.sizeLocked;
      syncControlsFromState();
      if (state.sizeLocked && state.hasOriginal && state.projectId && (state.ends !== state.originalWidth || state.picks !== state.originalHeight)) {
        const data = await apiJson(`/api/onepx/project/${state.projectId}/apply`, "POST", {
          calibration: buildCalibrationPayload({ size_locked: true, target_ends: state.originalWidth, target_picks: state.originalHeight }),
          pipeline: buildPipelinePayload(),
        });
        applyProjectResponse(data, true);
      }
    });
    $("btnOnepxApplySize")?.addEventListener("click", applyUnlockedSize);

    // Tool dock & snap toggle
    $("onepxToolDock")?.querySelectorAll("[data-otool]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.tool = btn.dataset.otool;
        state.bridgeStart = null; state.lineStart = null;
        syncControlsFromState();
        render();
      });
    });
    $("chkOnepxSnap1px")?.addEventListener("change", (e) => { state.snapTo1Px = Boolean(e.target.checked); });
    $("btnOnepxUndo")?.addEventListener("click", undo);
    $("btnOnepxRedo")?.addEventListener("click", redo);

    const cycleOnepxMirror = () => {
      const order = ["none", "h", "v", "quad"];
      state.mirrorMode = order[(order.indexOf(state.mirrorMode) + 1) % order.length];
      syncControlsFromState();
      render();
    };
    $("btnOnepxMirrorMode")?.addEventListener("click", cycleOnepxMirror);
    $("btnOnepxDrawVal")?.addEventListener("click", () => {
      state.drawValue = state.drawValue === 0 ? 1 : 0;
      syncControlsFromState();
    });
    $("btnOnepxSilhouetteCuts")?.addEventListener("click", async () => {
      await ensureProject();
      await commitAction({ tool: "silhouette_cuts", cut_width: 1 });
    });
    $("btnOnepxBezierCommit")?.addEventListener("click", () => state._commitBezier && state._commitBezier());
    $("btnOnepxBezierCancel")?.addEventListener("click", () => state._cancelBezier && state._cancelBezier());

    // Top bar View / Loupe / Missed / Goto / Zoom
    $("onepxViewGroup")?.querySelectorAll("[data-oview]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.viewMode = btn.dataset.oview;
        syncControlsFromState();
        if (state.viewMode === "regions") loadRegionPreview();
        else render();
      });
    });
    $("onepxGhostOpacity")?.addEventListener("input", (e) => { state.ghostOpacity = Number(e.target.value); syncControlsFromState(); render(); });
    $("chkOnepxMissedLines")?.addEventListener("change", (e) => {
      state.showMissedLines = Boolean(e.target.checked);
      if (state.showMissedLines) refreshMissedLinesOverlay();
      else { setHidden($("onepxMissedSummary"), true); render(); }
    });
    $("chkOnepxLoupe")?.addEventListener("change", (e) => { state.showLoupe = Boolean(e.target.checked); syncControlsFromState(); render(); });
    $("btnOnepxGoto")?.addEventListener("click", () => {
      const ge = Number($("onepxGotoEnd")?.value || 1);
      const gp = Number($("onepxGotoPick")?.value || 1);
      zoomToCoord(fromEndNum(ge), fromPickNum(gp), "Jump", Math.max(8, state.zoom));
    });

    $("btnOnepxZoomIn")?.addEventListener("click", zoomIn);
    $("btnOnepxZoomOut")?.addEventListener("click", zoomOut);
    $("btnOnepxZoomFit")?.addEventListener("click", fit);
    $("btnOnepxZoom100")?.addEventListener("click", () => setZoom(1));
    $("btnOnepxZoomFitW")?.addEventListener("click", fitWidth);
    $("btnOnepxZoomSel")?.addEventListener("click", zoomToSelection);
    $("onepxZoomVal")?.addEventListener("click", () => setZoom(1));
    $("onepxZoomSelect")?.addEventListener("change", (e) => setZoom(Number(e.target.value)));
    $("chkOnepxGrid")?.addEventListener("change", (e) => { state.showGrid = Boolean(e.target.checked); render(); });
    $("onepxAlignBadge")?.addEventListener("click", () => verifyNumberingAlignment(1000));

    // Convert & Faint Line Controls (Item 2)
    $("onepxLineModeGroup")?.querySelectorAll("[data-mode]").forEach((btn) => {
      btn.addEventListener("click", () => { state.lineMode = btn.dataset.mode; syncControlsFromState(); runPipelinePreviewNow(); });
    });
    $("onepxConnGroup")?.querySelectorAll("[data-conn]").forEach((btn) => {
      btn.addEventListener("click", () => { state.connectivity = Number(btn.dataset.conn) === 4 ? 4 : 8; syncControlsFromState(); runPipelinePreviewNow(); });
    });
    $("onepxLineWidthGroup")?.querySelectorAll("[data-lw]").forEach((btn) => {
      btn.addEventListener("click", () => { state.lineWidth = Math.max(1, Math.min(3, Number(btn.dataset.lw) || 1)); syncControlsFromState(); runPipelinePreviewNow(); });
    });
    $("btnOnepxTrimDeadHooks")?.addEventListener("click", () => refreshHooksOptimization("trim_dead_margins"));
    $("btnOnepxMirrorHooks")?.addEventListener("click", () => refreshHooksOptimization("mirror_symmetry"));
    $("btnOnepxRefreshHooks")?.addEventListener("click", () => refreshHooksOptimization());
    $("btnOnepxImprovePunch")?.addEventListener("click", improveForGraphAndPunch);
    $("btnOnepxApplyWeave")?.addEventListener("click", applyGuideToPunchWeave);
    $("rngOnepxDetail")?.addEventListener("input", (e) => { state.detail = Number(e.target.value); syncControlsFromState(); schedulePipelinePreview(); });
    $("rngOnepxLightSens")?.addEventListener("input", (e) => { state.lightSensitivity = Number(e.target.value); syncControlsFromState(); schedulePipelinePreview(); });
    $("onepxMinFaintLen")?.addEventListener("change", (e) => { state.minFaintLen = Math.max(2, Number(e.target.value) || 6); runPipelinePreviewNow(); });
    $("onepxColorTol")?.addEventListener("change", (e) => { state.colorTolerance = Math.max(5, Number(e.target.value) || 38); if (state.colorExtractEnabled) runPipelinePreviewNow(); });
    $("chkOnepxFaintConnOnly")?.addEventListener("change", (e) => { state.keepFaintConnectedOnly = Boolean(e.target.checked); runPipelinePreviewNow(); });
    $("chkOnepxRidgeFilter")?.addEventListener("change", (e) => { state.enableRidgeFilter = Boolean(e.target.checked); runPipelinePreviewNow(); });
    $("chkOnepxColorExtract")?.addEventListener("change", (e) => { state.colorExtractEnabled = Boolean(e.target.checked); runPipelinePreviewNow(); });
    $("btnOnepxClearColors")?.addEventListener("click", () => { state.extractColors = []; state.colorExtractEnabled = false; syncControlsFromState(); runPipelinePreviewNow(); });

    // CAD Numbering & Bands (Item 4)
    $("onepxNumPreset")?.addEventListener("change", (e) => {
      const p = (state.numberingPresets || []).find((x) => x.id === e.target.value);
      if (!p) return;
      state.groupStepEnds = p.group_step_ends;
      state.groupStepPicks = p.group_step_picks;
      state.epi = p.epi;
      state.ppi = p.ppi;
      state.endOrigin = p.end_origin;
      state.pickOrigin = p.pick_origin;
      state.hookStart = p.hook_start || 1;
      state.selvedgeOffset = p.selvedge_offset || 0;
      pushCalibrationUpdate();
    });
    $("btnOnepxSavePreset")?.addEventListener("click", async () => {
      const name = typeof root.prompt === "function" ? root.prompt("Numbering preset name:", `${state.name} ${state.groupStepEnds}x${state.groupStepPicks}`) : "Custom Preset";
      if (!name) return;
      await apiJson("/api/onepx/numbering-presets", "POST", buildCalibrationPayload({ name }));
      await loadPresets();
    });
    $("onepxEndOrigin")?.addEventListener("change", (e) => { state.endOrigin = e.target.value; pushCalibrationUpdate(); });
    $("onepxPickOrigin")?.addEventListener("change", (e) => { state.pickOrigin = e.target.value; pushCalibrationUpdate(); });
    $("btnOnepxFlipLoom")?.addEventListener("click", async () => {
      if (!state.projectId) return;
      applyProjectResponse(await apiJson(`/api/onepx/project/${state.projectId}/flip-for-loom`, "POST", {}), false);
    });
    $("onepxStepEndsSel")?.addEventListener("change", (e) => {
      if (e.target.value !== "custom") { state.groupStepEnds = Number(e.target.value); pushCalibrationUpdate(); }
    });
    $("onepxStepPicksSel")?.addEventListener("change", (e) => {
      if (e.target.value !== "custom") { state.groupStepPicks = Number(e.target.value); pushCalibrationUpdate(); }
    });
    $("onepxStepEndsCustom")?.addEventListener("change", (e) => { state.groupStepEnds = Math.max(2, Number(e.target.value) || 8); pushCalibrationUpdate(); });
    $("onepxStepPicksCustom")?.addEventListener("change", (e) => { state.groupStepPicks = Math.max(2, Number(e.target.value) || 8); pushCalibrationUpdate(); });
    $("onepxCellRatioGroup")?.querySelectorAll("[data-ratio]").forEach((btn) => {
      btn.addEventListener("click", () => { state.cellRatioMode = btn.dataset.ratio; pushCalibrationUpdate(); });
    });
    $("onepxEpi")?.addEventListener("change", (e) => { state.epi = Math.max(1, Number(e.target.value) || 192); pushCalibrationUpdate(); });
    $("onepxPpi")?.addEventListener("change", (e) => { state.ppi = Math.max(1, Number(e.target.value) || 60); pushCalibrationUpdate(); });
    $("onepxHookStart")?.addEventListener("change", (e) => { state.hookStart = Number(e.target.value) || 1; pushCalibrationUpdate(); });
    $("onepxSelvedgeOffset")?.addEventListener("change", (e) => { state.selvedgeOffset = Number(e.target.value) || 0; pushCalibrationUpdate(); });
    $("chkOnepxShowHooks")?.addEventListener("change", (e) => { state.showHooksOnRuler = Boolean(e.target.checked); pushCalibrationUpdate(); });
    $("onepxRepeatEnds")?.addEventListener("change", (e) => { state.repeatEnds = e.target.value ? Math.max(1, Number(e.target.value)) : null; pushCalibrationUpdate(); });
    $("onepxRepeatPicks")?.addEventListener("change", (e) => { state.repeatPicks = e.target.value ? Math.max(1, Number(e.target.value)) : null; pushCalibrationUpdate(); });
    $("btnOnepxResetBands")?.addEventListener("click", () => {
      state.endBands = [{ axis: "end", name: "Body", start: 1, end: state.ends, color: "#dff3e7" }];
      pushCalibrationUpdate();
    });

    async function applyNumberSeriesPattern(modeOverride) {
      await ensureProject();
      const eng = root.JacquardPatternEngine || (await import("/static/onepx/jacquardPatternEngine.js"));
      const mode = modeOverride || $("onepxSeriesMode")?.value || "satin_fill";
      const satinEnd = Math.max(2, Number($("onepxSeriesSatinEnd")?.value || 5));
      const moveNumber = Math.max(1, Number($("onepxSeriesMoveNum")?.value || 2));
      const maxFloat = Math.max(2, Number($("onepxSeriesMaxFloat")?.value || 7));
      let workingGrid = state.grid;
      if (mode === "satin_fill") {
        const sbe = await getStrictBoundaryEngine();
        const sealed = sbe.analyzeAndSealMotif(state.grid, state.ends, state.picks, state.boundaryMode, state.maxCloseGap);
        workingGrid = sealed.outlineBinary;
      }
      const res = eng.applySeriesPatternToInput(workingGrid, state.ends, state.picks, mode, {
        satinEnd,
        moveNumber,
        maxFloat,
        pickOrigin: state.pickOrigin,
      });
      state.grid = res.flatBuffer;
      const rleBox = $("onepxSeriesRleBox");
      if (rleBox) {
        const firstLine = String(res.rleText || "").split("\n")[0] || "";
        rleBox.textContent = `${firstLine.slice(0, 72)} · MaxFloat ↑${res.stats.maxFloatUp}/↓${res.stats.maxFloatDown} (${res.stats.densityPct}%)`;
      }
      const data = await apiJson(`/api/onepx/project/${state.projectId}/edit`, "POST", {
        grid_b64: encodeBase64Bytes(state.grid),
        push_undo: true,
        validate: true,
      });
      applyProjectResponse(data, false);
    }
    $("btnOnepxApplySeries")?.addEventListener("click", () => applyNumberSeriesPattern(null));
    $("btnOnepxGenMedallion")?.addEventListener("click", () => applyNumberSeriesPattern("compose_medallion"));

    // Fix Errors tab (Item 5)
    $("btnOnepxPrevIssue")?.addEventListener("click", () => selectIssueByIndex(state.activeIssueIdx - 1));
    $("btnOnepxNextIssue")?.addEventListener("click", () => selectIssueByIndex(state.activeIssueIdx + 1));
    $("btnOnepxAcceptFix")?.addEventListener("click", acceptSuggestedFix);
    $("btnOnepxSkipFix")?.addEventListener("click", skipSuggestedFix);
    $("btnOnepxFixType")?.addEventListener("click", () => {
      const code = state.validation?.issues?.[state.activeIssueIdx]?.code;
      runAutoFix(code || null);
    });
    $("btnOnepxAutofixAll")?.addEventListener("click", () => runAutoFix(null));

    // Download Menu (Item 1)
    $("btnOnepxDownloadMenu")?.addEventListener("click", () => {
      updateFilenamePreview();
      setHidden($("modalOnepxDownload"), false);
    });
    $("btnCloseOnepxDownload")?.addEventListener("click", () => setHidden($("modalOnepxDownload"), true));
    if (doc.querySelectorAll) {
      doc.querySelectorAll("[data-onepx-fmt]").forEach((btn) => {
        btn.addEventListener("click", () => exportFormat(btn.dataset.onepxFmt));
      });
    }
    $("btnOnepxExportSelCrop")?.addEventListener("click", () => exportSectionCropBtn(false));
    $("btnOnepxExportAllSections")?.addEventListener("click", () => exportSectionCropBtn(true));

    // Keyboard shortcuts (Ctrl/Cmd+S, Z2 Arrows, N/P/Enter/S/B/E/L/J/R/C/X/M)
    if (root.addEventListener) {
      root.addEventListener("keydown", (e) => {
        const view = $("viewOnePx");
        if (!view || !view.classList?.contains("active")) return;
        const tag = doc.activeElement?.tagName;
        const editingInput = tag === "INPUT" || tag === "SELECT" || tag === "TEXTAREA";

        if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "s") {
          e.preventDefault();
          setHidden($("modalOnepxDownload"), false);
          return;
        }
        if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "z") {
          e.preventDefault();
          if (e.shiftKey) redo(); else undo();
          return;
        }
        if (editingInput) return;

        const tf = getTransform();
        const k = e.key.toLowerCase();
        if (e.code === "Space") { state.spaceDown = true; e.preventDefault(); }
        else if (e.key === "ArrowLeft") { state.panX += (e.shiftKey ? 10 : 1) * tf.sx; render(); e.preventDefault(); }
        else if (e.key === "ArrowRight") { state.panX -= (e.shiftKey ? 10 : 1) * tf.sx; render(); e.preventDefault(); }
        else if (e.key === "ArrowUp") { state.panY += (e.shiftKey ? 10 : 1) * tf.sy; render(); e.preventDefault(); }
        else if (e.key === "ArrowDown") { state.panY -= (e.shiftKey ? 10 : 1) * tf.sy; render(); e.preventDefault(); }
        else if (k === "m") { state.showLoupe = !state.showLoupe; syncControlsFromState(); render(); }
        else if (k === "n") { selectIssueByIndex(state.activeIssueIdx + 1); }
        else if (k === "p") { selectIssueByIndex(state.activeIssueIdx - 1); }
        else if (e.key === "Enter" && state.bezierCurve && state._commitBezier) { state._commitBezier(); }
        else if (e.key === "Escape" && state.bezierCurve && state._cancelBezier) { state._cancelBezier(); }
        else if (e.key === "Enter" && state.activeIssueIdx >= 0) { acceptSuggestedFix(); }
        else if (k === "s" && state.activeIssueIdx >= 0) { skipSuggestedFix(); }
        else if (k === "b") { state.tool = "pencil"; syncControlsFromState(); }
        else if (k === "e") { state.tool = "eraser"; syncControlsFromState(); }
        else if (k === "l") { state.tool = "line"; syncControlsFromState(); }
        else if (k === "u") { state.tool = "bezier"; syncControlsFromState(); }
        else if (k === "f") { state.tool = "fill"; syncControlsFromState(); }
        else if (k === "k") {
          const order = ["none", "h", "v", "quad"];
          state.mirrorMode = order[(order.indexOf(state.mirrorMode) + 1) % order.length];
          syncControlsFromState();
          render();
        }
        else if (k === "j") { state.tool = "bridge"; syncControlsFromState(); }
        else if (k === "r") { state.tool = "recover"; syncControlsFromState(); }
        else if (k === "c") { state.tool = "eyedropper"; syncControlsFromState(); }
        else if (k === "x") { state.tool = "select"; syncControlsFromState(); }
      });
      root.addEventListener("keyup", (e) => { if (e.code === "Space") state.spaceDown = false; });
      root.addEventListener("resize", () => { if ($("viewOnePx")?.classList?.contains("active")) render(); });
    }
  }

  function init() {
    if (state.initialized) return;
    state.initialized = true;
    bindCanvasEvents();
    bindUiControls();
    syncControlsFromState();
  }

  async function onActivate() {
    init();
    loadPresets();
    if (!state.projectId) {
      try { await ensureProject(); } catch (_) {}
    } else {
      render();
    }
  }

  if (doc && doc.addEventListener) {
    if (doc.readyState === "loading") doc.addEventListener("DOMContentLoaded", init);
    else init();
  }

  root.DotlineOnePx = {
    init,
    onActivate,
    zoomIn,
    zoomOut,
    fit,
    fitWidth,
    zoomToSelection,
    setZoom,
    zoomToCoord,
    zoomToIssue,
    selectIssueByIndex,
    importFile,
    importDottedFile,
    reconvertProjectAsDotted,
    enforceStrictBoundaryAction,
    autoCloseAndFillTestAction,
    validateWatertightAction,
    exportFormat,
    onNativeSaved,
    applyProjectResponse,
    getTransform,
    verifyNumberingAlignment,
    screenToCell,
    toEndNum,
    fromEndNum,
    toPickNum,
    fromPickNum,
    render,
    getState: () => state,
  };
})(typeof window !== "undefined" ? window : globalThis);
