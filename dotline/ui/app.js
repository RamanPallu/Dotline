/* Dotline — Jacquard Saree CAD Studio Frontend */

const state = {
  presets: [],
  palettes: [],
  formats: [],
  uploadId: null,
  uploadInfo: null,
  previewData: null,
  setupTab: "drawing",
  sourceKind: "saree_photo",
  style: "brocade_solid",
  numColors: 2,

  // Active Studio Project
  project: null,
  grid: null, // Uint8Array(width * height)
  preStrokeGrid: null,
  lastStrokeRaw: null,
  canUndo: false,
  canRedo: false,

  // Studio UI State
  tool: "pencil", // pencil | eraser | fill | replace | eyedropper | pan
  primaryIdx: 1,
  secondaryIdx: 0,
  brushSize: 1,
  brushShape: "square",
  snapToShape: true,
  replaceScope: "connected",
  symmetry: "off", // off | h | v | quad
  viewMode: "square", // square | woven | cloth
  repeat2x2: false,
  showGrid: true,

  // Viewport Pan & Zoom
  zoom: 4,
  panX: 30,
  panY: 30,

  // Interactive Drawing / Snap state
  isDrawing: false,
  isPanning: false,
  spaceDown: false,
  shiftDown: false,
  panStart: null,
  strokePoints: [],
  snapTimer: null,
  snappedSpec: null,
  cursorCell: null,
  floatOverlayMask: null, // Uint8Array

  // Jaal Modal state
  jaalMotifs: [],
  jaalSelectedIds: new Set(),
  jaalSeed: 42,
  jaalPreviewGrid: null,
  jaalNewMask: null,

  // Dedicated Single-Line CAD Punch Card state
  openPunchCardOnUpload: false,
  punchSourceMode: "upload", // "upload" | "project"
  punchViewTab: "single",    // "single" | "compare"
  punchZoom: "fit",          // "fit" | "1" | "2" | "4"
  punchInkColor: "#111315",
  punchGrid: null,
  punchWidth: 600,
  punchHeight: 300,
  punchDiag: null,
};

const $ = (id) => document.getElementById(id);

function showToast(msg, durationMs = 2400) {
  const el = $("canvasToast");
  el.textContent = msg;
  el.classList.remove("hidden");
  clearTimeout(el._timer);
  el._timer = setTimeout(() => el.classList.add("hidden"), durationMs);
}

function b64ToUint8(b64) {
  const bin = atob(b64);
  const arr = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) arr[i] = bin.charCodeAt(i);
  return arr;
}

function uint8ToB64(arr) {
  let bin = "";
  const chunk = 0x8000;
  for (let i = 0; i < arr.length; i += chunk) {
    bin += String.fromCharCode.apply(null, arr.subarray(i, i + chunk));
  }
  return btoa(bin);
}

async function apiJson(url, opts = {}) {
  const res = await fetch(url, opts);
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || "Request failed");
  return data;
}

/* ==================== NAVIGATION ==================== */
function setStep(step) {
  const stepMap = {
    upload: ["viewUpload", "stepBtnUpload"],
    setup: ["viewSetup", "stepBtnSetup"],
    punchcard: ["viewPunchCard", "stepBtnPunchCard"],
    studio: ["viewStudio", "stepBtnStudio"],
  };
  Object.entries(stepMap).forEach(([key, [viewId, btnId]]) => {
    $(viewId).classList.toggle("active", key === step);
    $(btnId).classList.toggle("active", key === step);
  });
  $("studioTopActions").classList.toggle("visible", step === "studio");
  if (step === "studio") {
    requestAnimationFrame(() => {
      resizeCanvasViewport();
      renderStudio();
    });
  } else if (step === "punchcard") {
    requestAnimationFrame(() => renderPunchCardCanvas());
  }
}

/* ==================== INITIALIZATION ==================== */
async function init() {
  const health = await apiJson("/api/health");
  state.presets = health.presets;
  state.palettes = health.palettes;
  state.formats = health.formats;

  // Populate Loom Presets
  const selPreset = $("setupPresetSelect");
  selPreset.innerHTML =
    state.presets.map((p) => `<option value="${p.id}">${p.name}</option>`).join("") +
    `<option value="custom">Custom EPI / PPI</option>`;

  // Populate Palette Presets
  $("selPalettePreset").innerHTML =
    `<option value="">Load Palette Preset…</option>` +
    state.palettes.map((p) => `<option value="${p.id}">${p.name}</option>`).join("");

  // Load Samples
  const { samples } = await apiJson("/api/samples");
  $("samplesGrid").innerHTML = samples
    .map(
      (s) => `
      <button class="sample-card" data-sample="${s.id}">
        <img class="sample-thumb" src="${s.thumb_b64}" alt="${s.name}" />
        <div class="sample-meta">
          <strong>${s.name}</strong>
          <span>${s.subtitle}</span>
        </div>
      </button>
    `
    )
    .join("");

  $("samplesGrid").querySelectorAll(".sample-card").forEach((btn) => {
    btn.addEventListener("click", () => loadSample(btn.dataset.sample));
  });

  bindEvents();
}

/* ==================== UPLOAD & STEP 2 SETUP ==================== */
async function handleFileUpload(file) {
  const fd = new FormData();
  fd.append("file", file);
  const res = await apiJson("/api/upload", { method: "POST", body: fd });
  handleUploadResponse(res);
}

async function loadSample(sampleId) {
  const res = await apiJson("/api/upload", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ sample_id: sampleId }),
  });
  handleUploadResponse(res);
}

function handleUploadResponse(res) {
  if (res.mode === "studio") {
    loadProject(res.project);
    setStep("studio");
    return;
  }
  state.uploadId = res.upload_id;
  state.uploadInfo = res;
  state.sourceKind = res.detected_source_kind || "saree_photo";
  state.previewData = {
    original_b64: res.original_b64,
    drawing_b64: res.drawing_b64,
    brocade_b64: res.brocade_b64,
  };

  $("stepBtnSetup").disabled = false;
  $("stepBtnPunchCard").disabled = false;
  setActiveSegmented($("setupSourceKind"), "kind", state.sourceKind);
  if (res.suggested_preset_id) {
    $("setupPresetSelect").value = res.suggested_preset_id;
    applyPresetToSetup(res.suggested_preset_id);
  }
  updateSetupVisibility();

  if (state.openPunchCardOnUpload) {
    state.openPunchCardOnUpload = false;
    enterPunchCardMode("upload");
    return;
  }

  setStep("setup");
  refreshExtractPreview();
}

function applyPresetToSetup(presetId) {
  const p = state.presets.find((x) => x.id === presetId);
  if (!p) return;
  $("inpEpi").value = p.epi;
  $("inpPpi").value = p.ppi;
  $("inpWidthIn").value = p.cloth_width_in;
}

function updateSetupVisibility() {
  const isCad = state.sourceKind === "cad_grid";
  $("setupExtractionGroup").classList.toggle("hidden", isCad);
  $("rowKeepExactCad").classList.toggle("hidden", !isCad);
  $("setupColorCountRow").classList.toggle("hidden", state.style !== "multi_color");
}

function getSetupLoom() {
  return {
    epi: parseFloat($("inpEpi").value) || 192,
    ppi: parseFloat($("inpPpi").value) || 60,
    cloth_width_in: parseFloat($("inpWidthIn").value) || 7,
    preset_id: $("setupPresetSelect").value || "custom",
  };
}

let previewDebounce = null;
function scheduleExtractPreview() {
  clearTimeout(previewDebounce);
  previewDebounce = setTimeout(refreshExtractPreview, 180);
}

async function refreshExtractPreview() {
  if (!state.uploadId) return;
  const loom = getSetupLoom();
  const res = await apiJson("/api/extract-preview", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      upload_id: state.uploadId,
      source_kind: state.sourceKind,
      detail: parseInt($("rngDetail").value, 10) / 100,
      cleanliness: parseInt($("rngClean").value, 10) / 100,
      invert: $("chkInvert").checked,
      auto_polish: $("chkAutoPolish").checked,
      proportion_mode: $("chkMatchClothShape").checked ? "weave_as_seen" : "keep_px_ratio",
      keep_exact_cad_dims: $("chkKeepExactCad").checked,
      loom,
    }),
  });
  state.previewData.drawing_b64 = res.drawing_b64;
  state.previewData.brocade_b64 = res.brocade_b64;
  renderSetupPreviewImg();
  const c = res.cloth;
  $("setupDimBadge").textContent = `${c.ends} × ${c.picks} cells · ${c.cloth_width_in}" × ${c.cloth_height_in}" · ${c.recommended_hooks} Hooks`;
  $("setupWeaveTip").textContent =
    c.aspect_stretch_pct > 1
      ? `At ${c.epi} EPI × ${c.ppi} PPI, cloth weaves ${c.aspect_stretch_pct}% taller per cell. "Match Cloth Shape" adjusts rows so your motif weaves with true proportions.`
      : `Balanced ${c.epi} EPI × ${c.ppi} PPI square grid ready for crisp Jacquard weaving.`;
}

function renderSetupPreviewImg() {
  if (!state.previewData) return;
  const key = state.setupTab + "_b64";
  $("setupPreviewImg").src = state.previewData[key] || state.previewData.drawing_b64;
}

