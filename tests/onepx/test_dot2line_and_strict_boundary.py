"""Automated tests for Dotted .bmp -> Strict 1-Px workflow & strictBoundaryEngine.js."""

from __future__ import annotations

import base64
import io
import pathlib
import subprocess
import unittest
from collections import deque

import cv2
import numpy as np
from PIL import Image

from dotline.onepx.dot2line import convert_dotted_bytes_to_1px
from dotline.server.app import create_app

REPO_ROOT = pathlib.Path("/Users/ramana/.gemini/antigravity/scratch/dotline")
STRICT_ENGINE_JS = REPO_ROOT / "dotline" / "ui" / "onepx" / "strictBoundaryEngine.js"
PATTERN_ENGINE_JS = REPO_ROOT / "dotline" / "ui" / "onepx" / "jacquardPatternEngine.js"
ONEPX_JS = REPO_ROOT / "dotline" / "ui" / "onepx" / "onepx.js"
INDEX_HTML = REPO_ROOT / "dotline" / "ui" / "index.html"
JSC_BIN = pathlib.Path("/System/Library/Frameworks/JavaScriptCore.framework/Versions/Current/Helpers/jsc")

N8 = [(-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (-1, 1), (1, -1), (1, 1)]


def _isolate_dots_1_on_1_off(sk: np.ndarray) -> np.ndarray:
    h, w = sk.shape
    keep = np.zeros_like(sk)
    seen = np.zeros_like(sk)
    pad = np.pad(sk, 1)
    deg = sum(pad[1 + dy : h + 1 + dy, 1 + dx : w + 1 + dx] for dy, dx in N8)
    ends = list(zip(*np.where((sk == 1) & (deg == 1))))
    rest = list(zip(*np.where(sk == 1)))
    for sy, sx in ends + rest:
        if seen[sy, sx]:
            continue
        q = deque([(sy, sx)])
        seen[sy, sx] = 1
        while q:
            y, x = q.popleft()
            if not keep[max(0, y - 1) : min(h, y + 2), max(0, x - 1) : min(w, x + 2)].any():
                keep[y, x] = 1
            for dy, dx in N8:
                ny, nx = y + dy, x + dx
                if 0 <= ny < h and 0 <= nx < w and sk[ny, nx] and not seen[ny, nx]:
                    seen[ny, nx] = 1
                    q.append((ny, nx))
    return keep


def _zhang_suen_thin(bw: np.ndarray) -> np.ndarray:
    img = (bw > 0).astype(np.uint8)
    changed = True
    while changed:
        changed = False
        for step in (0, 1):
            p = np.pad(img, 1)
            P2, P3, P4, P5, P6, P7, P8, P9 = (
                p[:-2, 1:-1], p[:-2, 2:], p[1:-1, 2:], p[2:, 2:],
                p[2:, 1:-1], p[2:, :-2], p[1:-1, :-2], p[:-2, :-2],
            )
            nb = [P2, P3, P4, P5, P6, P7, P8, P9, P2]
            B = sum(n.astype(int) for n in nb[:8])
            A = sum(((nb[i] == 0) & (nb[i + 1] == 1)).astype(int) for i in range(8))
            c = ((P2 * P4 * P6 == 0) & (P4 * P6 * P8 == 0)) if step == 0 else ((P2 * P4 * P8 == 0) & (P2 * P6 * P8 == 0))
            m = (img == 1) & (B >= 2) & (B <= 6) & (A == 1) & c
            if m.any():
                img[m] = 0
                changed = True
    return img


def _encode_1bit_bmp(bw: np.ndarray) -> bytes:
    buf = io.BytesIO()
    mono = np.where(bw > 0, np.uint8(0), np.uint8(255))
    Image.fromarray(mono, mode="L").convert("1").save(buf, format="BMP")
    return buf.getvalue()


class TestDot2LineAndStrictBoundary(unittest.TestCase):
    def setUp(self) -> None:
        self.app = create_app()
        self.client = self.app.test_client()

    def test_dot2line_synthetic_roundtrip_flask_and_bmp_export(self) -> None:
        h, w = 120, 160
        solid = np.zeros((h, w), dtype=np.uint8)
        # Cardinal, 45 deg, knight ~26.5 deg, closed circle, T-junction, and parallel lines 2 px apart
        cv2.line(solid, (8, 16), (48, 16), 1, 1)
        cv2.line(solid, (64, 8), (64, 48), 1, 1)
        cv2.line(solid, (10, 45), (36, 71), 1, 1)
        for step in range(18):
            solid[18 + step, 85 + step * 2] = 1
            if step < 17:
                solid[18 + step, 86 + step * 2] = 1
        cv2.circle(solid, (132, 36), 18, 1, 1)
        cv2.line(solid, (14, 92), (50, 92), 1, 1)
        cv2.line(solid, (32, 92), (32, 114), 1, 1)
        cv2.line(solid, (70, 90), (128, 90), 1, 1)
        cv2.line(solid, (70, 92), (128, 92), 1, 1)

        dots = _isolate_dots_1_on_1_off(_zhang_suen_thin(solid))
        bmp_bytes = _encode_1bit_bmp(dots)

        res_direct = convert_dotted_bytes_to_1px(bmp_bytes)
        self.assertTrue(res_direct["ok"], res_direct)
        rep = res_direct["report"]
        self.assertEqual(rep["original_dots_preserved_pct"], 100.0)
        self.assertEqual(rep["blocks_2x2"], 0)
        self.assertEqual(rep["strokes_merged"], 0)
        self.assertEqual(rep["unbridged_gaps_count"], 0)
        self.assertEqual(rep["size"], [w, h])

        # Upload through Flask route /api/onepx/dot2line
        up = self.client.post(
            "/api/onepx/dot2line",
            data={"file": (io.BytesIO(bmp_bytes), "synthetic_dotted.bmp")},
            content_type="multipart/form-data",
        )
        self.assertEqual(up.status_code, 200, up.get_json())
        payload = up.get_json()
        proj = payload["project"]
        self.assertEqual(proj["ends"], w)
        self.assertEqual(proj["picks"], h)
        self.assertTrue(proj["calibration"]["size_locked"])
        self.assertEqual(payload["dot2line_report"]["blocks_2x2"], 0)
        self.assertEqual(payload["dot2line_report"]["strokes_merged"], 0)

        out_grid = np.frombuffer(base64.b64decode(payload["grid_b64"]), dtype=np.uint8).reshape((h, w))
        # Parallel lines at y=90 and y=92 must NEVER merge across empty row y=91
        self.assertFalse(np.any(out_grid[91, 70:129] > 0))
        self.assertEqual(int(np.count_nonzero((dots == 1) & (out_grid == 0))), 0)

        # Export strictly binary 1-bit BMP at exact WxH
        exp = self.client.post(
            f"/api/onepx/project/{proj['project_id']}/export",
            json={"format_id": "bmp_1bit", "verify": True, "as_json": True},
        )
        self.assertEqual(exp.status_code, 200, exp.get_json())
        edata = exp.get_json()
        self.assertTrue(edata["verification"]["verified"])
        bmp_out = Image.open(io.BytesIO(base64.b64decode(edata["data_b64"])))
        self.assertEqual(bmp_out.size, (w, h))
        self.assertEqual(bmp_out.mode, "1")
        uniq = set(np.unique(np.array(bmp_out, dtype=np.uint8)).tolist())
        self.assertTrue(uniq.issubset({0, 1, 255}) and len(uniq) <= 2)

    def test_dot2line_rejects_non_dotted_solid_input_cleanly(self) -> None:
        h, w = 40, 40
        solid = np.zeros((h, w), dtype=np.uint8)
        solid[10:30, 10:30] = 1
        bmp_bytes = _encode_1bit_bmp(solid)

        up = self.client.post(
            "/api/onepx/dot2line",
            data={"file": (io.BytesIO(bmp_bytes), "solid_block.bmp")},
            content_type="multipart/form-data",
        )
        self.assertEqual(up.status_code, 422)
        err = up.get_json()
        self.assertIn("Not a dotted line input", err["warning"])

        # Continuous thin 1-px outline (>8px continuous lines) must also be rejected cleanly
        outline = np.zeros((48, 64), dtype=np.uint8)
        cv2.rectangle(outline, (6, 6), (56, 40), 1, 1)
        up_outline = self.client.post(
            "/api/onepx/dot2line",
            data={"file": (io.BytesIO(_encode_1bit_bmp(outline)), "continuous_line.bmp")},
            content_type="multipart/form-data",
        )
        self.assertEqual(up_outline.status_code, 422)
        self.assertIn("continuous/solid strokes", up_outline.get_json()["warning"])

    def test_dot2line_accepts_real_world_micro_dot_pairs_without_merging(self) -> None:
        h, w = 40, 80
        dots = np.zeros((h, w), dtype=np.uint8)
        # Line 1 (row 12) mixed single dots + 2-px horizontal micro-pairs
        for x in (6, 8, 9, 11, 13, 14, 16, 18, 20, 22, 23, 25):
            dots[12, x] = 1
        # Parallel Line 2 (row 14, 2 px below Line 1) also containing 2-px micro-pairs
        for x in (6, 7, 9, 11, 13, 15, 16, 18, 20, 22, 24, 25):
            dots[14, x] = 1
        res = convert_dotted_bytes_to_1px(_encode_1bit_bmp(dots))
        self.assertTrue(res["ok"], res)
        rep = res["report"]
        self.assertEqual(rep["original_dots_preserved_pct"], 100.0)
        self.assertEqual(rep["blocks_2x2"], 0)
        self.assertEqual(rep["strokes_merged"], 0)
        # Row 13 between row 12 and row 14 stays strictly empty
        self.assertFalse(np.any(res["grid"][13, 6:26] > 0))

    def test_dot2line_reconvert_project_and_undo_redo(self) -> None:
        h, w = 48, 64
        solid = np.zeros((h, w), dtype=np.uint8)
        cv2.rectangle(solid, (8, 8), (54, 38), 1, 1)
        dots = _isolate_dots_1_on_1_off(solid)
        bmp_bytes = _encode_1bit_bmp(dots)

        # First import normally, then re-convert as dotted and verify undo/redo works
        imp = self.client.post(
            "/api/onepx/import",
            data={"file": (io.BytesIO(bmp_bytes), "reconv.bmp"), "dot2line": "true"},
            content_type="multipart/form-data",
        )
        self.assertEqual(imp.status_code, 200)
        pid = imp.get_json()["project"]["project_id"]

        # Edit with blank line, then reconvert project back from original_bytes
        blank = np.zeros((h, w), dtype=np.uint8)
        self.client.post(
            f"/api/onepx/project/{pid}/edit",
            json={"grid_b64": base64.b64encode(blank.tobytes()).decode("ascii"), "push_undo": True},
        )
        reconv = self.client.post(f"/api/onepx/project/{pid}/dot2line")
        self.assertEqual(reconv.status_code, 200)
        rdata = reconv.get_json()
        self.assertEqual(rdata["dot2line_report"]["original_dots_preserved_pct"], 100.0)
        self.assertTrue(rdata["project"]["can_undo"])

        undone = self.client.post(f"/api/onepx/project/{pid}/undo").get_json()
        g_undo = np.frombuffer(base64.b64decode(undone["grid_b64"]), dtype=np.uint8)
        self.assertEqual(int(np.count_nonzero(g_undo)), 0)

    def test_real_jacquard_dotted_bmps_if_present(self) -> None:
        jac_dir = pathlib.Path("/Users/ramana/Desktop/dotline/bmp_1px/jacquard")
        if not jac_dir.exists():
            self.skipTest("Optional external jacquard fixtures not present")
        for bmp_path in sorted(jac_dir.glob("*_jacquard.bmp")):
            raw = bmp_path.read_bytes()
            im = Image.open(io.BytesIO(raw))
            res = convert_dotted_bytes_to_1px(raw)
            self.assertTrue(res["ok"], f"{bmp_path.name}: {res}")
            rep = res["report"]
            self.assertEqual(rep["original_dots_preserved_pct"], 100.0)
            self.assertEqual(rep["blocks_2x2"], 0)
            self.assertEqual(rep["strokes_merged"], 0)
            self.assertEqual(tuple(rep["size"]), im.size)

    @unittest.skipUnless(JSC_BIN.exists(), "JavaScriptCore jsc unavailable")
    def test_strict_boundary_engine_sawtooth_gaps_duality_and_weave_handoff(self) -> None:
        script = f"""
        Promise.all([
          import({repr(str(STRICT_ENGINE_JS))}),
          import({repr(str(PATTERN_ENGINE_JS))})
        ]).then(([sbe, jpe]) => {{
          // 1. Exported ASCII sawtooth leaf self-test (no outer bloat, zero leaks, 8-way dual checked)
          const selfRes = sbe.runSawtoothSelfTest();
          if (!selfRes.passed || !selfRes.strictValidation.watertight || !selfRes.preserve8Validation.watertight) {{
            throw new Error("Sawtooth self-test failed");
          }}

          // 2. Concave pocket interior-bias check (centroid outside inner curve belly)
          const concave = sbe.parseASCIIGrid([
            "............",
            "..11111111..",
            "..1......1..",
            "..1..11..1..",
            "..1.1..1.1..",
            "..11....11..",
            "............",
          ]);
          const concaveClosed = sbe.closeAndFillMotif(concave.matrix, concave.width, concave.height, "strict-4-connected", 3);
          const vConcave = sbe.validateWatertight(concaveClosed, concave.width, concave.height);
          if (!vConcave.watertight || vConcave.blocks2x2.length !== 0) {{
            throw new Error("Concave shape watertight failure: " + JSON.stringify(vConcave));
          }}

          // 3. Open endpoints <= 3 px auto-closed with 4-connected Bresenham; larger gaps fail cleanly
          const broken = sbe.parseASCIIGrid([
            "............",
            "..11111111..",
            "..1......1..",
            "..1.........",
            "..1.........",
            "..1......1..",
            "..11111111..",
            "............",
          ]);
          const sealed = sbe.closeAndFillMotif(broken.matrix, broken.width, broken.height, "strict-4-connected", 3);
          const vSealed = sbe.validateWatertight(sealed, broken.width, broken.height);
          if (!vSealed.watertight || vSealed.interiorCount === 0) {{
            throw new Error("Expected <=3 px gap to close cleanly: " + JSON.stringify(vSealed));
          }}
          const unsealed = sbe.closeAndFillMotif(broken.matrix, broken.width, broken.height, "strict-4-connected", 1);
          if (sbe.validateWatertight(unsealed, broken.width, broken.height).watertight) {{
            throw new Error("Expected unclosed >1 px gap to fail validateWatertight()");
          }}

          // 4. Watertight boundary handoff -> JacquardPatternEngine 5-end satin weave fill (no exterior spill!)
          const resLeaf = sbe.analyzeAndSealMotif(
            sbe.parseASCIIGrid(sbe.SAWTOOTH_LEAF_ASCII_FIXTURE).matrix,
            17, 17, "strict-4-connected", 3
          );
          const flatBoundary = sbe.toFlatBuffer(resLeaf.outlineBinary, 17, 17);
          const satinApplied = jpe.applySeriesPatternToInput(flatBoundary, 17, 17, "satin_fill", {{ satinEnd: 5, moveNumber: 2 }});
          for (let y = 0; y < 17; y++) {{
            for (let x = 0; x < 17; x++) {{
              if (resLeaf.grid[y][x] === 2 && satinApplied.matrix[y][x] !== 0) {{
                throw new Error("Weave fill leaked onto exterior at (" + x + "," + y + ")");
              }}
            }}
          }}

          // 5. Preserve-8-connected duality test: 8-way exterior flood WOULD leak diagonal sawtooth,
          //    while preserve-8-connected (4-way exterior duality) keeps crisp tips AND stays watertight
          const p8Raw = sbe.parseASCIIGrid(sbe.SAWTOOTH_LEAF_ASCII_FIXTURE);
          const p8Filled = sbe.closeAndFillMotif(p8Raw.matrix, 17, 17, "preserve-8-connected", 3);
          const p8Val = sbe.validateWatertight(p8Filled, 17, 17);
          if (!p8Val.watertight || p8Filled[2][7] !== 1 || p8Filled[2][8] !== 0) {{
            throw new Error("Preserve-8-connected changed raw tips or leaked: " + JSON.stringify(p8Val));
          }}

          print("STRICT_BOUNDARY_AND_WEAVE_OK");
        }}).catch(err => {{
          print("ERR:", err, err && err.stack);
          quit(1);
        }});
        """
        res = subprocess.run([str(JSC_BIN), "-e", script], capture_output=True, text=True, check=False)
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        self.assertIn("STRICT_BOUNDARY_AND_WEAVE_OK", res.stdout)

    @unittest.skipUnless(JSC_BIN.exists(), "JavaScriptCore jsc unavailable")
    def test_onepx_js_syntax_and_ui_wiring_present(self) -> None:
        html = INDEX_HTML.read_text(encoding="utf-8")
        self.assertIn('/static/onepx/strictBoundaryEngine.js', html)
        for elem_id in (
            "btnOnepxDot2LineImport",
            "btnOnepxDot2LineReconvert",
            "onepxBoundaryModeGroup",
            "btnOnepxEnforceStrictBoundary",
            "btnOnepxAutoCloseFill",
            "btnOnepxValidateWatertight",
        ):
            self.assertIn(elem_id, html)

        # Verify onepx.js executes cleanly in jsc with minimal DOM globals
        script = f"""
        const globalThisObj = globalThis;
        globalThisObj.window = globalThisObj;
        globalThisObj.document = {{
          readyState: "complete",
          getElementById: () => null,
          addEventListener: () => {{}},
          querySelectorAll: () => [],
        }};
        {ONEPX_JS.read_text(encoding="utf-8")}
        if (!globalThisObj.DotlineOnePx || typeof globalThisObj.DotlineOnePx.importDottedFile !== "function") {{
          throw new Error("DotlineOnePx missing dotted/strict boundary methods");
        }}
        print("ONEPX_JS_LOAD_OK");
        """
        res = subprocess.run([str(JSC_BIN), "-e", script], capture_output=True, text=True, check=False)
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        self.assertIn("ONEPX_JS_LOAD_OK", res.stdout)

    def test_onepx_cad_download_modal_only_provides_bmp_and_tiff(self) -> None:
        import re

        html = INDEX_HTML.read_text(encoding="utf-8")
        fmts = re.findall(r'data-onepx-fmt="([^"]+)"', html)
        self.assertEqual(fmts, ["bmp_1bit", "tiff"])
        self.assertNotIn("btnOnepxExportSelCrop", html)
        self.assertNotIn("btnOnepxExportAllSections", html)

    @unittest.skipUnless(JSC_BIN.exists(), "JavaScriptCore jsc unavailable")
    def test_onepx_cad_download_routes_to_native_downloads_or_browser(self) -> None:
        main_m = (REPO_ROOT / "desktop" / "main.m").read_text(encoding="utf-8")
        self.assertIn("saveToDownloads", main_m)
        self.assertIn("NSDownloadsDirectory", main_m)
        self.assertIn("openSavePanelWithData", main_m)

        script = f"""
        const posted = [];
        const clickedDownloads = [];
        const g = globalThis;
        g.window = g;
        g.atob = (s) => s;
        g.btoa = (s) => s;
        g.Blob = class Blob {{ constructor(parts, opts) {{ this.parts = parts; this.type = opts?.type; }} }};
        g.URL = {{ createObjectURL: () => "blob:test-url", revokeObjectURL: () => {{}} }};
        g.webkit = {{ messageHandlers: {{ dotline: {{ postMessage: (m) => posted.push(m) }} }} }};
        const mkEl = (id) => ({{
          id, value: "", checked: false, textContent: "",
          classList: {{ toggle() {{}}, add() {{}}, remove() {{}} }},
          addEventListener() {{}}, querySelectorAll() {{ return []; }},
          click() {{ if (this.download) clickedDownloads.push(this.download); }},
          remove() {{}},
        }});
        const elements = {{ onepxDownloadVerifyMsg: mkEl("onepxDownloadVerifyMsg") }};
        g.document = {{
          readyState: "complete",
          getElementById: (id) => elements[id] || null,
          createElement: (tag) => mkEl(tag),
          addEventListener() {{}},
          querySelectorAll: () => [],
          body: {{ appendChild() {{}} }},
        }};
        g.fetch = async (url, opts) => {{
          const body = opts && opts.body ? JSON.parse(opts.body) : {{}};
          if (url.endsWith("/export")) {{
            const ext = body.format_id === "tiff" ? "tiff" : "bmp";
            return {{
              ok: true,
              json: async () => ({{
                filename: "Test_10x10_192x60_1px." + ext,
                mime_type: ext === "tiff" ? "image/tiff" : "image/bmp",
                data_b64: "QUJDRA==",
                verification: {{ width: 10, height: 10, color_count: 2 }},
              }}),
            }};
          }}
          return {{ ok: true, json: async () => ({{ project: {{ project_id: "p1", ends: 10, picks: 10 }} }}) }};
        }};

        {ONEPX_JS.read_text(encoding="utf-8")}

        (async () => {{
          const st = g.DotlineOnePx.getState();
          st.projectId = "p1";
          st.ends = 10; st.picks = 10;
          await g.DotlineOnePx.exportFormat("bmp_1bit");
          await g.DotlineOnePx.exportFormat("tiff");
          if (posted.length !== 2) throw new Error("Expected 2 native saveToDownloads posts, got " + posted.length);
          if (posted[0].action !== "saveToDownloads" || !posted[0].filename.endsWith(".bmp")) throw new Error("Bad bmp post");
          if (posted[1].action !== "saveToDownloads" || !posted[1].filename.endsWith(".tiff")) throw new Error("Bad tiff post");
          g.DotlineOnePx.onNativeSaved("Test_10x10_192x60_1px.bmp");
          if (!elements.onepxDownloadVerifyMsg.textContent.includes("~/Downloads/")) throw new Error("Missing Downloads confirmation");

          // Browser fallback without webkit.messageHandlers.dotline
          g.webkit = undefined;
          await g.DotlineOnePx.exportFormat("bmp_1bit");
          if (clickedDownloads.length !== 1 || !clickedDownloads[0].endsWith(".bmp")) throw new Error("Bad browser fallback");
          print("DIRECT_DOWNLOAD_OK");
        }})().catch(err => {{ print("ERR:", err, err && err.stack); quit(1); }});
        """
        res = subprocess.run([str(JSC_BIN), "-e", script], capture_output=True, text=True, check=False)
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        self.assertIn("DIRECT_DOWNLOAD_OK", res.stdout)


if __name__ == "__main__":
    unittest.main()
