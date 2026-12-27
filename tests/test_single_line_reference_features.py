"""Automated tests for features derived from reference video (Mirror Symmetry, Silhouette + 1-Px Cuts, Mirrored Bezier Curves & Multi-Region Fills)."""

from __future__ import annotations

import base64
import io
import pathlib
import subprocess
import unittest

import cv2
import numpy as np
from PIL import Image

from dotline.engine.punch_card import (
    convert_outline_to_silhouette_cuts,
    enforce_mirror_symmetry,
    extract_single_line_punch_card,
)
from dotline.onepx.editing import apply_manual_tool_action
from dotline.server.app import create_app

JSC_BIN = pathlib.Path("/System/Library/Frameworks/JavaScriptCore.framework/Versions/Current/Helpers/jsc")
APP_JS = pathlib.Path("/Users/ramana/.gemini/antigravity/scratch/dotline/dotline/ui/app.js")
ONEPX_JS = pathlib.Path("/Users/ramana/.gemini/antigravity/scratch/dotline/dotline/ui/onepx/onepx.js")


def _encode_png(arr: np.ndarray) -> bytes:
    buf = io.BytesIO()
    Image.fromarray(arr).save(buf, format="PNG")
    return buf.getvalue()


class TestSingleLineReferenceFeatures(unittest.TestCase):
    def setUp(self) -> None:
        self.app = create_app()
        self.client = self.app.test_client()

    def test_mirror_symmetry_and_silhouette_cuts_engine(self) -> None:
        # 61x61 lotus-like two-petal sketch with left half only -> enforce_mirror_symmetry completes right half
        h, w = 61, 61
        half_u8 = np.zeros((h, w), dtype=np.uint8)
        # Left petal (enclosed diamond sharing central stem at x=30)
        cv2.polylines(
            half_u8,
            [np.array([[30, 10], [10, 28], [16, 48], [30, 48]], dtype=np.int32)],
            isClosed=True,
            color=1,
            thickness=1,
        )
        sym = enforce_mirror_symmetry(half_u8 > 0, axis="h")
        self.assertTrue(np.array_equal(sym, np.fliplr(sym)))
        self.assertTrue(np.any(sym[:, 10:25]))
        self.assertTrue(np.any(sym[:, 36:51]))

        # Fill closed petals solidly while turning the 1-px separator outlines back to Ground 0
        cuts = convert_outline_to_silhouette_cuts(sym, fill_val=1, cut_width=1)
        self.assertEqual(cuts.shape, (h, w))
        self.assertEqual(int(cuts[0, 0]), 0)      # exterior ground
        self.assertEqual(int(cuts[30, 20]), 1)     # left enclosed petal interior filled
        self.assertEqual(int(cuts[30, 40]), 1)     # right enclosed petal interior filled
        self.assertEqual(int(cuts[28, 30]), 0)     # 1-px center separator cut stays Ground 0!

    def test_punch_card_preview_mirror_silhouette_and_handoff_to_onepx(self) -> None:
        h, w = 96, 96
        img = np.full((h, w, 3), 255, dtype=np.uint8)
        # Two crisp symmetric lotus petals drawn as dark rings touching center spine
        cv2.ellipse(img, (32, 48), (15, 26), 0, 0, 360, (15, 15, 15), 2)
        cv2.ellipse(img, (63, 48), (15, 26), 0, 0, 360, (15, 15, 15), 2)

        grid, diag = extract_single_line_punch_card(
            img,
            target_width=w,
            target_height=h,
            dot_mode="silhouette_cuts",
            mirror_axis="h",
            auto_shape_fit=True,
        )
        self.assertEqual(grid.shape, (h, w))
        self.assertTrue(diag["fill_closed_motifs"])
        self.assertEqual(diag["mirror_axis"], "h")
        self.assertEqual(int(grid[48, 32]), 1)
        self.assertEqual(int(grid[48, 63]), 1)
        self.assertEqual(int(grid[5, 5]), 0)

        # End-to-end API upload -> punch-card preview -> direct handoff to 1-Px CAD Studio
        up = self.client.post(
            "/api/upload",
            data={"file": (io.BytesIO(_encode_png(img)), "lotus.png")},
            content_type="multipart/form-data",
        )
        self.assertEqual(up.status_code, 200)
        uid = up.get_json()["upload_id"]

        pc = self.client.post(
            "/api/punch-card/preview",
            json={
                "upload_id": uid,
                "target_width": w,
                "target_height": h,
                "dot_mode": "silhouette_cuts",
                "mirror_axis": "h",
                "fill_closed_motifs": True,
            },
        )
        self.assertEqual(pc.status_code, 200)
        pc_data = pc.get_json()
        self.assertEqual((pc_data["width"], pc_data["height"]), (w, h))

        onepx = self.client.post(
            "/api/onepx/from-grid",
            json={
                "width": pc_data["width"],
                "height": pc_data["height"],
                "grid_b64": pc_data["grid_b64"],
                "name": "Lotus_SingleLine",
                "mirror_mode": "h",
            },
        )
        self.assertEqual(onepx.status_code, 200)
        op_data = onepx.get_json()
        self.assertEqual((op_data["project"]["ends"], op_data["project"]["picks"]), (w, h))
        self.assertEqual(op_data["project"]["calibration"]["mirror_mode"], "h")

    def test_onepx_editing_mirrored_bezier_cut_and_mirrored_flood_fill(self) -> None:
        h, w = 41, 41
        new_res = self.client.post(
            "/api/onepx/new",
            json={"name": "Lotus_Edit", "calibration": {"target_ends": w, "target_picks": h, "mirror_mode": "h"}},
        )
        self.assertEqual(new_res.status_code, 200)
        pid = new_res.get_json()["project"]["project_id"]

        # Start with two symmetrical filled boxes built via silhouette_cuts
        g = np.zeros((h, w), dtype=np.uint8)
        g[8:33, 6:19] = 1
        g[8:33, 22:35] = 1
        r_sync = self.client.post(
            f"/api/onepx/project/{pid}/edit",
            json={"grid_b64": base64.b64encode(g.tobytes()).decode("ascii")},
        )
        self.assertEqual(r_sync.status_code, 200)

        # Carve a edge-to-edge symmetrical 1-px WHITE Bezier separator curve (`value=0`, `mirror_mode="h"`)
        bez_cut = self.client.post(
            f"/api/onepx/project/{pid}/edit",
            json={
                "action": {
                    "tool": "bezier",
                    "x0": 6, "y0": 12,
                    "cx1": 10, "cy1": 10,
                    "cx2": 14, "cy2": 22,
                    "x1": 18, "y1": 28,
                    "value": 0,
                    "mirror_mode": "h",
                },
                "push_undo": True,
            },
        )
        self.assertEqual(bez_cut.status_code, 200)
        grid_after_cut = np.frombuffer(base64.b64decode(bez_cut.get_json()["grid_b64"]), dtype=np.uint8).reshape((h, w))
        self.assertEqual(int(grid_after_cut[12, 6]), 0)
        self.assertEqual(int(grid_after_cut[12, w - 1 - 6]), 0)
        self.assertEqual(int(grid_after_cut[28, 18]), 0)
        self.assertEqual(int(grid_after_cut[28, w - 1 - 18]), 0)
        self.assertTrue(np.array_equal(grid_after_cut, np.fliplr(grid_after_cut)))

        # Flood-fill clear top-right half inside cut petal with mirror_mode="h" -> clears BOTH sides symmetrically
        fill_res = self.client.post(
            f"/api/onepx/project/{pid}/edit",
            json={
                "action": {
                    "tool": "fill",
                    "x": 16,
                    "y": 9,
                    "value": 0,
                    "cad_fill_mode": "4-way",
                    "mirror_mode": "h",
                },
                "push_undo": True,
            },
        )
        self.assertEqual(fill_res.status_code, 200)
        grid_after_fill = np.frombuffer(base64.b64decode(fill_res.get_json()["grid_b64"]), dtype=np.uint8).reshape((h, w))
        self.assertEqual(int(grid_after_fill[9, 16]), 0)
        self.assertEqual(int(grid_after_fill[9, w - 1 - 16]), 0)
        # Other isolated half below the carved Bezier cut remains solid!
        self.assertEqual(int(grid_after_fill[30, 8]), 1)
        self.assertEqual(int(grid_after_fill[30, w - 1 - 8]), 1)

        # Undo restores previous cut state
        undo_res = self.client.post(f"/api/onepx/project/{pid}/undo", json={})
        self.assertEqual(undo_res.status_code, 200)
        grid_undo = np.frombuffer(base64.b64decode(undo_res.get_json()["grid_b64"]), dtype=np.uint8).reshape((h, w))
        self.assertEqual(int(grid_undo[9, 16]), 1)

    def test_studio_silhouette_cuts_endpoint(self) -> None:
        h, w = 80, 80
        img = np.full((h, w, 3), 255, dtype=np.uint8)
        cv2.circle(img, (26, 40), 14, (0, 0, 0), 1)
        cv2.circle(img, (54, 40), 14, (0, 0, 0), 1)
        up = self.client.post(
            "/api/upload",
            data={"file": (io.BytesIO(_encode_png(img)), "circles.png")},
            content_type="multipart/form-data",
        )
        uid = up.get_json()["upload_id"]
        conv = self.client.post(
            "/api/punch-card/convert",
            json={"upload_id": uid, "target_width": w, "target_height": h, "dot_mode": "continuous"},
        )
        self.assertEqual(conv.status_code, 200)
        pid = conv.get_json()["project"]["project_id"]

        sil = self.client.post(f"/api/project/{pid}/optimize/silhouette-cuts", json={"fill_index": 1})
        self.assertEqual(sil.status_code, 200)
        g_sil = np.frombuffer(base64.b64decode(sil.get_json()["project"]["grid_b64"]), dtype=np.uint8).reshape((h, w))
        self.assertEqual(int(g_sil[40, 26]), 1)
        self.assertEqual(int(g_sil[40, 54]), 1)
        self.assertEqual(int(g_sil[5, 5]), 0)

    def test_direct_apply_manual_tool_action_bezier_and_silhouette(self) -> None:
        g = np.zeros((31, 31), dtype=np.uint8)
        g[5:26, 5:26] = 1
        g[6:25, 6:25] = 0
        out_sil = apply_manual_tool_action(g, {"tool": "silhouette_cuts", "cut_width": 1})
        self.assertEqual(int(out_sil[15, 15]), 1)
        self.assertEqual(int(out_sil[5, 15]), 0)
        out_bez = apply_manual_tool_action(
            out_sil,
            {"tool": "bezier", "x0": 7, "y0": 15, "cx1": 12, "cy1": 10, "cx2": 18, "cy2": 20, "x1": 23, "y1": 15, "value": 0},
        )
        self.assertEqual(int(out_bez[15, 7]), 0)
        self.assertEqual(int(out_bez[15, 23]), 0)

    @unittest.skipUnless(JSC_BIN.exists(), "JavaScriptCore jsc unavailable")
    def test_js_bezier_mirror_overlay_renders_handles(self) -> None:
        script = f"""
        const recorded = {{ arcs: 0, fillRects: 0, dashedLines: 0 }};
        const mkCtx = () => ({{
          imageSmoothingEnabled: true, font: "", fillStyle: "", strokeStyle: "", lineWidth: 1,
          textBaseline: "", textAlign: "", globalAlpha: 1,
          setTransform() {{}},
          setLineDash(arr) {{ if (arr && arr.length) recorded.dashedLines++; }},
          clearRect() {{}}, beginPath() {{}}, moveTo() {{}}, lineTo() {{}}, stroke() {{}}, fill() {{}},
          arc() {{ recorded.arcs++; }},
          fillRect() {{ recorded.fillRects++; }},
          strokeRect() {{}}, fillText() {{}}, clip() {{}}, rect() {{}}, save() {{}}, restore() {{}}, drawImage() {{}},
        }});
        const mkEl = (id) => ({{
          id, style: {{}}, classList: {{ add(){{}}, remove(){{}}, toggle(){{}}, contains(){{ return id === "viewOnePx"; }} }},
          width: 400, height: 300, clientWidth: 400, clientHeight: 300, dataset: {{}}, value: "", checked: false,
          getContext: () => mkCtx(),
          getBoundingClientRect: () => ({{ left: 0, top: 0, width: 400, height: 300 }}),
          addEventListener() {{}}, querySelectorAll: () => [],
        }});
        const els = {{}};
        globalThis.window = globalThis;
        globalThis.document = {{
          readyState: "complete",
          getElementById: (id) => (els[id] || (els[id] = mkEl(id))),
          querySelectorAll: () => [],
          addEventListener() {{}},
          createElement: () => mkEl("tmp"),
        }};
        load({repr(str(ONEPX_JS))});
        const st = DotlineOnePx.getState();
        st.ends = 41; st.picks = 41; st.grid = new Uint8Array(41 * 41);
        st.zoom = 8; st.mirrorMode = "h"; st.tool = "bezier";
        st.bezierCurve = {{
          p0: {{ x: 6, y: 10 }}, c1: {{ x: 10, y: 5 }}, c2: {{ x: 14, y: 20 }}, p3: {{ x: 17, y: 25 }}, activeHandle: null
        }};
        DotlineOnePx.render();
        if (recorded.arcs < 2) throw new Error("Expected green tangent handle arcs");
        if (recorded.dashedLines < 1) throw new Error("Expected mirror symmetry dashed axis");
        print("JSC_BEZIER_MIRROR_OK");
        """
        res = subprocess.run([str(JSC_BIN), "-e", script], capture_output=True, text=True, check=False)
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        self.assertIn("JSC_BEZIER_MIRROR_OK", res.stdout)

    def test_large_2000x1304_jpeg_punch_card_handoff_to_onepx_and_export(self) -> None:
        h, w = 1304, 2000
        img = np.full((h, w, 3), 255, dtype=np.uint8)
        cv2.rectangle(img, (20, 20), (1980, 1280), (25, 25, 25), 3)
        cv2.circle(img, (450, 650), 220, (20, 20, 20), 2)
        buf = io.BytesIO()
        Image.fromarray(img, mode="RGB").save(buf, format="JPEG", quality=90)

        up = self.client.post(
            "/api/upload",
            data={"file": (io.BytesIO(buf.getvalue()), "saree_2000x1304.jpg")},
            content_type="multipart/form-data",
        )
        self.assertEqual(up.status_code, 200)
        uid = up.get_json()["upload_id"]

        pc = self.client.post(
            "/api/punch-card/preview",
            json={"upload_id": uid, "target_width": w, "target_height": h, "dot_mode": "dotted_2"},
        )
        self.assertEqual(pc.status_code, 200)
        pc_data = pc.get_json()
        self.assertEqual((pc_data["width"], pc_data["height"]), (w, h))

        fg = self.client.post(
            "/api/onepx/from-grid",
            json={"width": w, "height": h, "grid_b64": pc_data["grid_b64"], "name": "saree_2000x1304_1Px"},
        )
        self.assertEqual(fg.status_code, 200)
        fg_data = fg.get_json()
        pid = fg_data["project"]["project_id"]
        self.assertEqual((fg_data["project"]["ends"], fg_data["project"]["picks"]), (w, h))

        for fmt in ("bmp_1bit", "tiff"):
            exp = self.client.post(
                f"/api/onepx/project/{pid}/export",
                json={"format_id": fmt, "verify": True, "as_json": True},
            )
            self.assertEqual(exp.status_code, 200)
            ver = exp.get_json()["verification"]
            self.assertEqual((ver["width"], ver["height"]), (w, h))
            self.assertLessEqual(ver["color_count"], 2)

    @unittest.skipUnless(JSC_BIN.exists(), "JavaScriptCore jsc unavailable")
    def test_js_punch_card_large_grid_redirects_to_onepx_without_stack_overflow(self) -> None:
        app_src = APP_JS.read_text(encoding="utf-8").replace(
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
    save() {}, restore() {}, scale() {}, fillRect() {}, clearRect() {}, drawImage() {},
    beginPath() {}, moveTo() {}, lineTo() {}, stroke() {}, strokeRect() {}, setLineDash() {}, fillText() {},
    createImageData: (w, h) => ({ data: new Uint8ClampedArray(w * h * 4) }),
    putImageData() {},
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
    set src(v) { this._src = v; if (tag === "img") { this.naturalWidth = 2000; this.naturalHeight = 1304; this.dispatch("load", {}); } },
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
    getBoundingClientRect() { return { left: 0, top: 0, width: 900, height: 600 }; },
    getContext() { return makeCtx(); },
    toDataURL() { return "data:image/png;base64,AA=="; },
    matches() { return false; },
    focus() {}, remove() {},
  };
  if (["modalJaal", "modalExport", "modalResize", "punchOrigWrap"].includes(id)) el.classList.add("hidden");
  return el;
}
const callOrder = [];
let postedGridB64Len = 0;
let failFromGrid = false;
globalThis.window = globalThis;
globalThis.devicePixelRatio = 1;
globalThis.addEventListener = () => {};
globalThis.document = {
  getElementById(id) {
    if (!elements[id]) elements[id] = makeEl(id, id.endsWith("Img") ? "img" : "div");
    return elements[id];
  },
  createElement: (tag) => makeEl("anon_" + tag, tag),
  querySelectorAll: () => [],
  querySelector: () => null,
  body: makeEl("body"),
};
globalThis.requestAnimationFrame = (fn) => fn();
globalThis.setTimeout = () => 1;
globalThis.clearTimeout = () => {};
globalThis.atob = (b) => b === "LARGE_PUNCH" ? "\x01".repeat(2000 * 1304) : "";
globalThis.btoa = (s) => "LEN_" + s.length;
globalThis.URL = { createObjectURL: () => "blob:1", revokeObjectURL() {} };
globalThis.DotlineOnePx = {
  init() { callOrder.push("init"); },
  onActivate() { callOrder.push("onActivate:" + $("viewOnePx").classList.contains("active")); },
  applyProjectResponse(data, fitView) { callOrder.push("apply:" + fitView); },
  fit() { callOrder.push("fit:" + $("viewOnePx").classList.contains("active")); },
  render() {},
};
globalThis.fetch = async (url, opts = {}) => {
  if (url === "/api/punch-card/preview") {
    return {
      ok: true,
      json: async () => ({
        width: 2000, height: 1304, grid_b64: "LARGE_PUNCH",
        diagnostics: { punched_dots: 89000, punch_density_pct: 3.4, gaps_bridged: 10, shapes_refined: 5 },
      }),
    };
  }
  if (url === "/api/onepx/from-grid") {
    if (failFromGrid) return { ok: false, json: async () => ({ error: "Simulated server failure" }) };
    const body = JSON.parse(opts.body);
    postedGridB64Len = body.grid_b64.length;
    if (body.grid_b64 !== "LEN_2608000") throw new Error("Unexpected grid_b64: " + body.grid_b64);
    return { ok: true, json: async () => ({ project: { project_id: "op1", ends: body.width, picks: body.height } }) };
  }
  return { ok: true, json: async () => ({ presets: [], palettes: [], formats: [], samples: [] }) };
};
"""
        runner = r"""