async function convertToLoom() {
  if (!state.uploadId) return;
  const btn = $("btnConvertToLoom");
  btn.disabled = true;
  btn.textContent = "Converting to Loom Cells…";
  try {
    const res = await apiJson("/api/convert", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        upload_id: state.uploadId,
        name: state.uploadInfo.name,
        source_kind: state.sourceKind,
        style: state.style,
        num_colors: state.numColors,
        detail: parseInt($("rngDetail").value, 10) / 100,
        cleanliness: parseInt($("rngClean").value, 10) / 100,
        invert: $("chkInvert").checked,
        auto_polish: $("chkAutoPolish").checked,
        proportion_mode: $("chkMatchClothShape").checked ? "weave_as_seen" : "keep_px_ratio",
        resize_method: state.style === "line_sketch" ? "miniature" : "weave_ready",
        keep_exact_cad_dims: $("chkKeepExactCad").checked,
        loom: getSetupLoom(),
      }),
    });
    loadProject(res.project);
    setStep("studio");
    fitCanvasToViewport();
    showToast("Loom CAD grid ready! Draw, optimize, or export.");
  } finally {
    btn.disabled = false;
    btn.textContent = "Convert to Loom Grid →";
  }
}

/* ==================== PROJECT LOADING & RENDERING ==================== */
function loadProject(proj, preserveView = false) {
  state.project = proj;
  if (proj.grid_b64) {
    state.grid = b64ToUint8(proj.grid_b64);
  }
  state.floatOverlayMask = null;
  $("stepBtnStudio").disabled = false;
  $("stepBtnPunchCard").disabled = false;
  $("projectNameInput").value = proj.name;
  $("btnUndo").disabled = false;
  $("btnRedo").disabled = false;

  renderPaletteInspector();
  renderInfoInspector();
  updateStatusBar();
  if (!preserveView) fitCanvasToViewport();
  renderStudio();
}

function getAspectFactor() {
  if (!state.project || state.viewMode === "square") return 1.0;
  return state.project.loom.epi / Math.max(1, state.project.loom.ppi);
}

function resizeCanvasViewport() {
  const vp = $("canvasViewport");
  const canvas = $("loomCanvas");
  const rTop = $("rulerTop");
  const rLeft = $("rulerLeft");
  const rect = vp.getBoundingClientRect();
  if (rect.width <= 0 || rect.height <= 0) return;

  const dpr = window.devicePixelRatio || 1;
  canvas.width = Math.floor(rect.width * dpr);
  canvas.height = Math.floor(rect.height * dpr);
  rTop.width = Math.floor(rect.width * dpr);
  rTop.height = Math.floor(22 * dpr);
  rLeft.width = Math.floor(24 * dpr);
  rLeft.height = Math.floor(rect.height * dpr);
}

function fitCanvasToViewport() {
  if (!state.project) return;
  const vp = $("canvasViewport");
  const rect = vp.getBoundingClientRect();
  if (rect.width <= 20 || rect.height <= 20) return;
  const aspect = getAspectFactor();
  const pad = 44;
  const scaleX = (rect.width - pad) / state.project.width;
  const scaleY = (rect.height - pad) / (state.project.height * aspect);
  state.zoom = Math.max(0.2, Math.min(36, Math.min(scaleX, scaleY)));
  state.panX = (rect.width - state.project.width * state.zoom) / 2;
  state.panY = (rect.height - state.project.height * state.zoom * aspect) / 2;
  updateStatusBar();
}

function hexToRgbTuple(hex) {
  const h = hex.replace("#", "");
  return [
    parseInt(h.slice(0, 2), 16) || 0,
    parseInt(h.slice(2, 4), 16) || 0,
    parseInt(h.slice(4, 6), 16) || 0,
  ];
}

// Offscreen image cache for 60fps canvas blitting
const offCanvas = document.createElement("canvas");
const offCtx = offCanvas.getContext("2d");

function rebuildOffscreenBuffer() {
  if (!state.project || !state.grid) return;
  const w = state.project.width;
  const h = state.project.height;
  if (offCanvas.width !== w || offCanvas.height !== h) {
    offCanvas.width = w;
    offCanvas.height = h;
  }
  const imgData = offCtx.createImageData(w, h);
  const data = imgData.data;
  const palRgb = state.project.palette.map(hexToRgbTuple);

  for (let i = 0; i < state.grid.length; i++) {
    const idx = state.grid[i];
    const c = palRgb[idx] || [220, 30, 30];
    const p = i * 4;
    if (state.floatOverlayMask && state.floatOverlayMask[i]) {
      data[p] = 236;
      data[p + 1] = 72;
      data[p + 2] = 153;
      data[p + 3] = 255;
    } else {
      data[p] = c[0];
      data[p + 1] = c[1];
      data[p + 2] = c[2];
      data[p + 3] = 255;
    }
  }
  offCtx.putImageData(imgData, 0, 0);
}

function renderStudio() {
  if (!state.project || !state.grid) return;
  if (state.viewMode === "cloth") {
    $("clothOverlayImg").classList.remove("hidden");
  } else {
    $("clothOverlayImg").classList.add("hidden");
  }

  rebuildOffscreenBuffer();

  const canvas = $("loomCanvas");
  const ctx = canvas.getContext("2d");
  const dpr = window.devicePixelRatio || 1;
  const viewW = canvas.width / dpr;
  const viewH = canvas.height / dpr;

  ctx.save();
  ctx.scale(dpr, dpr);
  ctx.fillStyle = "#e6e1d7";
  ctx.fillRect(0, 0, viewW, viewH);

  const w = state.project.width;
  const h = state.project.height;
  const cellW = state.zoom;
  const cellH = state.zoom * getAspectFactor();
  const drawW = w * cellW;
  const drawH = h * cellH;

  ctx.imageSmoothingEnabled = false;

  // Draw 2x2 ghost repeat tiles if enabled
  if (state.repeat2x2) {
    ctx.globalAlpha = 0.52;
    const offsets = [
      [-drawW, 0], [drawW, 0], [0, -drawH], [0, drawH],
      [-drawW, -drawH], [drawW, -drawH], [-drawW, drawH], [drawW, drawH],
    ];
    for (const [ox, oy] of offsets) {
      ctx.drawImage(offCanvas, state.panX + ox, state.panY + oy, drawW, drawH);
    }
    ctx.globalAlpha = 1.0;
  }

  // Main Loom Grid
  ctx.shadowColor = "rgba(0,0,0,0.12)";
  ctx.shadowBlur = 14;
  ctx.drawImage(offCanvas, state.panX, state.panY, drawW, drawH);
  ctx.shadowBlur = 0;

  // Draw subtle pixel grid when zoomed in >= 5px
  if (state.showGrid && cellW >= 5 && cellH >= 5) {
    const startX = Math.max(0, Math.floor(-state.panX / cellW));
    const endX = Math.min(w, Math.ceil((viewW - state.panX) / cellW));
    const startY = Math.max(0, Math.floor(-state.panY / cellH));
    const endY = Math.min(h, Math.ceil((viewH - state.panY) / cellH));

    ctx.beginPath();
    ctx.strokeStyle = "rgba(23, 32, 27, 0.14)";
    ctx.lineWidth = 0.7;
    for (let x = startX; x <= endX; x++) {
      const sx = state.panX + x * cellW;
      ctx.moveTo(sx, state.panY + startY * cellH);
      ctx.lineTo(sx, state.panY + endY * cellH);
    }
    for (let y = startY; y <= endY; y++) {
      const sy = state.panY + y * cellH;
      ctx.moveTo(state.panX + startX * cellW, sy);
      ctx.lineTo(state.panX + endX * cellW, sy);
    }
    ctx.stroke();

    // Bold 10-thread graph lines (classic textile graph paper!)
    if (cellW >= 6) {
      ctx.beginPath();
      ctx.strokeStyle = "rgba(15, 81, 50, 0.28)";
      ctx.lineWidth = 1.0;
      for (let x = Math.ceil(startX / 10) * 10; x <= endX; x += 10) {
        const sx = state.panX + x * cellW;
        ctx.moveTo(sx, state.panY + startY * cellH);
        ctx.lineTo(sx, state.panY + endY * cellH);
      }
      for (let y = Math.ceil(startY / 10) * 10; y <= endY; y += 10) {
        const sy = state.panY + y * cellH;
        ctx.moveTo(state.panX + startX * cellW, sy);
        ctx.lineTo(state.panX + endX * cellW, sy);
      }
      ctx.stroke();
    }
  }

  // Border frame around loom sheet
  ctx.strokeStyle = "rgba(15, 81, 50, 0.55)";
  ctx.lineWidth = 1.2;
  ctx.strokeRect(state.panX, state.panY, drawW, drawH);

  // Symmetry guide lines
  if (state.symmetry === "h" || state.symmetry === "quad") {
    ctx.strokeStyle = "rgba(197, 155, 39, 0.85)";
    ctx.setLineDash([5, 4]);
    ctx.beginPath();
    ctx.moveTo(state.panX + drawW / 2, state.panY);
    ctx.lineTo(state.panX + drawW / 2, state.panY + drawH);
    ctx.stroke();
    ctx.setLineDash([]);
  }
  if (state.symmetry === "v" || state.symmetry === "quad") {
    ctx.strokeStyle = "rgba(197, 155, 39, 0.85)";
    ctx.setLineDash([5, 4]);
    ctx.beginPath();
    ctx.moveTo(state.panX, state.panY + drawH / 2);
    ctx.lineTo(state.panX + drawW, state.panY + drawH / 2);
    ctx.stroke();
    ctx.setLineDash([]);
  }

  // Hover cell cursor highlight
  if (state.cursorCell && cellW >= 3) {
    const { x, y } = state.cursorCell;
    if (x >= 0 && y >= 0 && x < w && y < h) {
      ctx.strokeStyle = "#0F5132";
      ctx.lineWidth = 1.5;
      ctx.strokeRect(state.panX + x * cellW, state.panY + y * cellH, cellW, cellH);
    }
  }

  ctx.restore();
  renderRulers(viewW, viewH, cellW, cellH);
}

