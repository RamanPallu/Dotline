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
  needsStudioFit: false,
  clothImageReady: false,
  clothLoadedProjectId: null,
  clothFetchSeq: 0,
  exportFetchSeq: 0,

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
  bezierCurve: null, // { p0:{x,y}, c1:{x,y}, c2:{x,y}, p3:{x,y}, activeHandle:null }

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
  punchInkColor: "#111315",
  punchDotConnectivity: 8,
  punchGrid: null,
  punchWidth: 600,
  punchHeight: 300,
  punchDiag: null,
  punchPreviewSeq: 0,
  punchPreviewDirty: false,
  punchPreviewPromise: null,
  punchTransferKey: null,
};

const $ = (id) => document.getElementById(id);

function computeWheelZoomFactor(e) {
  if (Math.abs(e.deltaY) < 0.01) return 1;
  const step = e.ctrlKey ? -e.deltaY * 0.01 : -e.deltaY * 0.0025;
  return Math.exp(Math.max(-0.22, Math.min(0.22, step)));
}

function createPanZoomController({
  viewportEl,
  zoomReadoutEl = null,
  btnIn = null,
  btnOut = null,
  btnFit = null,
  getContentSize,
  getAspectFactor = () => 1.0,
  minZoom = 0.05,
  maxZoom = 32,
  padding = 28,
  onRender,
  syncPeer = null,
}) {
  const pz = {
    zoom: 1,
    panX: 0,
    panY: 0,
    isFit: true,
    isPanning: false,
    panStart: null,
    lastSizeKey: "",
    pendingResetFit: false,
  };

  function getViewportSize() {
    const rect = viewportEl.getBoundingClientRect();
    return { vw: rect.width, vh: rect.height };
  }

  function updateReadout() {
    if (zoomReadoutEl) {
      zoomReadoutEl.textContent = `${Math.round(pz.zoom * 100)}%`;
    }
  }

  function notifyAndRender() {
    updateReadout();
    onRender(pz);
  }

  function fit() {
    const size = getContentSize();
    if (!size || !size.w || !size.h) return;
    const { vw, vh } = getViewportSize();
    if (vw <= 20 || vh <= 20) {
      pz.pendingResetFit = true;
      return;
    }
    const aspect = getAspectFactor();
    const availW = Math.max(16, vw - padding);
    const availH = Math.max(16, vh - padding);
    const scale = Math.max(
      minZoom,
      Math.min(maxZoom, Math.min(availW / size.w, availH / (size.h * aspect)))
    );
    pz.zoom = scale;
    pz.panX = (vw - size.w * scale) / 2;
    pz.panY = (vh - size.h * scale * aspect) / 2;
    pz.isFit = true;
    pz.pendingResetFit = false;
    pz.lastSizeKey = `${size.w}x${size.h}x${aspect.toFixed(4)}`;
    notifyAndRender();
  }

  function zoomAt(localX, localY, targetZoom) {
    const size = getContentSize();
    if (!size || !size.w || !size.h) return;
    const { vw, vh } = getViewportSize();
    if (vw <= 0 || vh <= 0) return;
    const newZoom = Math.max(minZoom, Math.min(maxZoom, targetZoom));
    const ratio = newZoom / pz.zoom;
    pz.panX = localX - (localX - pz.panX) * ratio;
    pz.panY = localY - (localY - pz.panY) * ratio;
    pz.zoom = newZoom;
    pz.isFit = false;
    notifyAndRender();
  }

  function zoomBy(factor, includePeer = true) {
    const { vw, vh } = getViewportSize();
    zoomAt(vw / 2, vh / 2, pz.zoom * factor);
    if (includePeer) syncPeer?.()?.zoomBy(factor, false);
  }

  function zoomTo(targetZoom, includePeer = true) {
    const { vw, vh } = getViewportSize();
    zoomAt(vw / 2, vh / 2, targetZoom);
    if (includePeer) syncPeer?.()?.zoomTo(targetZoom, false);
  }

  function fitWithPeer() {
    fit();
    syncPeer?.()?.fit();
  }

  function resetToFit() {
    pz.isFit = true;
    pz.pendingResetFit = true;
    pz.lastSizeKey = "";
  }

  function onContentChanged({ resetFit = false } = {}) {
    const size = getContentSize();
    if (!size || !size.w || !size.h) return;
    const aspect = getAspectFactor();
    const key = `${size.w}x${size.h}x${aspect.toFixed(4)}`;
    if (resetFit || pz.pendingResetFit || pz.isFit || key !== pz.lastSizeKey) {
      fit();
    } else {
      notifyAndRender();
    }
  }

  function onVisible() {
    if (pz.pendingResetFit || pz.isFit) {
      fit();
    } else {
      notifyAndRender();
    }
  }

  viewportEl.addEventListener(
    "wheel",
    (e) => {
      const size = getContentSize();
      if (!size || !size.w || !size.h) return;
      e.preventDefault();
      const factor = computeWheelZoomFactor(e);
      if (factor === 1) return;
      const rect = viewportEl.getBoundingClientRect();
      zoomAt(e.clientX - rect.left, e.clientY - rect.top, pz.zoom * factor);
    },
    { passive: false }
  );

  viewportEl.addEventListener("mousedown", (e) => {
    if (e.button !== 0 && e.button !== 1) return;
    const size = getContentSize();
    if (!size || !size.w || !size.h) return;
    e.preventDefault();
    pz.isPanning = true;
    pz.panStart = { x: e.clientX - pz.panX, y: e.clientY - pz.panY };
    viewportEl.classList.add("is-panning");
  });

  window.addEventListener("mousemove", (e) => {
    if (!pz.isPanning || !pz.panStart) return;
    pz.panX = e.clientX - pz.panStart.x;
    pz.panY = e.clientY - pz.panStart.y;
    pz.isFit = false;
    notifyAndRender();
  });

  window.addEventListener("mouseup", () => {
    if (!pz.isPanning) return;
    pz.isPanning = false;
    pz.panStart = null;
    viewportEl.classList.remove("is-panning");
  });

  viewportEl.addEventListener("dblclick", () => fit());

  btnIn?.addEventListener("click", () => zoomBy(1.25));
  btnOut?.addEventListener("click", () => zoomBy(0.8));
  btnFit?.addEventListener("click", () => fitWithPeer());
  zoomReadoutEl?.addEventListener("click", () => zoomTo(1.0));

  return {
    state: pz,
    fit,
    fitWithPeer,
    zoomBy,
    zoomTo,
    resetToFit,
    onContentChanged,
    onVisible,
    render: notifyAndRender,
  };
}

