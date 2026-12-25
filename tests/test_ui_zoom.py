"""UI regression tests verifying Zoom In / Zoom Out / Fit controls across all views."""

from __future__ import annotations

import pathlib
import re
import shutil
import subprocess
import unittest

from dotline.server import create_app

UI_DIR = pathlib.Path(__file__).resolve().parent.parent / "dotline" / "ui"
JSC_PATH = "/System/Library/Frameworks/JavaScriptCore.framework/Versions/Current/Helpers/jsc"


class TestUIZoomControls(unittest.TestCase):
    def setUp(self):
        self.app = create_app()
        self.client = self.app.test_client()

    def test_all_views_have_zoom_in_out_and_fit_controls(self):
        res = self.client.get("/")
        self.assertEqual(res.status_code, 200)
        html = res.get_data(as_text=True)

        required_ids = [
            # Loom Setup
            "setupCanvasWrap", "setupZoomControls", "btnSetupZoomOut", "setupZoomVal", "btnSetupZoomIn", "btnSetupZoomFit",
            # Single-Line Punch Card
            "punchOrigViewport", "punchOutputScroll", "punchZoomControls", "btnPunchZoomOut", "punchZoomVal", "btnPunchZoomIn", "btnPunchZoomFit",
            # Studio & Export
            "canvasViewport", "btnZoomOut", "statusZoom", "btnZoomIn", "btnZoomFit",
            # Jaal Modal
            "jaalPreviewViewport", "jaalZoomControls", "btnJaalZoomOut", "jaalZoomVal", "btnJaalZoomIn", "btnJaalZoomFit",
            # Export Modal
            "exportPreviewViewport", "exportZoomControls", "btnExportZoomOut", "exportZoomVal", "btnExportZoomIn", "btnExportZoomFit",
        ]
        for dom_id in required_ids:
            self.assertIn(f'id="{dom_id}"', html, f"Missing control id={dom_id}")

    def test_all_js_dom_references_exist_in_html(self):
        html = (UI_DIR / "index.html").read_text(encoding="utf-8")
        js = (UI_DIR / "app.js").read_text(encoding="utf-8")
        html_ids = set(re.findall(r'id="([^"]+)"', html))
        js_ids = set(re.findall(r'\$\("([^"]+)"\)', js))
        missing = sorted(js_ids - html_ids)
        self.assertEqual(missing, [], f"app.js references missing HTML IDs: {missing}")

    @unittest.skipUnless(shutil.which(JSC_PATH), "JavaScriptCore jsc binary not available")
    def test_js_pan_zoom_controllers_across_all_views(self):
        js = (UI_DIR / "app.js").read_text(encoding="utf-8").replace(
            'window.addEventListener("DOMContentLoaded", init);', ""
        )
        harness = r"""
const elements = {};
function makeClassList() {
  const set = new Set();
  return {
    add: (...cls) => cls.forEach(c => set.add(c)),
    remove: (...cls) => cls.forEach(c => set.delete(c)),
    toggle: (c, force) => {
      if (force === undefined) {
        if (set.has(c)) { set.delete(c); return false; }
        set.add(c); return true;
      }
      if (force) set.add(c); else set.delete(c);
      return !!force;
    },
    contains: (c) => set.has(c),
  };
}
function makeCtx() {
  return {
    save() {}, restore() {}, scale() {}, fillRect() {}, clearRect() {},
    drawImage() {}, beginPath() {}, moveTo() {}, lineTo() {}, stroke() {},
    strokeRect() {}, setLineDash() {}, fillText() {},
    createImageData: (w, h) => ({ data: new Uint8ClampedArray(w * h * 4) }),
    putImageData() {},
    fillStyle: "", strokeStyle: "", lineWidth: 1, font: "", shadowColor: "", shadowBlur: 0, globalAlpha: 1,
    imageSmoothingEnabled: true,
  };
}
function makeEl(id, tag = "div") {
  const listeners = {};
  const el = {
    id, tagName: tag.toUpperCase(),
    value: "", checked: true, disabled: false, innerHTML: "", textContent: "",
    naturalWidth: 0, naturalHeight: 0, complete: true,
    width: 300, height: 200, style: {}, dataset: {}, _src: "",
    get src() { return this._src; },
    set src(v) {
      this._src = v;
      if (tag === "img") {
        this.naturalWidth = 400;
        this.naturalHeight = 300;
        this.complete = true;
        this.dispatch("load", {});
      }
    },
    getAttribute(k) { return k === "src" ? this._src : null; },
    classList: makeClassList(),
    addEventListener(type, fn) { (listeners[type] ||= []).push(fn); },
    dispatch(type, ev = {}) {
      ev.target = ev.target || el;
      ev.preventDefault = ev.preventDefault || (() => {});
      ev.closest = ev.closest || (() => null);
      for (const fn of (listeners[type] || [])) fn(ev);
    },
    click() { this.dispatch("click", {}); },
    querySelectorAll() { return []; },
    querySelector() { return null; },
    getBoundingClientRect() { return { left: 0, top: 0, width: 800, height: 600 }; },
    getContext() { return makeCtx(); },
    toDataURL() { return "data:image/png;base64,AA=="; },
    matches() { return false; },
    focus() {}, remove() {},
  };
  if (["modalJaal", "modalExport", "modalResize", "punchOrigWrap"].includes(id)) {
    el.classList.add("hidden");
  }
  return el;
}
const windowListeners = {};
globalThis.window = {
  devicePixelRatio: 1,
  addEventListener(type, fn) { (windowListeners[type] ||= []).push(fn); },
  dispatch(type, ev = {}) { for (const fn of (windowListeners[type] || [])) fn(ev); },
};
globalThis.document = {
  getElementById(id) {
    if (!elements[id]) {
      const tag = id.endsWith("Img") ? "img" : id.endsWith("Canvas") || id === "rulerTop" || id === "rulerLeft" ? "canvas" : "div";
      elements[id] = makeEl(id, tag);
    }
    return elements[id];
  },
  createElement(tag) { return makeEl("anon_" + tag, tag); },
  querySelectorAll() { return []; },
  querySelector() { return null; },
  body: makeEl("body"),
};
globalThis.requestAnimationFrame = (fn) => fn();
globalThis.setTimeout = () => 1;
globalThis.clearTimeout = () => {};
globalThis.atob = (b) => b === "PUNCH" ? "\x01".repeat(600 * 300) : "\x00\x01".repeat(100 * 100);
globalThis.btoa = () => "AA==";
globalThis.URL = { createObjectURL: () => "blob:1", revokeObjectURL() {} };
globalThis.fetch = async (url) => ({
  ok: true,
  json: async () => {
    if (url === "/api/health") return { presets: [{id:"kanjivaram_body", name:"Kanjivaram", epi:192, ppi:60, cloth_width_in:7}], palettes: [], formats: [{id:"bmp_8bit", extension:".bmp", label:"BMP", description:"d", recommended:true}] };
    if (url === "/api/samples") return { samples: [] };
    if (url.includes("/extract-preview")) return { drawing_b64: "data:image/png;base64,DRAW2", brocade_b64: "data:image/png;base64,BROC2", cloth: { ends: 400, picks: 300, cloth_width_in: 2, cloth_height_in: 5, recommended_hooks: 400, epi: 192, ppi: 60, aspect_stretch_pct: 220 } };
    if (url.includes("/cloth-preview")) return { preview_b64: "data:image/png;base64,CLOTH" };
    if (url.includes("/punch-card/preview")) return { width: 600, height: 300, grid_b64: "PUNCH", diagnostics: { punched_dots: 200, punch_density_pct: 1.1, gaps_bridged: 1, shapes_refined: 2 } };
    if (url.includes("/jaal/motifs")) return { motifs: [] };
    if (url.includes("/jaal/preview")) return { grid_b64: "JAAL", new_copies_mask_b64: "JAAL", copies_placed: 1, free_ground_before_pct: 80, free_ground_after_pct: 40, elapsed_ms: 5 };
    return { project: { project_id: "p1", name: "Test", width: 200, height: 100, grid_b64: "JAAL", palette: ["#FFF", "#DF2424"], locked_indices: [], loom: { epi: 192, ppi: 60, cloth_width_in: 1 }, cloth: { ends: 200, picks: 100, recommended_hooks: 400, cloth_width_in: 1.0, cloth_height_in: 1.6, cloth_width_cm: 2.5, cloth_height_cm: 4.0, epi: 192, ppi: 60 } } };
  },
});
"""
        runner = r"""
const flush = async () => { for (let i = 0; i < 6; i++) await Promise.resolve(); };
(async () => {
  await init();

  handleUploadResponse({
    mode: "setup", upload_id: "u1", name: "Sample", width: 400, height: 300,
    detected_source_kind: "saree_photo", original_b64: "data:image/png;base64,ORIG",
    drawing_b64: "data:image/png;base64,DRAW", brocade_b64: "data:image/png;base64,BROC"
  });
  await flush();
  const fitText = $("setupZoomVal").textContent;
  $("btnSetupZoomIn").click();
  const inText = $("setupZoomVal").textContent;
  $("btnSetupZoomOut").click();
  const outText = $("setupZoomVal").textContent;
  if (parseInt(inText) <= parseInt(fitText) || parseInt(outText) >= parseInt(inText)) throw new Error("Setup zoom failed");
  $("btnSetupZoomFit").click();
  if ($("setupZoomVal").textContent !== fitText) throw new Error("Setup fit failed");

  enterPunchCardMode("upload");
  await flush();
  const pFit = punchPanZoom.state.zoom;
  $("btnPunchZoomIn").click();
  const pIn = punchPanZoom.state.zoom;
  $("btnPunchZoomOut").click();
  const pOut = punchPanZoom.state.zoom;
  state.punchViewTab = "compare";
  $("punchOrigWrap").classList.remove("hidden");
  const origBefore = punchOrigPanZoom.state.zoom;
  $("btnPunchZoomIn").click();
  if (pIn <= pFit || pOut >= pIn || punchOrigPanZoom.state.zoom <= origBefore) throw new Error("Punch zoom failed");

  loadProject({
    project_id: "p1", name: "Test", width: 200, height: 100, grid_b64: "JAAL",
    palette: ["#FFF", "#DF2424"], locked_indices: [],
    loom: { epi: 192, ppi: 60, cloth_width_in: 1 },
    cloth: { ends: 200, picks: 100, recommended_hooks: 400, cloth_width_in: 1.0, cloth_height_in: 1.6, cloth_width_cm: 2.5, cloth_height_cm: 4.0, epi: 192, ppi: 60 }
  });
  setStep("studio");
  const sFit = state.zoom;
  $("btnZoomIn").click();
  const sIn = state.zoom;
  $("btnZoomOut").click();
  if (sIn <= sFit || state.zoom >= sIn) throw new Error("Studio zoom failed");
  state.viewMode = "cloth";
  await fetchClothPreviewForStudio();
  await flush();
  $("canvasViewport").dispatch("mousedown", { button: 0, clientX: 100, clientY: 100 });
  if (!state.isPanning) throw new Error("Cloth Look drag pan failed");
  window.dispatch("mouseup", {});

  await openJaalModal();
  await flush();
  const jFit = jaalPanZoom.state.zoom;
  $("btnJaalZoomIn").click();
  const jIn = jaalPanZoom.state.zoom;
  $("btnJaalZoomOut").click();
  if (jIn <= jFit || jaalPanZoom.state.zoom >= jIn) throw new Error("Jaal zoom failed");
  $("modalJaal").classList.add("hidden");

  openExportModal();
  await flush();
  const eFit = exportPanZoom.state.zoom;
  $("btnExportZoomIn").click();
  const eIn = exportPanZoom.state.zoom;
  $("btnExportZoomOut").click();
  if (eIn <= eFit || exportPanZoom.state.zoom >= eIn) throw new Error("Export zoom failed");

  print("JS_ALL_OK");
})().catch(e => { print("FAIL:", e, e.stack); quit(1); });
"""
        proc = subprocess.run([JSC_PATH, "-e", harness + "\n" + js + "\n" + runner], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("JS_ALL_OK", proc.stdout)


if __name__ == "__main__":
    unittest.main()