function renderRulers(viewW, viewH, cellW, cellH) {
  const dpr = window.devicePixelRatio || 1;
  const rTop = $("rulerTop");
  const tCtx = rTop.getContext("2d");
  tCtx.save();
  tCtx.scale(dpr, dpr);
  tCtx.clearRect(0, 0, viewW, 22);
  tCtx.fillStyle = "#5c6660";
  tCtx.font = "10px ui-monospace, Menlo, monospace";

  const step = cellW < 1.2 ? 100 : cellW < 3 ? 50 : cellW < 8 ? 20 : 10;
  const startX = Math.max(0, Math.floor(-state.panX / cellW / step) * step);
  const endX = Math.min(state.project.width, Math.ceil((viewW - state.panX) / cellW));
  for (let x = startX; x <= endX; x += step) {
    const sx = state.panX + x * cellW;
    tCtx.fillRect(sx, 14, 1, 8);
    tCtx.fillText(String(x), sx + 3, 12);
  }
  tCtx.restore();

  const rLeft = $("rulerLeft");
  const lCtx = rLeft.getContext("2d");
  lCtx.save();
  lCtx.scale(dpr, dpr);
  lCtx.clearRect(0, 0, 24, viewH);
  lCtx.fillStyle = "#5c6660";
  lCtx.font = "9px ui-monospace, Menlo, monospace";
  const startY = Math.max(0, Math.floor(-state.panY / cellH / step) * step);
  const endY = Math.min(state.project.height, Math.ceil((viewH - state.panY) / cellH));
  for (let y = startY; y <= endY; y += step) {
    const sy = state.panY + y * cellH;
    lCtx.fillRect(16, sy, 8, 1);
    lCtx.fillText(String(y), 2, sy + 9);
  }
  lCtx.restore();
}

function updateStatusBar() {
  if (!state.project) return;
  $("statusGridSize").textContent = `${state.project.width} × ${state.project.height} cells`;
  $("statusZoom").textContent = `${Math.round(state.zoom * 100)}%`;
  const hints = {
    pencil: state.snapToShape ? "Pencil · Draw & pause to Snap to Shape" : "Pencil · Freehand pixel draw",
    eraser: "Eraser · Click or drag to clear to ground",
    fill: "Bucket Fill · Flood fill connected region",
    replace: `Replace Color · ${state.replaceScope === "connected" ? "Connected region" : "Entire canvas"}`,
    eyedropper: "Eyedropper · Click cell to pick color",
    pan: "Pan · Drag canvas to move",
  };
  $("statusToolHint").textContent = hints[state.tool] || "";
}

/* ==================== PALETTE & INFO INSPECTORS ==================== */
function renderPaletteInspector() {
  if (!state.project) return;
  $("wellPrimary").style.background = state.project.palette[state.primaryIdx] || "#DF2424";
  $("wellSecondary").style.background = state.project.palette[state.secondaryIdx] || "#FAF9F5";

  const statsMap = {};
  (state.project.color_stats || []).forEach((s) => {
    statsMap[s.index] = s;
  });

  // Compute live counts directly from state.grid for instant accuracy
  const counts = new Uint32Array(state.project.palette.length);
  for (let i = 0; i < state.grid.length; i++) {
    if (state.grid[i] < counts.length) counts[state.grid[i]]++;
  }
  const total = Math.max(1, state.grid.length);
  const locked = new Set(state.project.locked_indices || []);

  $("paletteList").innerHTML = state.project.palette
    .slice(0, 16)
    .map((hex, idx) => {
      const cnt = counts[idx] || 0;
      const pct = ((cnt / total) * 100).toFixed(1);
      const isActive = idx === state.primaryIdx;
      const isLocked = locked.has(idx);
      const label = idx === 0 ? "Ground" : idx === 1 ? "Motif" : `Weft ${idx}`;
      return `
        <div class="pal-item ${isActive ? "active" : ""}" data-idx="${idx}">
          <span class="pal-idx">${idx}</span>
          <input type="color" class="pal-swatch" value="${hex}" data-color-idx="${idx}" title="Change color ${idx}" />
          <div class="pal-meta">
            <span>${label}</span>
            <strong>${cnt} px (${pct}%)</strong>
          </div>
          <button class="pal-lock ${isLocked ? "locked" : ""}" data-lock-idx="${idx}" title="Lock color against edits">
            ${isLocked ? "🔒" : "🔓"}
          </button>
        </div>
      `;
    })
    .join("");

  $("paletteList").querySelectorAll(".pal-item").forEach((el) => {
    el.addEventListener("click", (e) => {
      if (e.target.matches("input, button")) return;
      state.primaryIdx = parseInt(el.dataset.idx, 10);
      renderPaletteInspector();
    });
    el.addEventListener("contextmenu", (e) => {
      e.preventDefault();
      state.secondaryIdx = parseInt(el.dataset.idx, 10);
      renderPaletteInspector();
    });
  });

  $("paletteList").querySelectorAll(".pal-swatch").forEach((inp) => {
    inp.addEventListener("input", (e) => {
      const idx = parseInt(e.target.dataset.colorIdx, 10);
      state.project.palette[idx] = e.target.value.toUpperCase();
      $("wellPrimary").style.background = state.project.palette[state.primaryIdx];
      $("wellSecondary").style.background = state.project.palette[state.secondaryIdx];
      renderStudio();
    });
    inp.addEventListener("change", () => syncProjectToBackend(false));
  });

  $("paletteList").querySelectorAll(".pal-lock").forEach((btn) => {
    btn.addEventListener("click", () => {
      const idx = parseInt(btn.dataset.lockIdx, 10);
      const set = new Set(state.project.locked_indices || []);
      if (set.has(idx)) set.delete(idx);
      else set.add(idx);
      state.project.locked_indices = Array.from(set);
      renderPaletteInspector();
      syncProjectToBackend(false);
    });
  });
}

function renderInfoInspector() {
  if (!state.project) return;
  const c = state.project.cloth;
  $("loomInfoGrid").innerHTML = `
    <div class="info-tile"><span>Warp × Weft</span><strong>${c.ends} × ${c.picks}</strong></div>
    <div class="info-tile"><span>Jacquard Hooks</span><strong>${c.recommended_hooks}</strong></div>
    <div class="info-tile"><span>Cloth (Inches)</span><strong>${c.cloth_width_in}" × ${c.cloth_height_in}"</strong></div>
    <div class="info-tile"><span>Cloth (cm)</span><strong>${c.cloth_width_cm} × ${c.cloth_height_cm}</strong></div>
    <div class="info-tile"><span>Loom Density</span><strong>${c.epi} × ${c.ppi}</strong></div>
    <div class="info-tile"><span>Cell Aspect</span><strong>${(c.epi / c.ppi).toFixed(2)}×</strong></div>
  `;
  $("infoEpi").value = c.epi;
  $("infoPpi").value = c.ppi;
  $("infoHooks").value = c.recommended_hooks;
}

/* ==================== PIXEL EDITING & SNAP-TO-SHAPE ==================== */
function screenToCell(clientX, clientY) {
  if (!state.project) return null;
  const rect = $("canvasViewport").getBoundingClientRect();
  const lx = clientX - rect.left;
  const ly = clientY - rect.top;
  const cellW = state.zoom;
  const cellH = state.zoom * getAspectFactor();
  const x = Math.floor((lx - state.panX) / cellW);
  const y = Math.floor((ly - state.panY) / cellH);
  return { x, y };
}

function stampBrushAt(cx, cy, colorIdx, targetGrid = state.grid) {
  const w = state.project.width;
  const h = state.project.height;
  const locked = new Set(state.project.locked_indices || []);
  const size = state.brushSize;
  const r0 = -Math.floor((size - 1) / 2);
  const r1 = Math.ceil((size - 1) / 2);
  const radius = size / 2;

  const paintPoint = (px, py) => {
    for (let dy = r0; dy <= r1; dy++) {
      for (let dx = r0; dx <= r1; dx++) {
        if (state.brushShape === "round" && size > 2 && Math.hypot(dx, dy) > radius) continue;
        const nx = px + dx;
        const ny = py + dy;
        if (nx >= 0 && ny >= 0 && nx < w && ny < h) {
          const cur = targetGrid[ny * w + nx];
          if (!locked.has(cur) || cur === colorIdx) {
            targetGrid[ny * w + nx] = colorIdx;
          }
        }
      }
    }
  };

  paintPoint(cx, cy);
  if (state.symmetry === "h" || state.symmetry === "quad") paintPoint(w - 1 - cx, cy);
  if (state.symmetry === "v" || state.symmetry === "quad") paintPoint(cx, h - 1 - cy);
  if (state.symmetry === "quad") paintPoint(w - 1 - cx, h - 1 - cy);
}