function bindImagePanZoom({
  viewportEl,
  imgEl,
  zoomReadoutEl = null,
  btnIn = null,
  btnOut = null,
  btnFit = null,
  getPixelated = null,
  minZoom = 0.05,
  maxZoom = 32,
}) {
  const ctrl = createPanZoomController({
    viewportEl,
    zoomReadoutEl,
    btnIn,
    btnOut,
    btnFit,
    minZoom,
    maxZoom,
    padding: 32,
    getContentSize: () =>
      imgEl.naturalWidth > 0 && imgEl.naturalHeight > 0
        ? { w: imgEl.naturalWidth, h: imgEl.naturalHeight }
        : null,
    onRender: ({ zoom, panX, panY }) => {
      const w = imgEl.naturalWidth;
      const h = imgEl.naturalHeight;
      if (!w || !h) {
        imgEl.style.opacity = "0";
        return;
      }
      imgEl.style.opacity = "1";
      imgEl.style.width = `${w}px`;
      imgEl.style.height = `${h}px`;
      imgEl.style.transform = `translate(${panX}px, ${panY}px) scale(${zoom})`;
      imgEl.style.imageRendering = getPixelated?.(zoom) ? "pixelated" : "auto";
    },
  });
  imgEl.addEventListener("load", () => ctrl.onContentChanged());
  ctrl.setSrc = (src) => {
    if (!src) return;
    if (imgEl.getAttribute("src") === src) {
      if (imgEl.complete && imgEl.naturalWidth > 0) ctrl.onContentChanged();
      return;
    }
    imgEl.src = src;
  };
  return ctrl;
}

let setupPanZoom = null;
let punchPanZoom = null;
let punchOrigPanZoom = null;
let jaalPanZoom = null;
let exportPanZoom = null;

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
    onepx: ["viewOnePx", "stepBtnOnePx"],
  };
  Object.entries(stepMap).forEach(([key, [viewId, btnId]]) => {
    $(viewId).classList.toggle("active", key === step);
    $(btnId).classList.toggle("active", key === step);
  });
  $("studioTopActions").classList.toggle("visible", step === "studio");
  if (step === "onepx") {
    window.DotlineOnePx?.onActivate();
    return;
  }
  if (step === "setup") {
    requestAnimationFrame(() => setupPanZoom?.onVisible());
  } else if (step === "studio") {
    requestAnimationFrame(() => {
      resizeCanvasViewport();
      if (state.needsStudioFit) {
        fitCanvasToViewport();
        state.needsStudioFit = false;
      }
      renderStudio();
    });
  } else if (step === "punchcard") {
    requestAnimationFrame(() => {
      punchPanZoom?.onVisible();
      if (state.punchViewTab === "compare") punchOrigPanZoom?.onVisible();
    });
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

  setupPanZoom = bindImagePanZoom({
    viewportEl: $("setupCanvasWrap"),
    imgEl: $("setupPreviewImg"),
    zoomReadoutEl: $("setupZoomVal"),
    btnIn: $("btnSetupZoomIn"),
    btnOut: $("btnSetupZoomOut"),
    btnFit: $("btnSetupZoomFit"),
    getPixelated: (z) => (state.setupTab === "original" ? z >= 3 : z >= 1.5),
  });

  punchOrigPanZoom = bindImagePanZoom({
    viewportEl: $("punchOrigViewport"),
    imgEl: $("punchOrigImg"),
    getPixelated: (z) => z >= 2.5,
  });

  punchPanZoom = createPanZoomController({
    viewportEl: $("punchOutputScroll"),
    zoomReadoutEl: $("punchZoomVal"),
    btnIn: $("btnPunchZoomIn"),
    btnOut: $("btnPunchZoomOut"),
    btnFit: $("btnPunchZoomFit"),
    minZoom: 0.05,
    maxZoom: 32,
    padding: 28,
    getContentSize: () => (state.punchGrid ? { w: state.punchWidth, h: state.punchHeight } : null),
    onRender: () => renderPunchCardCanvas(),
    syncPeer: () => (state.punchViewTab === "compare" ? punchOrigPanZoom : null),
  });

  jaalPanZoom = createPanZoomController({
    viewportEl: $("jaalPreviewViewport"),
    zoomReadoutEl: $("jaalZoomVal"),
    btnIn: $("btnJaalZoomIn"),
    btnOut: $("btnJaalZoomOut"),
    btnFit: $("btnJaalZoomFit"),
    minZoom: 0.05,
    maxZoom: 32,
    padding: 24,
    getContentSize: () => {
      if (!state.project || !state.jaalPreviewGrid) return null;
      const mult = $("chkJaalTile2x2").checked ? 2 : 1;
      return { w: state.project.width * mult, h: state.project.height * mult };
    },
    onRender: () => renderJaalPreviewCanvas(),
  });

  exportPanZoom = bindImagePanZoom({
    viewportEl: $("exportPreviewViewport"),
    imgEl: $("exportPreviewImg"),
    zoomReadoutEl: $("exportZoomVal"),
    btnIn: $("btnExportZoomIn"),
    btnOut: $("btnExportZoomOut"),
    btnFit: $("btnExportZoomFit"),
    getPixelated: (z) => z >= 2 || !$("chkExportWeaveTex").checked,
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
  setupPanZoom?.resetToFit();
  punchPanZoom?.resetToFit();
  punchOrigPanZoom?.resetToFit();
  state.punchGrid = null;
  state.punchDiag = null;
  state.punchPreviewDirty = false;
  state.punchTransferKey = null;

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
  const src = state.previewData[key] || state.previewData.drawing_b64;
  if (setupPanZoom) setupPanZoom.setSrc(src);
  else $("setupPreviewImg").src = src;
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
  state.clothImageReady = false;
  $("stepBtnStudio").disabled = false;
  $("stepBtnPunchCard").disabled = false;
  $("projectNameInput").value = proj.name;
  $("btnUndo").disabled = false;
  $("btnRedo").disabled = false;

  renderPaletteInspector();
  renderInfoInspector();
  updateStatusBar();
  updateCanvasCursor();
  if (!preserveView) {
    state.needsStudioFit = true;
    fitCanvasToViewport();
  }
  renderStudio();
  if (state.viewMode === "cloth") {
    fetchClothPreviewForStudio();
  }
}

function updateCanvasCursor() {
  const vp = $("canvasViewport");
  if (!vp) return;
  const usePan = state.viewMode === "cloth" || state.tool === "pan" || state.spaceDown;
  vp.classList.toggle("pan-cursor", usePan);
}

async function fetchClothPreviewForStudio() {
  if (!state.project) return;
  const pid = state.project.project_id;
  const seq = ++state.clothFetchSeq;
  await syncProjectToBackend(false);
  const res = await apiJson(`/api/project/${pid}/cloth-preview`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ true_density: true, weave_texture: true }),
  });
  if (seq !== state.clothFetchSeq || !state.project || state.project.project_id !== pid) return;
  const img = $("clothOverlayImg");
  img.onload = () => {
    if (seq !== state.clothFetchSeq) return;
    state.clothImageReady = true;
    state.clothLoadedProjectId = pid;
    if (state.viewMode === "cloth") renderStudio();
  };
  img.src = res.preview_b64;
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
  state.zoom = Math.max(0.05, Math.min(36, Math.min(scaleX, scaleY)));
  state.panX = (rect.width - state.project.width * state.zoom) / 2;
  state.panY = (rect.height - state.project.height * state.zoom * aspect) / 2;
  updateStatusBar();
}