const flush = async () => { for (let i = 0; i < 10; i++) await Promise.resolve(); };
(async () => {
  await init();
  state.uploadId = "u2000";
  state.uploadInfo = { width: 2000, height: 1304, filename: "saree.jpg", original_b64: "data:image/png;base64,ORIG" };
  $("punchHookPreset").value = "0";
  enterPunchCardMode("upload");
  await flush();

  if (!state.punchGrid || state.punchGrid.length !== 2000 * 1304) throw new Error("Expected 2000x1304 punchGrid");
  const ok = await openPunchInOnePxCAD();
  if (!ok) throw new Error("openPunchInOnePxCAD returned false");
  if (!$("viewOnePx").classList.contains("active")) throw new Error("viewOnePx not activated");
  if (!$("stepBtnOnePx").classList.contains("active")) throw new Error("stepBtnOnePx not active");
  if (postedGridB64Len <= 0) throw new Error("from-grid was not called");
  if (!callOrder.includes("apply:false") || !callOrder.includes("onActivate:true") || !callOrder.includes("fit:true")) {
    throw new Error("Unexpected call order: " + JSON.stringify(callOrder));
  }

  // Test clicking topbar stepBtnOnePx while on viewPunchCard transfers a new upload cleanly
  enterPunchCardMode("upload");
  await flush();
  setStep("punchcard");
  $("stepBtnOnePx").click();
  await flush();
  if (!$("viewOnePx").classList.contains("active")) throw new Error("stepBtnOnePx from punchcard did not activate viewOnePx");

  // Test error handling does not leave button stuck disabled
  setStep("punchcard");
  failFromGrid = true;
  const errOk = await openPunchInOnePxCAD();
  if (errOk) throw new Error("Expected false on failed from-grid");
  if ($("btnPunchOpenOnePx").disabled) throw new Error("btnPunchOpenOnePx remained disabled after error");

  print("PUNCH_TO_ONEPX_LARGE_OK");
})().catch(e => { print("FAIL:", e, e.stack); quit(1); });
"""
        proc = subprocess.run([str(JSC_BIN), "-e", harness + "\n" + app_src + "\n" + runner], capture_output=True, text=True, check=False)
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        self.assertIn("PUNCH_TO_ONEPX_LARGE_OK", proc.stdout)


if __name__ == "__main__":
    unittest.main()