function drawBresenham(x0, y0, x1, y1, colorIdx) {
  let dx = Math.abs(x1 - x0);
  let dy = -Math.abs(y1 - y0);
  let sx = x0 < x1 ? 1 : -1;
  let sy = y0 < y1 ? 1 : -1;
  let err = dx + dy;
  while (true) {
    stampBrushAt(x0, y0, colorIdx);
    if (x0 === x1 && y0 === y1) break;
    const e2 = 2 * err;
    if (e2 >= dy) { err += dy; x0 += sx; }
    if (e2 <= dx) { err += dx; y0 += sy; }
  }
}

function floodFillAt(sx, sy, targetColor, replaceEntireCanvas = false) {
  const w = state.project.width;
  const h = state.project.height;
  if (sx < 0 || sy < 0 || sx >= w || sy >= h) return;
  const oldColor = state.grid[sy * w + sx];
  if (oldColor === targetColor) return;
  const locked = new Set(state.project.locked_indices || []);
  if (locked.has(oldColor)) {
    showToast(`Color ${oldColor} is locked`);
    return;
  }

  if (replaceEntireCanvas) {
    for (let i = 0; i < state.grid.length; i++) {
      if (state.grid[i] === oldColor) state.grid[i] = targetColor;
    }
    return;
  }

  const queue = [sy * w + sx];
  const seen = new Uint8Array(w * h);
  seen[sy * w + sx] = 1;
  while (queue.length > 0) {
    const pos = queue.pop();
    state.grid[pos] = targetColor;
    const x = pos % w;
    const y = (pos - x) / w;
    const neighbors = [
      x > 0 ? pos - 1 : -1,
      x + 1 < w ? pos + 1 : -1,
      y > 0 ? pos - w : -1,
      y + 1 < h ? pos + w : -1,
    ];
    for (const np of neighbors) {
      if (np >= 0 && !seen[np] && state.grid[np] === oldColor) {
        seen[np] = 1;
        queue.push(np);
      }
    }
  }
}

function rasterizeSnappedSpec(spec, colorIdx) {
  if (!state.preStrokeGrid || !spec) return;
  state.grid = state.preStrokeGrid.slice();
  const plotLine = (x0, y0, x1, y1) => drawBresenham(Math.round(x0), Math.round(y0), Math.round(x1), Math.round(y1), colorIdx);

  if (spec.shape === "line") {
    let [x1, y1] = spec.p1;
    if (state.shiftDown) {
      const dx = x1 - spec.p0[0];
      const dy = y1 - spec.p0[1];
      const ang = Math.round(Math.atan2(dy, dx) / (Math.PI / 4)) * (Math.PI / 4);
      const len = Math.hypot(dx, dy);
      x1 = spec.p0[0] + Math.cos(ang) * len;
      y1 = spec.p0[1] + Math.sin(ang) * len;
    }
    plotLine(spec.p0[0], spec.p0[1], x1, y1);
    return;
  }

  let rx = Math.max(1, spec.rx);
  let ry = Math.max(1, spec.ry);
  if (state.shiftDown) {
    const s = Math.max(rx, ry);
    rx = s;
    ry = s;
  }
  const x0 = Math.round(spec.cx - rx);
  const y0 = Math.round(spec.cy - ry);
  const x1 = Math.round(spec.cx + rx);
  const y1 = Math.round(spec.cy + ry);

  if (spec.shape === "box") {
    plotLine(x0, y0, x1, y0);
    plotLine(x1, y0, x1, y1);
    plotLine(x1, y1, x0, y1);
    plotLine(x0, y1, x0, y0);
  } else if (spec.shape === "diamond") {
    const cx = Math.round(spec.cx);
    const cy = Math.round(spec.cy);
    plotLine(cx, y0, x1, cy);
    plotLine(x1, cy, cx, y1);
    plotLine(cx, y1, x0, cy);
    plotLine(x0, cy, cx, y0);
  } else {
    const steps = Math.max(40, Math.round(2 * Math.PI * Math.max(rx, ry) * 2.5));
    let prev = null;
    for (let i = 0; i <= steps; i++) {
      const th = (2 * Math.PI * i) / steps;
      const px = Math.round(spec.cx + rx * Math.cos(th));
      const py = Math.round(spec.cy + ry * Math.sin(th));
      if (prev) plotLine(prev[0], prev[1], px, py);
      prev = [px, py];
    }
  }
}

async function triggerSnapToShape(colorIdx) {
  if (!state.snapToShape || state.tool !== "pencil" || state.strokePoints.length < 5) return;
  try {
    const res = await apiJson(`/api/project/${state.project.project_id}/snap-shape`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        points: state.strokePoints,
        shift_lock: state.shiftDown,
      }),
    });
    if (!state.preStrokeGrid) return;
    state.lastStrokeRaw = state.grid.slice();
    state.snappedSpec = res.spec;
    rasterizeSnappedSpec(state.snappedSpec, colorIdx);
    renderStudio();
    const labelMap = { line: "Line", box: "Box", diamond: "Diamond", circle: "Circle" };
    showToast(`Snapped to ${labelMap[res.spec.shape] || res.spec.shape} — drag to size, Shift = round, Cmd+Z = hand stroke`);
  } catch (err) {
    console.warn("Snap error", err);
  }
}

async function syncProjectToBackend(pushUndo = true) {
  if (!state.project) return;
  const res = await apiJson(`/api/project/${state.project.project_id}/sync`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      push_undo: pushUndo,
      width: state.project.width,
      height: state.project.height,
      grid_b64: uint8ToB64(state.grid),
      palette: state.project.palette,
      locked_indices: state.project.locked_indices,
      name: state.project.name,
      loom: state.project.loom,
    }),
  });
  state.project.cloth = res.project.cloth;
  state.project.color_stats = res.project.color_stats;
  renderPaletteInspector();
  renderInfoInspector();
}