function zoomStudioAroundCenter(targetZoom) {
  if (!state.project) return;
  const rect = $("canvasViewport").getBoundingClientRect();
  if (rect.width <= 0 || rect.height <= 0) return;
  const cx = rect.width / 2;
  const cy = rect.height / 2;
  const newZoom = Math.max(0.05, Math.min(48, targetZoom));
  const ratio = newZoom / state.zoom;
  state.panX = cx - (cx - state.panX) * ratio;
  state.panY = cy - (cy - state.panY) * ratio;
  state.zoom = newZoom;
  updateStatusBar();
  renderStudio();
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
  const clothEl = $("clothOverlayImg");
  clothEl.classList.add("hidden");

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

  const useClothTexture =
    state.viewMode === "cloth" &&
    state.clothImageReady &&
    state.clothLoadedProjectId === state.project.project_id &&
    clothEl.complete &&
    clothEl.naturalWidth > 0;
  const sourceDrawable = useClothTexture ? clothEl : offCanvas;
  ctx.imageSmoothingEnabled = useClothTexture && cellW < 4;

  // Draw 2x2 ghost repeat tiles if enabled
  if (state.repeat2x2) {
    ctx.globalAlpha = 0.52;
    const offsets = [
      [-drawW, 0], [drawW, 0], [0, -drawH], [0, drawH],
      [-drawW, -drawH], [drawW, -drawH], [-drawW, drawH], [drawW, drawH],
    ];
    for (const [ox, oy] of offsets) {
      ctx.drawImage(sourceDrawable, state.panX + ox, state.panY + oy, drawW, drawH);
    }
    ctx.globalAlpha = 1.0;
  }

  // Main Loom Grid / Woven Cloth Simulation
  ctx.shadowColor = "rgba(0,0,0,0.12)";
  ctx.shadowBlur = 14;
  ctx.drawImage(sourceDrawable, state.panX, state.panY, drawW, drawH);
  ctx.shadowBlur = 0;

  // Draw subtle pixel grid when zoomed in >= 5px (grid/woven modes)
  if (state.viewMode !== "cloth" && state.showGrid && cellW >= 5 && cellH >= 5) {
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

  // Interactive Cubic Bezier Curve Preview + Anchors & Tangent Handles (Ref Video 00:35-00:46)
  if (state.bezierCurve) {
    renderStudioBezierOverlay(ctx, cellW, cellH);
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
  if (state.viewMode === "cloth") {
    $("statusToolHint").textContent = "Cloth Look · Drag to pan · Scroll or +/− to zoom";
    return;
  }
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

function mirrorCellCoords(cx, cy, w, h, sym = state.symmetry) {
  const res = [[cx, cy]];
  if (sym === "h" || sym === "quad") res.push([w - 1 - cx, cy]);
  if (sym === "v" || sym === "quad") res.push([cx, h - 1 - cy]);
  if (sym === "quad") res.push([w - 1 - cx, h - 1 - cy]);
  return res;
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
  let px = Math.round(p0.x);
  let py = Math.round(p0.y);
  const pushBresenham = (x0, y0, x1, y1) => {
    let dx = Math.abs(x1 - x0), dy = -Math.abs(y1 - y0);
    let sx = x0 < x1 ? 1 : -1, sy = y0 < y1 ? 1 : -1;
    let err = dx + dy, cx = x0, cy = y0;
    while (true) {
      const k = `${cx},${cy}`;
      if (!seen.has(k)) { seen.add(k); pts.push([cx, cy]); }
      if (cx === x1 && cy === y1) break;
      const e2 = 2 * err;
      if (e2 >= dy) { err += dy; cx += sx; }
      if (e2 <= dx) { err += dx; cy += sy; }
    }
  };
  for (let i = 1; i <= steps; i++) {
    const t = i / steps;
    const mt = 1 - t;
    const nx = Math.round(mt * mt * mt * p0.x + 3 * mt * mt * t * c1.x + 3 * mt * t * t * c2.x + t * t * t * p3.x);
    const ny = Math.round(mt * mt * mt * p0.y + 3 * mt * mt * t * c1.y + 3 * mt * t * t * c2.y + t * t * t * p3.y);
    pushBresenham(px, py, nx, ny);
    px = nx; py = ny;
  }
  return pts;
}

function renderStudioBezierOverlay(ctx, cellW, cellH) {
  const b = state.bezierCurve;
  if (!b || !state.project) return;
  const w = state.project.width, h = state.project.height;
  const colorHex = state.project.palette[state.primaryIdx] || "#111315";
  const basePts = rasterizeCubicBezierCells(b.p0, b.c1, b.c2, b.p3);

  ctx.fillStyle = colorHex;
  for (const [bx, by] of basePts) {
    for (const [mx, my] of mirrorCellCoords(bx, by, w, h, state.symmetry)) {
      if (mx >= 0 && my >= 0 && mx < w && my < h) {
        ctx.fillRect(state.panX + mx * cellW, state.panY + my * cellH, Math.max(1, cellW), Math.max(1, cellH));
        if (state.primaryIdx === 0) {
          ctx.strokeStyle = "rgba(37, 99, 235, 0.55)";
          ctx.lineWidth = 1;
          ctx.strokeRect(state.panX + mx * cellW, state.panY + my * cellH, Math.max(1, cellW), Math.max(1, cellH));
        }
      }
    }
  }

  const toScr = (pt) => [state.panX + (pt.x + 0.5) * cellW, state.panY + (pt.y + 0.5) * cellH];
  const [sx0, sy0] = toScr(b.p0);
  const [sc1x, sc1y] = toScr(b.c1);
  const [sc2x, sc2y] = toScr(b.c2);
  const [sx3, sy3] = toScr(b.p3);

  // Tangent handle arms
  ctx.strokeStyle = "rgba(22, 163, 74, 0.85)";
  ctx.lineWidth = 1.4;
  ctx.beginPath();
  ctx.moveTo(sx0, sy0); ctx.lineTo(sc1x, sc1y);
  ctx.moveTo(sx3, sy3); ctx.lineTo(sc2x, sc2y);
  ctx.stroke();

  // Green circular tangent handles
  for (const [hx, hy] of [[sc1x, sc1y], [sc2x, sc2y]]) {
    ctx.fillStyle = "#16a34a";
    if (typeof ctx.arc === "function") {
      ctx.beginPath();
      ctx.arc(hx, hy, 5.5, 0, Math.PI * 2);
      ctx.fill();
      ctx.strokeStyle = "#ffffff";
      ctx.lineWidth = 1.5;
      ctx.stroke();
    } else {
      ctx.fillRect(hx - 4, hy - 4, 8, 8);
    }
  }

  // Blue square anchors
  for (const [ax, ay] of [[sx0, sy0], [sx3, sy3]]) {
    ctx.fillStyle = "#2563eb";
    ctx.fillRect(ax - 5.5, ay - 5.5, 11, 11);
    ctx.strokeStyle = "#ffffff";
    ctx.lineWidth = 1.5;
    ctx.strokeRect(ax - 5.5, ay - 5.5, 11, 11);
  }
}

function hitTestStudioBezier(clientX, clientY) {
  if (!state.bezierCurve || !state.project) return null;
  const rect = $("canvasViewport").getBoundingClientRect();
  const mx = clientX - rect.left, my = clientY - rect.top;
  const { cellW, cellH } = getCanvasCellSize();
  for (const key of ["p0", "p3", "c1", "c2"]) {
    const pt = state.bezierCurve[key];
    const hx = state.panX + (pt.x + 0.5) * cellW;
    const hy = state.panY + (pt.y + 0.5) * cellH;
    if (Math.hypot(mx - hx, my - hy) <= 13) return key;
  }
  return null;
}

function commitStudioBezier() {
  if (!state.bezierCurve || !state.project) return;
  const b = state.bezierCurve;
  state.preStrokeGrid = state.grid.slice();
  const pts = rasterizeCubicBezierCells(b.p0, b.c1, b.c2, b.p3);
  for (const [px, py] of pts) {
    stampBrushAt(px, py, state.primaryIdx);
  }
  state.bezierCurve = null;
  $("studioBezierBar")?.classList.add("hidden");
  renderStudio();
  syncProjectToBackend(true);
  showToast("Applied Bezier Curve cleanly");
}

function cancelStudioBezier() {
  state.bezierCurve = null;
  $("studioBezierBar")?.classList.add("hidden");
  renderStudio();
}

function _floodFillSingleSeed(sx, sy, targetColor, w, h) {
  const oldColor = state.grid[sy * w + sx];
  if (oldColor === targetColor) return 0;
  const locked = new Set(state.project.locked_indices || []);
  if (locked.has(oldColor)) return -1;
  const queue = [sy * w + sx];
  const seen = new Uint8Array(w * h);
  seen[sy * w + sx] = 1;
  let count = 0;
  while (queue.length > 0) {
    const pos = queue.pop();
    state.grid[pos] = targetColor;
    count++;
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
  return count;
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

  for (const [mx, my] of mirrorCellCoords(sx, sy, w, h, state.symmetry)) {
    if (mx >= 0 && mx < w && my >= 0 && my < h) {
      _floodFillSingleSeed(mx, my, targetColor, w, h);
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

const jaalOffCanvas = document.createElement("canvas");
const jaalOffCtx = jaalOffCanvas.getContext("2d");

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
  jaalPanZoom?.resetToFit();
  $("modalJaal").classList.remove("hidden");
  requestAnimationFrame(() => jaalPanZoom?.onVisible());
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

function rebuildJaalBuffer() {
  if (!state.project || !state.jaalPreviewGrid) return;
  const w = state.project.width;
  const h = state.project.height;
  const showOrange = $("chkJaalOrange").checked;
  const palRgb = state.project.palette.map(hexToRgbTuple);

  if (jaalOffCanvas.width !== w || jaalOffCanvas.height !== h) {
    jaalOffCanvas.width = w;
    jaalOffCanvas.height = h;
  }
  const imgData = jaalOffCtx.createImageData(w, h);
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
  jaalOffCtx.putImageData(imgData, 0, 0);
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
  rebuildJaalBuffer();
  jaalPanZoom?.onContentChanged();
}

function renderJaalPreviewCanvas() {
  if (!state.project || !state.jaalPreviewGrid || !jaalPanZoom) return;
  const w = state.project.width;
  const h = state.project.height;
  const tiled = $("chkJaalTile2x2").checked;
  const jc = $("jaalPreviewCanvas");
  const vp = $("jaalPreviewViewport");
  const rect = vp.getBoundingClientRect();
  if (rect.width <= 0 || rect.height <= 0) return;

  const dpr = window.devicePixelRatio || 1;
  const targetW = Math.floor(rect.width * dpr);
  const targetH = Math.floor(rect.height * dpr);
  if (jc.width !== targetW || jc.height !== targetH) {
    jc.width = targetW;
    jc.height = targetH;
  }

  const { zoom, panX, panY } = jaalPanZoom.state;
  const tileW = w * zoom;
  const tileH = h * zoom;
  const totalW = tiled ? tileW * 2 : tileW;
  const totalH = tiled ? tileH * 2 : tileH;

  const ctx = jc.getContext("2d");
  ctx.save();
  ctx.scale(dpr, dpr);
  ctx.fillStyle = "#eae6dc";
  ctx.fillRect(0, 0, rect.width, rect.height);
  ctx.imageSmoothingEnabled = false;

  ctx.shadowColor = "rgba(0,0,0,0.12)";
  ctx.shadowBlur = 12;
  ctx.fillStyle = "#ffffff";
  ctx.fillRect(panX, panY, totalW, totalH);
  ctx.shadowBlur = 0;

  if (tiled) {
    ctx.drawImage(jaalOffCanvas, panX, panY, tileW, tileH);
    ctx.drawImage(jaalOffCanvas, panX + tileW, panY, tileW, tileH);
    ctx.drawImage(jaalOffCanvas, panX, panY + tileH, tileW, tileH);
    ctx.drawImage(jaalOffCanvas, panX + tileW, panY + tileH, tileW, tileH);
    ctx.strokeStyle = "rgba(197, 155, 39, 0.85)";
    ctx.setLineDash([5, 4]);
    ctx.beginPath();
    ctx.moveTo(panX + tileW, panY);
    ctx.lineTo(panX + tileW, panY + totalH);
    ctx.moveTo(panX, panY + tileH);
    ctx.lineTo(panX + totalW, panY + tileH);
    ctx.stroke();
    ctx.setLineDash([]);
  } else {
    ctx.drawImage(jaalOffCanvas, panX, panY, tileW, tileH);
  }

  ctx.strokeStyle = "rgba(15, 81, 50, 0.45)";
  ctx.lineWidth = 1;
  ctx.strokeRect(panX, panY, totalW, totalH);
  ctx.restore();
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
  state.punchPreviewDirty = true;
  state.punchTransferKey = null;
  punchDebounce = setTimeout(refreshPunchCardPreview, 160);
}

const punchOffCanvas = document.createElement("canvas");
const punchOffCtx = punchOffCanvas.getContext("2d");

function enterPunchCardMode(mode = "upload") {
  state.punchSourceMode = mode;
  state.punchGrid = null;
  state.punchDiag = null;
  state.punchPreviewDirty = true;
  state.punchTransferKey = null;
  $("stepBtnPunchCard").disabled = false;
  const src = getPunchSourceAspect();
  if (src.orig) {
    punchOrigPanZoom?.setSrc(src.orig);
  } else if (state.project) {
    rebuildOffscreenBuffer();
    punchOrigPanZoom?.setSrc(offCanvas.toDataURL("image/png"));
  }
  punchPanZoom?.resetToFit();
  punchOrigPanZoom?.resetToFit();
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
    mirror_axis: $("punchMirrorAxis")?.value || "none",
    fill_closed_motifs: dotMode === "silhouette_cuts",
    polish_dotted: Boolean($("chkPunchPolishDotted")?.checked),
    dot_smooth_strength: (parseInt($("rngPunchDotSmooth")?.value || "45", 10)) / 100,
    strip_l_corners: Boolean($("chkPunchStripLCorners")?.checked ?? true),
    dot_connectivity: state.punchDotConnectivity || 8,
    match_cloth_shape: $("chkPunchMatchCloth").checked,
    ink_color: state.punchInkColor,
    loom: getPunchLoom(),
  };
}

function rebuildPunchBuffer() {
  if (!state.punchGrid) return;
  const w = state.punchWidth;
  const h = state.punchHeight;
  const [ir, ig, ib] = hexToRgbTuple(state.punchInkColor);
  if (punchOffCanvas.width !== w || punchOffCanvas.height !== h) {
    punchOffCanvas.width = w;
    punchOffCanvas.height = h;
  }
  const imgData = punchOffCtx.createImageData(w, h);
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
  punchOffCtx.putImageData(imgData, 0, 0);
}

async function refreshPunchCardPreview() {
  const payload = buildPunchPayload();
  if (!payload.upload_id && !payload.project_id) return false;
  const seq = ++state.punchPreviewSeq;
  $("punchDimBadge").textContent = "Tracing & fitting shapes…";
  const task = (async () => {
    try {
      const res = await apiJson("/api/punch-card/preview", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (seq !== state.punchPreviewSeq) return false;
      state.punchWidth = res.width;
      state.punchHeight = res.height;
      state.punchGrid = b64ToUint8(res.grid_b64);
      state.punchDiag = res.diagnostics;
      state.punchPreviewDirty = false;
      const d = res.diagnostics;
      $("punchDimBadge").textContent = `${res.width} × ${res.height} Hooks · ${d.punched_dots.toLocaleString()} Dots (${d.punch_density_pct}%)`;
      $("punchShapeFitReport").textContent = payload.auto_shape_fit
        ? `AI Shape Fit: ${d.gaps_bridged} gaps healed · ${d.shapes_refined} curves smoothed`
        : "AI Shape Fit off (raw traced skeleton).";
      const polishReportEl = $("punchPolishReport");
      if (polishReportEl) {
        if (d.polish_warning) {
          polishReportEl.textContent = `⚠ ${d.polish_warning} (fell back to normal sketch mode)`;
        } else if (d.polish_dotted && d.polish_report) {
          const pr = d.polish_report;
          polishReportEl.textContent =
            `Polished ${pr.original_dots} dots → ${pr.smooth_1px_cells} 1-px cells · ` +
            `2×2: ${pr.blocks_2x2} · Deg>2: ${pr.non_junction_thick_pixels} (stripped ${pr.l_corners_removed}) · Merges: ${pr.strokes_merged}`;
        } else {
          polishReportEl.textContent = "Enable for dotted BMP/PNG designs to strip L-corners & avoid 2-px clumps.";
        }
      }
      rebuildPunchBuffer();
      punchPanZoom?.onContentChanged();
      return true;
    } catch (err) {
      if (seq === state.punchPreviewSeq) {
        $("punchDimBadge").textContent = err.message || "Preview error";
      }
      return false;
    } finally {
      if (state.punchPreviewPromise === task) {
        state.punchPreviewPromise = null;
      }
    }
  })();
  state.punchPreviewPromise = task;
  return task;
}

function renderPunchCardCanvas() {
  if (!state.punchGrid || !punchPanZoom) return;
  const w = state.punchWidth;
  const h = state.punchHeight;
  const canvas = $("punchCardCanvas");
  const scrollWrap = $("punchOutputScroll");
  const rect = scrollWrap.getBoundingClientRect();
  if (rect.width <= 0 || rect.height <= 0) return;

  const dpr = window.devicePixelRatio || 1;
  const targetW = Math.floor(rect.width * dpr);
  const targetH = Math.floor(rect.height * dpr);
  if (canvas.width !== targetW || canvas.height !== targetH) {
    canvas.width = targetW;
    canvas.height = targetH;
  }

  const { zoom, panX, panY } = punchPanZoom.state;
  const drawW = w * zoom;
  const drawH = h * zoom;

  const ctx = canvas.getContext("2d");
  ctx.save();
  ctx.scale(dpr, dpr);
  ctx.fillStyle = "#eae6dc";
  ctx.fillRect(0, 0, rect.width, rect.height);

  ctx.shadowColor = "rgba(0,0,0,0.10)";
  ctx.shadowBlur = 12;
  ctx.fillStyle = "#ffffff";
  ctx.fillRect(panX, panY, drawW, drawH);
  ctx.shadowBlur = 0;

  ctx.imageSmoothingEnabled = false;
  ctx.drawImage(punchOffCanvas, panX, panY, drawW, drawH);

  // Optional punch-card cell & 10-thread graph grid overlay when zoomed in
  if ($("chkPunchGridLines").checked) {
    const startX = Math.max(0, Math.floor(-panX / zoom));
    const endX = Math.min(w, Math.ceil((rect.width - panX) / zoom));
    const startY = Math.max(0, Math.floor(-panY / zoom));
    const endY = Math.min(h, Math.ceil((rect.height - panY) / zoom));

    if (zoom >= 4) {
      ctx.beginPath();
      ctx.strokeStyle = "rgba(15, 81, 50, 0.14)";
      ctx.lineWidth = 0.7;
      for (let x = startX; x <= endX; x++) {
        const sx = panX + x * zoom;
        ctx.moveTo(sx, panY + startY * zoom);
        ctx.lineTo(sx, panY + endY * zoom);
      }
      for (let y = startY; y <= endY; y++) {
        const sy = panY + y * zoom;
        ctx.moveTo(panX + startX * zoom, sy);
        ctx.lineTo(panX + endX * zoom, sy);
      }
      ctx.stroke();
    }
    if (zoom >= 2.5) {
      ctx.beginPath();
      ctx.strokeStyle = "rgba(15, 81, 50, 0.28)";
      ctx.lineWidth = 1.0;
      for (let x = Math.ceil(startX / 10) * 10; x <= endX; x += 10) {
        const sx = panX + x * zoom;
        ctx.moveTo(sx, panY + startY * zoom);
        ctx.lineTo(sx, panY + endY * zoom);
      }
      for (let y = Math.ceil(startY / 10) * 10; y <= endY; y += 10) {
        const sy = panY + y * zoom;
        ctx.moveTo(panX + startX * zoom, sy);
        ctx.lineTo(panX + endX * zoom, sy);
      }
      ctx.stroke();
    }
  }

  ctx.strokeStyle = "rgba(15, 81, 50, 0.45)";
  ctx.lineWidth = 1;
  ctx.strokeRect(panX, panY, drawW, drawH);
  ctx.restore();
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

async function openPunchInOnePxCAD() {
  const payload = buildPunchPayload();
  if (!payload.upload_id && !payload.project_id) {
    showToast("Upload or load a design first.");
    return false;
  }
  const btn = $("btnPunchOpenOnePx");
  const origLabel = btn ? btn.textContent : "";
  if (btn) {
    btn.disabled = true;
    btn.textContent = "Opening in CAD 1/2/3-Px & Hooks…";
  }
  try {
    clearTimeout(punchDebounce);
    if (state.punchPreviewPromise) {
      await state.punchPreviewPromise;
    }
    if (!state.punchGrid || state.punchPreviewDirty) {
      await refreshPunchCardPreview();
    }
    if (!state.punchGrid) {
      showToast("Could not build Punch Card grid for this image.");
      return false;
    }
    const u8b64 = uint8ToB64(state.punchGrid);
    const data = await apiJson("/api/onepx/from-grid", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        width: state.punchWidth,
        height: state.punchHeight,
        grid_b64: u8b64,
        name: `${state.uploadInfo?.filename?.replace(/\.[^.]+$/, "") || "SingleLine"}_1Px`,
        mirror_mode: payload.mirror_axis && payload.mirror_axis !== "none" ? payload.mirror_axis : "none",
        calibration: {
          epi: payload.loom?.epi || 100,
          ppi: payload.loom?.ppi || 100,
          total_hooks: Math.max(400, state.punchWidth),
        },
      }),
    });
    state.punchTransferKey = `${state.punchSourceMode}:${payload.upload_id || payload.project_id}`;
    window.DotlineOnePx?.init?.();
    window.DotlineOnePx?.applyProjectResponse?.(data, false);
    setStep("onepx");
    window.DotlineOnePx?.fit?.();
    requestAnimationFrame(() => window.DotlineOnePx?.fit?.());
    showToast("Single-Line design loaded in CAD 1/2/3-Px & Hooks!");
    return true;
  } catch (err) {
    state.punchTransferKey = null;
    showToast(`Failed to open in CAD 1/2/3-Px & Hooks: ${err.message || err}`);
    return false;
  } finally {
    if (btn) {
      btn.disabled = false;
      if (origLabel) btn.textContent = origLabel;
    }
  }
}

/* ==================== EXPORT MODAL & DOWNLOAD ==================== */
async function refreshExportPreview() {
  if (!state.project) return;
  const pid = state.project.project_id;
  const seq = ++state.exportFetchSeq;
  const trueDensity = $("chkExportTrueDensity").checked;
  const weaveTexture = $("chkExportWeaveTex").checked;
  const c = state.project.cloth;
  $("exportPreviewMeta").textContent = "Rendering export preview…";
  await syncProjectToBackend(false);
  const res = await apiJson(`/api/project/${pid}/cloth-preview`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ true_density: trueDensity, weave_texture: weaveTexture }),
  });
  if (seq !== state.exportFetchSeq || $("modalExport").classList.contains("hidden")) return;
  exportPanZoom?.setSrc(res.preview_b64);
  $("exportPreviewMeta").textContent = `${c.ends}×${c.picks} cells · ${trueDensity ? `${c.epi}×${c.ppi} True Cloth` : "1:1 Grid"} · ${weaveTexture ? "Silk Weave" : "Flat Crisp"}`;
}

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

  rebuildOffscreenBuffer();
  exportPanZoom?.resetToFit();
  exportPanZoom?.setSrc(offCanvas.toDataURL("image/png"));
  $("modalExport").classList.remove("hidden");
  requestAnimationFrame(() => exportPanZoom?.onVisible());
  refreshExportPreview();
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

function getActiveZoomTarget() {
  if (!$("modalExport").classList.contains("hidden")) {
    return {
      zoomIn: () => exportPanZoom?.zoomBy(1.25),
      zoomOut: () => exportPanZoom?.zoomBy(0.8),
      fit: () => exportPanZoom?.fit(),
    };
  }
  if (!$("modalJaal").classList.contains("hidden")) {
    return {
      zoomIn: () => jaalPanZoom?.zoomBy(1.25),
      zoomOut: () => jaalPanZoom?.zoomBy(0.8),
      fit: () => jaalPanZoom?.fit(),
    };
  }
  if ($("viewSetup").classList.contains("active")) {
    return {
      zoomIn: () => setupPanZoom?.zoomBy(1.25),
      zoomOut: () => setupPanZoom?.zoomBy(0.8),
      fit: () => setupPanZoom?.fit(),
    };
  }
  if ($("viewPunchCard").classList.contains("active")) {
    return {
      zoomIn: () => punchPanZoom?.zoomBy(1.25),
      zoomOut: () => punchPanZoom?.zoomBy(0.8),
      fit: () => punchPanZoom?.fitWithPeer(),
    };
  }
  if ($("viewOnePx").classList.contains("active") && window.DotlineOnePx) {
    return {
      zoomIn: () => window.DotlineOnePx.zoomIn(),
      zoomOut: () => window.DotlineOnePx.zoomOut(),
      fit: () => window.DotlineOnePx.fit(),
    };
  }
  if ($("viewStudio").classList.contains("active")) {
    return {
      zoomIn: () => zoomStudioAroundCenter(state.zoom * 1.25),
      zoomOut: () => zoomStudioAroundCenter(state.zoom * 0.8),
      fit: () => {
        fitCanvasToViewport();
        renderStudio();
      },
    };
  }
  return null;
}

function bindEvents() {
  window.addEventListener("resize", () => {
    if ($("viewSetup").classList.contains("active")) setupPanZoom?.onVisible();
    if ($("viewPunchCard").classList.contains("active")) {
      punchPanZoom?.onVisible();
      if (state.punchViewTab === "compare") punchOrigPanZoom?.onVisible();
    }
    if ($("viewOnePx").classList.contains("active") && window.DotlineOnePx) {
      window.DotlineOnePx.render();
    }
  if ($("viewStudio").classList.contains("active")) {
      resizeCanvasViewport();
      renderStudio();
    }
    if (!$("modalJaal").classList.contains("hidden")) jaalPanZoom?.onVisible();
    if (!$("modalExport").classList.contains("hidden")) exportPanZoom?.onVisible();
  });

  $("btnHomeBrand").addEventListener("click", () => setStep("upload"));
  $("stepBtnUpload").addEventListener("click", () => setStep("upload"));
  $("stepBtnSetup").addEventListener("click", () => !($("stepBtnSetup").disabled) && setStep("setup"));
  $("stepBtnPunchCard").addEventListener("click", () => !($("stepBtnPunchCard").disabled) && setStep("punchcard"));
  $("stepBtnStudio").addEventListener("click", () => !($("stepBtnStudio").disabled) && setStep("studio"));
  $("stepBtnOnePx").addEventListener("click", async () => {
    if ($("viewPunchCard").classList.contains("active") && (state.uploadId || state.project)) {
      const srcKey = `${state.punchSourceMode}:${state.uploadId || state.project?.project_id}`;
      if (state.punchTransferKey !== srcKey) {
        await openPunchInOnePxCAD();
        return;
      }
    }
    setStep("onepx");
  });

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
    requestAnimationFrame(() => {
      punchPanZoom?.onVisible();
      if (state.punchViewTab === "compare") punchOrigPanZoom?.onVisible();
    });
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
  $("chkPunchPolishDotted")?.addEventListener("change", schedulePunchPreview);
  $("chkPunchStripLCorners")?.addEventListener("change", schedulePunchPreview);
  $("rngPunchDotSmooth")?.addEventListener("input", (e) => {
    if ($("valPunchDotSmooth")) $("valPunchDotSmooth").textContent = `${e.target.value}%`;
    schedulePunchPreview();
  });
  $("punchDotConnGroup")?.addEventListener("click", (e) => {
    const b = e.target.closest(".seg-btn");
    if (!b) return;
    state.punchDotConnectivity = parseInt(b.dataset.pconn || "8", 10) === 4 ? 4 : 8;
    setActiveSegmented($("punchDotConnGroup"), "pconn", String(state.punchDotConnectivity));
    schedulePunchPreview();
  });
  $("btnPunchPolishDotted")?.addEventListener("click", () => {
    if ($("chkPunchPolishDotted")) $("chkPunchPolishDotted").checked = true;
    const contRadio = document.querySelector('input[name="punchDotMode"][value="continuous"]');
    if (contRadio) {
      contRadio.checked = true;
      document.querySelectorAll('input[name="punchDotMode"]').forEach((r) => {
        r.closest(".method-card")?.classList.toggle("active", r.checked);
      });
    }
    refreshPunchCardPreview();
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
    rebuildPunchBuffer();
    renderPunchCardCanvas();
  });
  $("btnPunchExport1Bit").addEventListener("click", () => convertAndExportPunchCard("bmp_1bit", false));
  document.querySelectorAll("button[data-pfmt]").forEach((b) => {
    b.addEventListener("click", () => convertAndExportPunchCard(b.dataset.pfmt, false));
  });
  $("punchMirrorAxis")?.addEventListener("change", schedulePunchPreview);
  $("btnPunchOpenOnePx")?.addEventListener("click", openPunchInOnePxCAD);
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
    updateCanvasCursor();
    fitCanvasToViewport();
    renderStudio();
    if (state.viewMode === "cloth" && state.project) {
      await fetchClothPreviewForStudio();
    }
  });

  $("btnToggleRepeat").addEventListener("click", () => {
    state.repeat2x2 = !state.repeat2x2;
    $("btnToggleRepeat").classList.toggle("active", state.repeat2x2);
    renderStudio();
  });

  $("btnOpenExport").addEventListener("click", openExportModal);
  $("chkExportTrueDensity").addEventListener("change", refreshExportPreview);
  $("chkExportWeaveTex").addEventListener("change", refreshExportPreview);

  // Tool Dock
  $("toolDock").querySelectorAll(".tool-btn[data-tool]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.tool = btn.dataset.tool;
      $("toolDock").querySelectorAll(".tool-btn[data-tool]").forEach((b) => b.classList.toggle("active", b === btn));
      updateCanvasCursor();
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
    if (!state.project) return;
    state.lastStrokeRaw = null;
    if (e.button === 1 || state.tool === "pan" || state.spaceDown || state.viewMode === "cloth") {
      state.isPanning = true;
      state.panStart = { x: e.clientX - state.panX, y: e.clientY - state.panY };
      vp.classList.add("is-panning");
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

    if (state.tool === "bezier") {
      const hit = hitTestStudioBezier(e.clientX, e.clientY);
      if (hit && state.bezierCurve) {
        state.bezierCurve.activeHandle = hit;
      } else {
        if (state.bezierCurve) commitStudioBezier();
        state.bezierCurve = {
          p0: { x: cell.x, y: cell.y },
          c1: { x: cell.x, y: cell.y },
          c2: { x: cell.x, y: cell.y },
          p3: { x: cell.x, y: cell.y },
          activeHandle: "creating",
        };
        $("studioBezierBar")?.classList.remove("hidden");
      }
      renderStudio();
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
      if (state.bezierCurve && state.bezierCurve.activeHandle) {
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
        renderStudio();
        return;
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
      vp.classList.remove("is-panning");
    }
    if (state.bezierCurve && state.bezierCurve.activeHandle) {
      state.bezierCurve.activeHandle = null;
      renderStudio();
    }
    if (state.isDrawing) {
      state.isDrawing = false;
      clearTimeout(state.snapTimer);
      syncProjectToBackend(true);
    }
  });

  vp.addEventListener("wheel", (e) => {
    e.preventDefault();
    const factor = computeWheelZoomFactor(e);
    if (factor === 1) return;
    const rect = vp.getBoundingClientRect();
    const mx = e.clientX - rect.left;
    const my = e.clientY - rect.top;
    const newZoom = Math.max(0.05, Math.min(48, state.zoom * factor));
    const ratio = newZoom / state.zoom;
    state.panX = mx - (mx - state.panX) * ratio;
    state.panY = my - (my - state.panY) * ratio;
    state.zoom = newZoom;
    updateStatusBar();
    renderStudio();
  }, { passive: false });

  // Zoom Buttons
  $("btnZoomIn").addEventListener("click", () => zoomStudioAroundCenter(state.zoom * 1.25));
  $("btnZoomOut").addEventListener("click", () => zoomStudioAroundCenter(state.zoom * 0.8));
  $("statusZoom").addEventListener("click", () => zoomStudioAroundCenter(1.0));
  $("btnZoomFit").addEventListener("click", () => { fitCanvasToViewport(); renderStudio(); });
  $("chkShowGrid").addEventListener("change", (e) => { state.showGrid = e.target.checked; renderStudio(); });

  // Keyboard shortcuts
  window.addEventListener("keydown", (e) => {
    state.shiftDown = e.shiftKey;
    if (state.isDrawing && state.snappedSpec) {
      rasterizeSnappedSpec(state.snappedSpec, state.primaryIdx);
      renderStudio();
    }
    const isTextInput = e.target.matches("input[type='text'], input[type='number'], input:not([type]), select, textarea");
    if ((e.metaKey || e.ctrlKey) && !isTextInput) {
      if (e.key === "=" || e.key === "+") {
        const zt = getActiveZoomTarget();
        if (zt) { e.preventDefault(); zt.zoomIn(); return; }
      } else if (e.key === "-" || e.key === "_") {
        const zt = getActiveZoomTarget();
        if (zt) { e.preventDefault(); zt.zoomOut(); return; }
      } else if (e.key === "0") {
        const zt = getActiveZoomTarget();
        if (zt) { e.preventDefault(); zt.fit(); return; }
      }
    }
    if (e.target.matches("input, select, textarea")) return;
    if (e.key === "=" || e.key === "+") {
      const zt = getActiveZoomTarget();
      if (zt) { e.preventDefault(); zt.zoomIn(); return; }
    } else if (e.key === "-") {
      const zt = getActiveZoomTarget();
      if (zt) { e.preventDefault(); zt.zoomOut(); return; }
    } else if (e.key === "0") {
      const zt = getActiveZoomTarget();
      if (zt) { e.preventDefault(); zt.fit(); return; }
    }
    if (!$("viewStudio").classList.contains("active")) return;
    if (e.code === "Space") {
      state.spaceDown = true;
      updateCanvasCursor();
    }
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "z") {
      e.preventDefault();
      if (e.shiftKey) $("btnRedo").click();
      else $("btnUndo").click();
      return;
    }
    const keyTool = { b: "pencil", e: "eraser", f: "fill", q: "replace", u: "bezier", i: "eyedropper", h: "pan" };
    const k = e.key.toLowerCase();
    if (e.key === "Enter" && state.bezierCurve) {
      e.preventDefault();
      commitStudioBezier();
      return;
    }
    if (e.key === "Escape" && state.bezierCurve) {
      e.preventDefault();
      cancelStudioBezier();
      return;
    }
    if (keyTool[k]) {
      const btn = $("toolDock").querySelector(`.tool-btn[data-tool="${keyTool[k]}"]`);
      if (btn) btn.click();
    } else if (k === "m") {
      $("btnSymmetryMode").click();
    }
  });
  window.addEventListener("keyup", (e) => {
    state.shiftDown = e.shiftKey;
    if (e.code === "Space") {
      state.spaceDown = false;
      updateCanvasCursor();
    }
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
  $("btnStudioSilhouetteCuts")?.addEventListener("click", () =>
    runOptimizer("silhouette-cuts", { fill_index: state.primaryIdx || 1, cut_width: 1 }, "Converted enclosed 1-px outlines into Motif Fills + 1-Px Ground Cuts!")
  );
  $("btnStudioBezierCommit")?.addEventListener("click", commitStudioBezier);
  $("btnStudioBezierCancel")?.addEventListener("click", cancelStudioBezier);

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
  $("chkJaalOrange").addEventListener("change", () => {
    rebuildJaalBuffer();
    renderJaalPreviewCanvas();
  });
  $("chkJaalTile2x2").addEventListener("change", () => jaalPanZoom?.onContentChanged());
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