/* ==================== OPTIMIZERS & MODALS ==================== */
async function runOptimizer(endpoint, payload = {}, toastMsg = "Applied!") {
  if (!state.project) return;
  await syncProjectToBackend(false);
  const res = await apiJson(`/api/project/${state.project.project_id}/optimize/${endpoint}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  loadProject(res.project, true);
  showToast(toastMsg);
  return res;
}

async function openJaalModal() {
  if (!state.project) return;
  await syncProjectToBackend(false);
  const res = await apiJson(`/api/project/${state.project.project_id}/jaal/motifs`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({}),
  });
  state.jaalMotifs = res.motifs;
  state.jaalSelectedIds = new Set(res.motifs.map((m) => m.motif_id));
  $("jaalMotifCount").textContent = res.motifs.length;
  renderJaalMotifTray();
  $("modalJaal").classList.remove("hidden");
  await generateJaalPreview();
}

function renderJaalMotifTray() {
  $("jaalMotifTray").innerHTML = state.jaalMotifs
    .map(
      (m) => `
      <button class="motif-chip ${state.jaalSelectedIds.has(m.motif_id) ? "selected" : ""}" data-mid="${m.motif_id}" title="${m.width}×${m.height} px">
        <img src="${m.preview_b64}" alt="Motif ${m.motif_id}" />
      </button>
    `
    )
    .join("");
  $("jaalMotifTray").querySelectorAll(".motif-chip").forEach((el) => {
    el.addEventListener("click", () => {
      const id = parseInt(el.dataset.mid, 10);
      if (state.jaalSelectedIds.has(id)) state.jaalSelectedIds.delete(id);
      else state.jaalSelectedIds.add(id);
      renderJaalMotifTray();
    });
  });
}

async function generateJaalPreview() {
  if (!state.project) return;
  $("jaalStatsText").textContent = "Packing sub-motifs seamlessly…";
  const rotBtn = document.querySelector("#jaalRotGroup .seg-btn.active");
  const res = await apiJson(`/api/project/${state.project.project_id}/jaal/preview`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      selected_indices: Array.from(state.jaalSelectedIds),
      min_gap_px: parseInt($("rngJaalGap").value, 10),
      target_fill_pct: parseInt($("rngJaalFill").value, 10),
      rotation_mode: rotBtn ? rotBtn.dataset.rot : "any",
      tile_wrap: true,
      seed: state.jaalSeed,
    }),
  });
  state.jaalPreviewGrid = b64ToUint8(res.grid_b64);
  state.jaalNewMask = b64ToUint8(res.new_copies_mask_b64);
  $("jaalStatsText").textContent = `${res.copies_placed} copies · free ground ${res.free_ground_before_pct}% → ${res.free_ground_after_pct}% (${res.elapsed_ms} ms)`;
  renderJaalPreviewCanvas();
}

function renderJaalPreviewCanvas() {
  if (!state.project || !state.jaalPreviewGrid) return;
  const w = state.project.width;
  const h = state.project.height;
  const showOrange = $("chkJaalOrange").checked;
  const tiled = $("chkJaalTile2x2").checked;
  const palRgb = state.project.palette.map(hexToRgbTuple);

  const tmp = document.createElement("canvas");
  tmp.width = w;
  tmp.height = h;
  const tctx = tmp.getContext("2d");
  const imgData = tctx.createImageData(w, h);
  for (let i = 0; i < state.jaalPreviewGrid.length; i++) {
    const p = i * 4;
    if (showOrange && state.jaalNewMask[i]) {
      imgData.data[p] = 249;
      imgData.data[p + 1] = 115;
      imgData.data[p + 2] = 22;
      imgData.data[p + 3] = 255;
    } else {
      const c = palRgb[state.jaalPreviewGrid[i]] || [255, 255, 255];
      imgData.data[p] = c[0];
      imgData.data[p + 1] = c[1];
      imgData.data[p + 2] = c[2];
      imgData.data[p + 3] = 255;
    }
  }
  tctx.putImageData(imgData, 0, 0);

  const jc = $("jaalPreviewCanvas");
  jc.width = tiled ? Math.min(840, w * 2) : Math.min(540, w);
  jc.height = Math.round((jc.width / w) * h);
  const ctx = jc.getContext("2d");
  ctx.imageSmoothingEnabled = false;
  if (tiled) {
    const hw = jc.width / 2;
    const hh = jc.height / 2;
    ctx.drawImage(tmp, 0, 0, hw, hh);
    ctx.drawImage(tmp, hw, 0, hw, hh);
    ctx.drawImage(tmp, 0, hh, hw, hh);
    ctx.drawImage(tmp, hw, hh, hw, hh);
  } else {
    ctx.drawImage(tmp, 0, 0, jc.width, jc.height);
  }
}

/* ==================== SINGLE-LINE CAD PUNCH CARD ==================== */
function getPunchSourceAspect() {
  if (state.punchSourceMode === "upload" && state.uploadInfo) {
    return { w: state.uploadInfo.width, h: state.uploadInfo.height, orig: state.uploadInfo.original_b64 };
  }
  if (state.project) {
    return { w: state.project.width, h: state.project.height, orig: null };
  }
  return { w: 600, h: 300, orig: null };
}

function getPunchLoom() {
  const [epi, ppi] = ($("punchLoomDensity").value || "100,100").split(",").map(Number);
  return { epi: epi || 100, ppi: ppi || 100, preset_id: "custom" };
}

function syncPunchDimensionsFromPreset() {
  const src = getPunchSourceAspect();
  const presetVal = $("punchHookPreset").value;
  if (presetVal === "custom") return;

  const hooks = parseInt(presetVal, 10);
  const w = hooks > 0 ? hooks : src.w;
  const loom = getPunchLoom();
  const matchCloth = $("chkPunchMatchCloth").checked;
  const h = matchCloth
    ? Math.max(16, Math.round(w * (src.h / Math.max(1, src.w)) * (loom.ppi / loom.epi)))
    : Math.max(16, Math.round(w * (src.h / Math.max(1, src.w))));
  $("inpPunchW").value = w;
  $("inpPunchH").value = h;
}

let punchDebounce = null;
function schedulePunchPreview() {
  clearTimeout(punchDebounce);
  punchDebounce = setTimeout(refreshPunchCardPreview, 160);
}

function enterPunchCardMode(mode = "upload") {
  state.punchSourceMode = mode;
  $("stepBtnPunchCard").disabled = false;
  const src = getPunchSourceAspect();
  if (src.orig) {
    $("punchOrigImg").src = src.orig;
  }
  syncPunchDimensionsFromPreset();
  setStep("punchcard");
  refreshPunchCardPreview();
}

function buildPunchPayload() {
  const dotMode = document.querySelector('input[name="punchDotMode"]:checked')?.value || "dotted_2";
  return {
    upload_id: state.punchSourceMode === "upload" ? state.uploadId : null,
    project_id: state.punchSourceMode === "project" && state.project ? state.project.project_id : null,
    target_width: parseInt($("inpPunchW").value, 10) || 600,
    target_height: parseInt($("inpPunchH").value, 10) || 300,
    dot_mode: dotMode,
    clarity: parseInt($("rngPunchClarity").value, 10) / 100,
    cleanliness: parseInt($("rngPunchClean").value, 10) / 100,
    reduce_hatching: $("chkPunchReduceHatch").checked,
    invert: $("chkPunchInvert").checked,
    auto_shape_fit: $("chkPunchAutoShapeFit").checked,
    max_gap_px: parseInt($("rngPunchMaxGap").value, 10) || 8,
    shape_fit_strength: parseInt($("rngPunchShapeFit").value, 10) / 100,
    match_cloth_shape: $("chkPunchMatchCloth").checked,
    ink_color: state.punchInkColor,
    loom: getPunchLoom(),
  };
}

async function refreshPunchCardPreview() {
  const payload = buildPunchPayload();
  if (!payload.upload_id && !payload.project_id) return;
  $("punchDimBadge").textContent = "Tracing & fitting shapes…";
  try {
    const res = await apiJson("/api/punch-card/preview", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    state.punchWidth = res.width;
    state.punchHeight = res.height;
    state.punchGrid = b64ToUint8(res.grid_b64);
    state.punchDiag = res.diagnostics;
    const d = res.diagnostics;
    $("punchDimBadge").textContent = `${res.width} × ${res.height} Hooks · ${d.punched_dots.toLocaleString()} Dots (${d.punch_density_pct}%)`;
    $("punchShapeFitReport").textContent = payload.auto_shape_fit
      ? `AI Shape Fit: ${d.gaps_bridged} gaps healed · ${d.shapes_refined} curves smoothed`
      : "AI Shape Fit off (raw traced skeleton).";
    renderPunchCardCanvas();
  } catch (err) {
    $("punchDimBadge").textContent = err.message || "Preview error";
  }
}

function renderPunchCardCanvas() {
  if (!state.punchGrid) return;
  const w = state.punchWidth;
  const h = state.punchHeight;
  const canvas = $("punchCardCanvas");
  const scrollWrap = $("punchOutputScroll");
  const rect = scrollWrap.getBoundingClientRect();

  const [ir, ig, ib] = hexToRgbTuple(state.punchInkColor);

  // Build 1:1 offscreen bitmap
  const tmp = document.createElement("canvas");
  tmp.width = w;
  tmp.height = h;
  const tctx = tmp.getContext("2d");
  const imgData = tctx.createImageData(w, h);
  for (let i = 0; i < state.punchGrid.length; i++) {
    const p = i * 4;
    if (state.punchGrid[i] > 0) {
      imgData.data[p] = ir;
      imgData.data[p + 1] = ig;
      imgData.data[p + 2] = ib;
      imgData.data[p + 3] = 255;
    } else {
      imgData.data[p] = 255;
      imgData.data[p + 1] = 255;
      imgData.data[p + 2] = 255;
      imgData.data[p + 3] = 255;
    }
  }
  tctx.putImageData(imgData, 0, 0);

  let scale = 1;
  if (state.punchZoom === "fit") {
    const availW = Math.max(240, rect.width - 28);
    const availH = Math.max(200, rect.height - 28);
    scale = Math.max(0.5, Math.min(availW / w, availH / h));
  } else {
    scale = parseFloat(state.punchZoom) || 2;
  }

  const dispW = Math.max(16, Math.round(w * scale));
  const dispH = Math.max(16, Math.round(h * scale));
  canvas.width = dispW;
  canvas.height = dispH;
  const ctx = canvas.getContext("2d");
  ctx.imageSmoothingEnabled = false;
  ctx.fillStyle = "#FFFFFF";
  ctx.fillRect(0, 0, dispW, dispH);
  ctx.drawImage(tmp, 0, 0, dispW, dispH);

  // Optional punch-card cell grid overlay when zoomed >= 3px per cell
  if ($("chkPunchGridLines").checked && scale >= 3) {
    ctx.beginPath();
    ctx.strokeStyle = "rgba(15, 81, 50, 0.16)";
    ctx.lineWidth = 0.7;
    for (let x = 0; x <= w; x++) {
      const sx = x * scale;
      ctx.moveTo(sx, 0);
      ctx.lineTo(sx, dispH);
    }
    for (let y = 0; y <= h; y++) {
      const sy = y * scale;
      ctx.moveTo(0, sy);
      ctx.lineTo(dispW, sy);
    }
    ctx.stroke();
  }
}

async function convertAndExportPunchCard(formatId, openInStudio = false) {
  const payload = buildPunchPayload();
  if (!payload.upload_id && !payload.project_id) return;
  const res = await apiJson("/api/punch-card/convert", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  loadProject(res.project);
  if (openInStudio) {
    setStep("studio");
    fitCanvasToViewport();
    showToast("Single-Line Punch Card opened in Studio!");
    return;
  }
  await downloadFormat(formatId);
}

/* ==================== EXPORT MODAL & DOWNLOAD ==================== */
function openExportModal() {
  if (!state.project) return;
  const c = state.project.cloth;
  $("exportSubTitle").textContent = `${state.project.name} · ${c.ends} × ${c.picks} cells · ${c.recommended_hooks} Hooks`;
  $("exportFormatGrid").innerHTML = state.formats
    .map(
      (f) => `
      <div class="export-card ${f.recommended ? "recommended" : ""}">
        <div class="export-ext">${f.extension}</div>
        <div class="export-meta">
          <strong>${f.label}</strong>
          <span>${f.description}</span>
        </div>
        <button class="btn-primary btn-sm" data-fmt="${f.id}">Download</button>
      </div>
    `
    )
    .join("");

  $("exportFormatGrid").querySelectorAll("button[data-fmt]").forEach((btn) => {
    btn.addEventListener("click", () => downloadFormat(btn.dataset.fmt));
  });
  $("modalExport").classList.remove("hidden");
}

async function downloadFormat(formatId) {
  if (!state.project) return;
  await syncProjectToBackend(false);
  const res = await apiJson(`/api/project/${state.project.project_id}/export`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      format_id: formatId,
      as_json: true,
      options: {
        true_density: $("chkExportTrueDensity").checked,
        weave_texture: $("chkExportWeaveTex").checked,
      },
    }),
  });

  // Native macOS Dotline.app bridge (NSSavePanel) if available
  if (window.webkit?.messageHandlers?.dotline) {
    window.webkit.messageHandlers.dotline.postMessage({
      action: "saveFile",
      filename: res.filename,
      data_b64: res.data_b64,
    });
    showToast(`Saving ${res.filename}…`);
    return;
  }

  // Standard browser / Chrome --app download fallback
  const bytes = b64ToUint8(res.data_b64);
  const blob = new Blob([bytes], { type: res.mime_type });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = res.filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  showToast(`Downloaded ${res.filename}`);
}

/* ==================== EVENT BINDINGS ==================== */
function setActiveSegmented(container, attrName, value) {
  container.querySelectorAll(".seg-btn").forEach((b) => {
    b.classList.toggle("active", b.dataset[attrName] === value);
  });
}

function bindEvents() {
  window.addEventListener("resize", () => {
    if ($("viewStudio").classList.contains("active")) {
      resizeCanvasViewport();
      renderStudio();
    }
  });

  $("btnHomeBrand").addEventListener("click", () => setStep("upload"));
  $("stepBtnUpload").addEventListener("click", () => setStep("upload"));
  $("stepBtnSetup").addEventListener("click", () => !($("stepBtnSetup").disabled) && setStep("setup"));
  $("stepBtnPunchCard").addEventListener("click", () => !($("stepBtnPunchCard").disabled) && setStep("punchcard"));
  $("stepBtnStudio").addEventListener("click", () => !($("stepBtnStudio").disabled) && setStep("studio"));

  // File Drop & Browse
  $("btnBrowseFile").addEventListener("click", () => {
    state.openPunchCardOnUpload = false;
    $("fileInput").click();
  });
  $("btnUploadPunchCard").addEventListener("click", () => {
    state.openPunchCardOnUpload = true;
    $("fileInput").click();
  });
  $("btnSwitchToPunchCard").addEventListener("click", () => enterPunchCardMode("upload"));
  $("btnOpenPunchFromStudio").addEventListener("click", async () => {
    await syncProjectToBackend(false);
    enterPunchCardMode("project");
  });

  // Dedicated Single-Line Punch Card controls
  $("punchViewTabs").addEventListener("click", (e) => {
    const b = e.target.closest(".seg-btn");
    if (!b) return;
    state.punchViewTab = b.dataset.ptab;
    setActiveSegmented($("punchViewTabs"), "ptab", state.punchViewTab);
    $("punchOrigWrap").classList.toggle("hidden", state.punchViewTab !== "compare");
    requestAnimationFrame(() => renderPunchCardCanvas());
  });
  $("punchZoomGroup").addEventListener("click", (e) => {
    const b = e.target.closest(".seg-btn");
    if (!b) return;
    state.punchZoom = b.dataset.pz;
    setActiveSegmented($("punchZoomGroup"), "pz", state.punchZoom);
    renderPunchCardCanvas();
  });
  $("chkPunchGridLines").addEventListener("change", () => renderPunchCardCanvas());
  document.querySelectorAll('input[name="punchDotMode"]').forEach((r) => {
    r.addEventListener("change", schedulePunchPreview);
  });
  $("punchHookPreset").addEventListener("change", () => {
    syncPunchDimensionsFromPreset();
    schedulePunchPreview();
  });
  $("punchLoomDensity").addEventListener("change", () => {
    syncPunchDimensionsFromPreset();
    schedulePunchPreview();
  });
  $("chkPunchMatchCloth").addEventListener("change", () => {
    syncPunchDimensionsFromPreset();
    schedulePunchPreview();
  });
  ["inpPunchW", "inpPunchH"].forEach((id) => {
    $(id).addEventListener("change", () => {
      $("punchHookPreset").value = "custom";
      schedulePunchPreview();
    });
  });
  $("rngPunchClarity").addEventListener("input", (e) => {
    $("valPunchClarity").textContent = `${e.target.value}%`;
    schedulePunchPreview();
  });
  $("rngPunchClean").addEventListener("input", (e) => {
    $("valPunchClean").textContent = `${e.target.value}%`;
    schedulePunchPreview();
  });
  ["chkPunchReduceHatch", "chkPunchInvert"].forEach((id) => {
    $(id).addEventListener("change", schedulePunchPreview);
  });
  $("chkPunchAutoShapeFit").addEventListener("change", (e) => {
    $("punchShapeFitControls").classList.toggle("hidden", !e.target.checked);
    schedulePunchPreview();
  });
  $("rngPunchMaxGap").addEventListener("input", (e) => {
    $("valPunchMaxGap").textContent = `${e.target.value} px`;
    schedulePunchPreview();
  });
  $("rngPunchShapeFit").addEventListener("input", (e) => {
    $("valPunchShapeFit").textContent = `${e.target.value}%`;
    schedulePunchPreview();
  });
  $("punchInkGroup").addEventListener("click", (e) => {
    const b = e.target.closest(".seg-btn");
    if (!b) return;
    state.punchInkColor = b.dataset.ink;
    setActiveSegmented($("punchInkGroup"), "ink", state.punchInkColor);
    renderPunchCardCanvas();
  });
  $("btnPunchExport1Bit").addEventListener("click", () => convertAndExportPunchCard("bmp_1bit", false));
  document.querySelectorAll("button[data-pfmt]").forEach((b) => {
    b.addEventListener("click", () => convertAndExportPunchCard(b.dataset.pfmt, false));
  });
  $("btnPunchOpenStudio").addEventListener("click", () => convertAndExportPunchCard("bmp_1bit", true));
  $("fileInput").addEventListener("change", (e) => {
    if (e.target.files[0]) handleFileUpload(e.target.files[0]);
    e.target.value = "";
  });

  const dz = $("dropzone");
  dz.addEventListener("dragover", (e) => { e.preventDefault(); dz.classList.add("drag-over"); });
  dz.addEventListener("dragleave", () => dz.classList.remove("drag-over"));
  dz.addEventListener("drop", (e) => {
    e.preventDefault();
    dz.classList.remove("drag-over");
    if (e.dataTransfer.files[0]) handleFileUpload(e.dataTransfer.files[0]);
  });

  $("btnNewBlank").addEventListener("click", async () => {
    const res = await apiJson("/api/new-blank", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ width: 160, height: 160, name: "New Saree Motif" }),
    });
    loadProject(res.project);
    setStep("studio");
  });

  // Step 2 Setup bindings
  $("setupPreviewTabs").addEventListener("click", (e) => {
    const b = e.target.closest(".seg-btn");
    if (!b) return;
    state.setupTab = b.dataset.tab;
    setActiveSegmented($("setupPreviewTabs"), "tab", state.setupTab);
    renderSetupPreviewImg();
  });

  $("setupSourceKind").addEventListener("click", (e) => {
    const b = e.target.closest(".seg-btn");
    if (!b) return;
    state.sourceKind = b.dataset.kind;
    setActiveSegmented($("setupSourceKind"), "kind", state.sourceKind);
    updateSetupVisibility();
    scheduleExtractPreview();
  });

  $("setupStyleTabs").addEventListener("click", (e) => {
    const b = e.target.closest(".seg-btn");
    if (!b) return;
    state.style = b.dataset.style;
    setActiveSegmented($("setupStyleTabs"), "style", state.style);
    updateSetupVisibility();
  });

  $("setupColorCount").addEventListener("click", (e) => {
    const b = e.target.closest(".seg-btn");
    if (!b) return;
    state.numColors = parseInt(b.dataset.c, 10);
    setActiveSegmented($("setupColorCount"), "c", b.dataset.c);
  });

  $("rngDetail").addEventListener("input", (e) => {
    $("valDetail").textContent = `${e.target.value}%`;
    scheduleExtractPreview();
  });
  $("rngClean").addEventListener("input", (e) => {
    $("valClean").textContent = `${e.target.value}%`;
    scheduleExtractPreview();
  });
  $("chkAutoPolish").addEventListener("change", scheduleExtractPreview);
  $("chkInvert").addEventListener("change", scheduleExtractPreview);
  $("setupPresetSelect").addEventListener("change", (e) => {
    applyPresetToSetup(e.target.value);
    scheduleExtractPreview();
  });
  ["inpEpi", "inpPpi", "inpWidthIn", "chkMatchClothShape", "chkKeepExactCad"].forEach((id) => {
    $(id).addEventListener("change", scheduleExtractPreview);
  });
  $("btnConvertToLoom").addEventListener("click", convertToLoom);

  // Studio Top Bar
  $("projectNameInput").addEventListener("change", (e) => {
    if (state.project) {
      state.project.name = e.target.value.trim() || "Dotline Design";
      syncProjectToBackend(false);
    }
  });

  $("btnUndo").addEventListener("click", async () => {
    if (!state.project) return;
    // If user just snapped a stroke, single Undo reverts to original hand-drawn stroke (Video 1!)
    if (state.lastStrokeRaw) {
      state.grid = state.lastStrokeRaw;
      state.lastStrokeRaw = null;
      renderStudio();
      syncProjectToBackend(false);
      showToast("Restored hand-drawn stroke");
      return;
    }
    const res = await apiJson(`/api/project/${state.project.project_id}/undo`, { method: "POST" });
    loadProject(res.project, true);
  });

  $("btnRedo").addEventListener("click", async () => {
    if (!state.project) return;
    const res = await apiJson(`/api/project/${state.project.project_id}/redo`, { method: "POST" });
    loadProject(res.project, true);
  });

  $("viewModeGroup").addEventListener("click", async (e) => {
    const b = e.target.closest(".seg-btn");
    if (!b) return;
    state.viewMode = b.dataset.view;
    setActiveSegmented($("viewModeGroup"), "view", state.viewMode);
    if (state.viewMode === "cloth" && state.project) {
      await syncProjectToBackend(false);
      const res = await apiJson(`/api/project/${state.project.project_id}/cloth-preview`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ true_density: true, weave_texture: true }),
      });
      $("clothOverlayImg").src = res.preview_b64;
    }
    fitCanvasToViewport();
    renderStudio();
  });

  $("btnToggleRepeat").addEventListener("click", () => {
    state.repeat2x2 = !state.repeat2x2;
    $("btnToggleRepeat").classList.toggle("active", state.repeat2x2);
    renderStudio();
  });

  $("btnOpenExport").addEventListener("click", openExportModal);

  // Tool Dock
  $("toolDock").querySelectorAll(".tool-btn[data-tool]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.tool = btn.dataset.tool;
      $("toolDock").querySelectorAll(".tool-btn[data-tool]").forEach((b) => b.classList.toggle("active", b === btn));
      updateStatusBar();
    });
    btn.addEventListener("contextmenu", (e) => {
      e.preventDefault();
      $("pencilPopover").classList.toggle("hidden");
    });
  });

  $("btnPencilPropsToggle").addEventListener("click", () => $("pencilPopover").classList.toggle("hidden"));
  $("btnClosePopover").addEventListener("click", () => $("pencilPopover").classList.add("hidden"));
  $("btnBrushMinus").addEventListener("click", () => {
    state.brushSize = Math.max(1, state.brushSize - 1);
    $("valBrushSize").textContent = state.brushSize;
  });
  $("btnBrushPlus").addEventListener("click", () => {
    state.brushSize = Math.min(8, state.brushSize + 1);
    $("valBrushSize").textContent = state.brushSize;
  });
  $("brushShapeGroup").addEventListener("click", (e) => {
    const b = e.target.closest(".seg-btn");
    if (!b) return;
    state.brushShape = b.dataset.shape;
    setActiveSegmented($("brushShapeGroup"), "shape", state.brushShape);
  });
  $("chkSnapToShape").addEventListener("change", (e) => {
    state.snapToShape = e.target.checked;
    $("pencilSnapBadge").classList.toggle("hidden", !state.snapToShape);
    updateStatusBar();
  });
  $("replaceScopeGroup").addEventListener("click", (e) => {
    const b = e.target.closest(".seg-btn");
    if (!b) return;
    state.replaceScope = b.dataset.scope;
    setActiveSegmented($("replaceScopeGroup"), "scope", state.replaceScope);
    updateStatusBar();
  });

  $("btnSymmetryMode").addEventListener("click", () => {
    const order = ["off", "h", "v", "quad"];
    state.symmetry = order[(order.indexOf(state.symmetry) + 1) % order.length];
    const badge = $("symBadge");
    if (state.symmetry === "off") {
      badge.classList.add("hidden");
    } else {
      badge.classList.remove("hidden");
      badge.textContent = state.symmetry === "quad" ? "4×" : state.symmetry.toUpperCase();
    }
    renderStudio();
  });

  // Canvas Interaction (Draw, Snap-to-Shape, Pan, Wheel Zoom)
  const vp = $("canvasViewport");
  vp.addEventListener("contextmenu", (e) => e.preventDefault());

  vp.addEventListener("mousedown", (e) => {
    if (!state.project || state.viewMode === "cloth") return;
    state.lastStrokeRaw = null;
    if (e.button === 1 || state.tool === "pan" || state.spaceDown) {
      state.isPanning = true;
      state.panStart = { x: e.clientX - state.panX, y: e.clientY - state.panY };
      return;
    }

    const cell = screenToCell(e.clientX, e.clientY);
    if (!cell || cell.x < 0 || cell.y < 0 || cell.x >= state.project.width || cell.y >= state.project.height) return;

    const colorIdx = e.button === 2 || state.tool === "eraser" ? state.secondaryIdx : state.primaryIdx;

    if (state.tool === "eyedropper") {
      const picked = state.grid[cell.y * state.project.width + cell.x];
      if (e.button === 2) state.secondaryIdx = picked;
      else state.primaryIdx = picked;
      renderPaletteInspector();
      showToast(`Picked color index ${picked}`);
      return;
    }

    if (state.tool === "fill" || state.tool === "replace") {
      state.preStrokeGrid = state.grid.slice();
      const globalReplace = state.tool === "replace" && state.replaceScope === "canvas";
      floodFillAt(cell.x, cell.y, colorIdx, globalReplace);
      renderStudio();
      syncProjectToBackend(true);
      return;
    }

    // Pencil / Eraser continuous drawing + Snap-to-Shape monitor
    state.isDrawing = true;
    state.preStrokeGrid = state.grid.slice();
    state.strokePoints = [[cell.x, cell.y]];
    state.snappedSpec = null;
    stampBrushAt(cell.x, cell.y, colorIdx);
    renderStudio();

    clearTimeout(state.snapTimer);
    if (state.snapToShape && state.tool === "pencil") {
      state.snapTimer = setTimeout(() => triggerSnapToShape(colorIdx), 420);
    }
  });

  window.addEventListener("mousemove", (e) => {
    if (state.isPanning && state.panStart) {
      state.panX = e.clientX - state.panStart.x;
      state.panY = e.clientY - state.panStart.y;
      renderStudio();
      return;
    }
    const cell = screenToCell(e.clientX, e.clientY);
    if (cell && state.project) {
      state.cursorCell = cell;
      if (cell.x >= 0 && cell.y >= 0 && cell.x < state.project.width && cell.y < state.project.height) {
        $("statusCoords").textContent = `End ${cell.x + 1}, Pick ${cell.y + 1}`;
      }
      if (state.isDrawing) {
        const colorIdx = state.tool === "eraser" ? state.secondaryIdx : state.primaryIdx;
        if (state.snappedSpec) {
          if (state.snappedSpec.shape === "line") {
            state.snappedSpec.p1 = [cell.x, cell.y];
          } else {
            state.snappedSpec.rx = Math.max(1, Math.abs(cell.x - state.snappedSpec.cx));
            state.snappedSpec.ry = Math.max(1, Math.abs(cell.y - state.snappedSpec.cy));
          }
          rasterizeSnappedSpec(state.snappedSpec, colorIdx);
        } else {
          const last = state.strokePoints[state.strokePoints.length - 1];
          if (!last || last[0] !== cell.x || last[1] !== cell.y) {
            if (last) drawBresenham(last[0], last[1], cell.x, cell.y, colorIdx);
            else stampBrushAt(cell.x, cell.y, colorIdx);
            state.strokePoints.push([cell.x, cell.y]);

            clearTimeout(state.snapTimer);
            if (state.snapToShape && state.tool === "pencil") {
              state.snapTimer = setTimeout(() => triggerSnapToShape(colorIdx), 420);
            }
          }
        }
      }
      renderStudio();
    }
  });

  window.addEventListener("mouseup", () => {
    if (state.isPanning) {
      state.isPanning = false;
      state.panStart = null;
    }
    if (state.isDrawing) {
      state.isDrawing = false;
      clearTimeout(state.snapTimer);
      syncProjectToBackend(true);
    }
  });

  vp.addEventListener("wheel", (e) => {
    e.preventDefault();
    const rect = vp.getBoundingClientRect();
    const mx = e.clientX - rect.left;
    const my = e.clientY - rect.top;
    const factor = e.deltaY < 0 ? 1.14 : 0.88;
    const newZoom = Math.max(0.2, Math.min(48, state.zoom * factor));
    const ratio = newZoom / state.zoom;
    state.panX = mx - (mx - state.panX) * ratio;
    state.panY = my - (my - state.panY) * ratio;
    state.zoom = newZoom;
    updateStatusBar();
    renderStudio();
  }, { passive: false });

  // Zoom Buttons
  $("btnZoomIn").addEventListener("click", () => { state.zoom = Math.min(48, state.zoom * 1.25); updateStatusBar(); renderStudio(); });
  $("btnZoomOut").addEventListener("click", () => { state.zoom = Math.max(0.2, state.zoom * 0.8); updateStatusBar(); renderStudio(); });
  $("btnZoomFit").addEventListener("click", () => { fitCanvasToViewport(); renderStudio(); });
  $("chkShowGrid").addEventListener("change", (e) => { state.showGrid = e.target.checked; renderStudio(); });

  // Keyboard shortcuts
  window.addEventListener("keydown", (e) => {
    state.shiftDown = e.shiftKey;
    if (state.isDrawing && state.snappedSpec) {
      rasterizeSnappedSpec(state.snappedSpec, state.primaryIdx);
      renderStudio();
    }
    if (e.target.matches("input, select, textarea")) return;
    if (e.code === "Space") state.spaceDown = true;
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "z") {
      e.preventDefault();
      if (e.shiftKey) $("btnRedo").click();
      else $("btnUndo").click();
      return;
    }
    const keyTool = { b: "pencil", e: "eraser", f: "fill", q: "replace", i: "eyedropper", h: "pan" };
    const k = e.key.toLowerCase();
    if (keyTool[k]) {
      const btn = $("toolDock").querySelector(`.tool-btn[data-tool="${keyTool[k]}"]`);
      if (btn) btn.click();
    } else if (k === "m") {
      $("btnSymmetryMode").click();
    }
  });
  window.addEventListener("keyup", (e) => {
    state.shiftDown = e.shiftKey;
    if (e.code === "Space") state.spaceDown = false;
  });

  // Inspector Tabs
  document.querySelectorAll(".insp-tab").forEach((t) => {
    t.addEventListener("click", () => {
      document.querySelectorAll(".insp-tab").forEach((x) => x.classList.toggle("active", x === t));
      const key = "pane" + t.dataset.tab[0].toUpperCase() + t.dataset.tab.slice(1);
      document.querySelectorAll(".insp-pane").forEach((p) => p.classList.toggle("active", p.id === key));
    });
  });

  // Palette Actions
  $("btnSwapColors").addEventListener("click", () => {
    [state.primaryIdx, state.secondaryIdx] = [state.secondaryIdx, state.primaryIdx];
    renderPaletteInspector();
  });

  $("selPalettePreset").addEventListener("change", (e) => {
    const preset = state.palettes.find((p) => p.id === e.target.value);
    if (!preset || !state.project) return;
    preset.colors.forEach((c, i) => {
      if (i < state.project.palette.length) state.project.palette[i] = c;
    });
    renderPaletteInspector();
    renderStudio();
    syncProjectToBackend(true);
    e.target.value = "";
  });

  $("btnMergeRareColors").addEventListener("click", async () => {
    if (!state.project) return;
    const total = Math.max(1, state.grid.length);
    const counts = new Uint32Array(16);
    for (let i = 0; i < state.grid.length; i++) if (state.grid[i] < 16) counts[state.grid[i]]++;
    let merged = 0;
    for (let idx = 2; idx < 16; idx++) {
      if (counts[idx] > 0 && counts[idx] / total < 0.005) {
        await runOptimizer("merge-color", { from_index: idx, to_index: 0 }, `Merged rare color ${idx}`);
        merged++;
      }
    }
    if (merged === 0) showToast("No rare stray colors (<0.5%) found.");
  });

  // Optimizer Actions
  $("btnCleanLines").addEventListener("click", () =>
    runOptimizer("clean-lines", { target_index: state.primaryIdx || 1, thin_to_1px: true, strip_faint: true }, "Polished to crisp 1-px lines!")
  );
  $("btnDespeckle").addEventListener("click", () =>
    runOptimizer("despeckle", { min_speck_size: 4 }, "Removed stray dust dots!")
  );

  $("btnCheckFloats").addEventListener("click", async () => {
    if (!state.project) return;
    await syncProjectToBackend(false);
    const res = await apiJson(`/api/project/${state.project.project_id}/optimize/analyze-floats`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ max_float: parseInt($("inpMaxFloat").value, 10) || 10 }),
    });
    state.floatOverlayMask = res.risk_pixels > 0 ? b64ToUint8(res.risk_mask_b64) : null;
    renderStudio();
    const note = $("floatReportText");
    note.classList.remove("hidden");
    note.textContent = `Max Weft: ${res.max_weft_float} · Max Warp: ${res.max_warp_float} · ${res.risk_pct}% cells exceed ${res.limit} threads.`;
  });

  $("btnBindFloats").addEventListener("click", async () => {
    const res = await runOptimizer(
      "bind-floats",
      {
        max_float: parseInt($("inpMaxFloat").value, 10) || 10,
        weave_type: $("selBindWeave").value,
        margin: 1,
      },
      "Added satin/twill bindings inside long floats!"
    );
    if (res && res.report) {
      const note = $("floatReportText");
      note.classList.remove("hidden");
      note.textContent = `Added ${res.report.stitches_added} binding points. Risky cells ${res.report.before_risk_pixels} → ${res.report.after_risk_pixels}.`;
    }
  });

  ["btnMirrorH", "btnFlipH", "btnRot90"].forEach((id) => {
    $(id).addEventListener("click", () => runOptimizer("transform", { op: $(id).dataset.op }, "Transformed loom layout"));
  });

  $("btnUpdateLoomMeta").addEventListener("click", () => {
    if (!state.project) return;
    state.project.loom.epi = parseFloat($("infoEpi").value) || 192;
    state.project.loom.ppi = parseFloat($("infoPpi").value) || 60;
    state.project.loom.hooks = parseInt($("infoHooks").value, 10) || 1344;
    syncProjectToBackend(false);
    renderStudio();
    showToast("Updated loom EPI/PPI density");
  });

  // Jaal Modal Events
  $("btnOpenJaalModal").addEventListener("click", openJaalModal);
  $("rngJaalGap").addEventListener("input", (e) => { $("valJaalGap").textContent = `${e.target.value} px`; });
  $("rngJaalFill").addEventListener("input", (e) => { $("valJaalFill").textContent = `${e.target.value}%`; });
  $("jaalRotGroup").addEventListener("click", (e) => {
    const b = e.target.closest(".seg-btn");
    if (b) setActiveSegmented($("jaalRotGroup"), "rot", b.dataset.rot);
  });
  $("btnJaalPreview").addEventListener("click", generateJaalPreview);
  $("btnJaalShuffle").addEventListener("click", () => { state.jaalSeed += 17; generateJaalPreview(); });
  $("chkJaalOrange").addEventListener("change", renderJaalPreviewCanvas);
  $("chkJaalTile2x2").addEventListener("change", renderJaalPreviewCanvas);
  $("btnJaalApply").addEventListener("click", async () => {
    const res = await apiJson(`/api/project/${state.project.project_id}/jaal/apply`, { method: "POST" });
    loadProject(res.project, true);
    $("modalJaal").classList.add("hidden");
    showToast("Applied dense Jaal layout to loom grid!");
  });

  // Resize Modal Events
  $("btnOpenResizeModal").addEventListener("click", () => {
    if (!state.project) return;
    const w = state.project.width;
    const h = state.project.height;
    const aspect = state.project.loom.epi / state.project.loom.ppi;
    $("resWidth").value = w;
    $("resHeight").value = h;
    const updateClothReadout = () => {
      const rw = parseInt($("resWidth").value, 10) || w;
      const rh = parseInt($("resHeight").value, 10) || h;
      $("resClothReadout").value = `${(rw / state.project.loom.epi).toFixed(2)}" × ${(rh / state.project.loom.ppi).toFixed(2)}"`;
    };
    updateClothReadout();
    $("resWidth").oninput = updateClothReadout;
    $("resHeight").oninput = updateClothReadout;

    const sameWidthH = Math.max(8, Math.round(h / aspect));
    const sameRowsW = Math.max(8, Math.round(w * aspect));
    $("resizeSmartChips").innerHTML = `
      <button class="smart-chip" data-rw="${w}" data-rh="${sameWidthH}">${w} × ${sameWidthH} (same width, true cloth)</button>
      <button class="smart-chip" data-rw="${sameRowsW}" data-rh="${h}">${sameRowsW} × ${h} (same rows, true cloth)</button>
    `;
    $("resizeSmartChips").querySelectorAll(".smart-chip").forEach((c) => {
      c.addEventListener("click", () => {
        $("resWidth").value = c.dataset.rw;
        $("resHeight").value = c.dataset.rh;
        updateClothReadout();
      });
    });
    $("modalResize").classList.remove("hidden");
  });

  $("btnApplyResize").addEventListener("click", async () => {
    const method = document.querySelector('input[name="resizeMethod"]:checked').value;
    await runOptimizer(
      "resize",
      {
        width: parseInt($("resWidth").value, 10),
        height: parseInt($("resHeight").value, 10),
        method,
      },
      "Resized design for loom!"
    );
    $("modalResize").classList.add("hidden");
    fitCanvasToViewport();
    renderStudio();
  });

  // Modal Close handlers
  document.querySelectorAll("[data-close]").forEach((btn) => {
    btn.addEventListener("click", () => $(btn.dataset.close).classList.add("hidden"));
  });
}

window.addEventListener("DOMContentLoaded", init);
