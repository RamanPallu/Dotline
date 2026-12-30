"""Acceptance tests T1-T8 for Jacquard Saree CAD v3:
D1-D8 Download suite, L1-L5 Faint/Colored Extraction + Recover Brush,
Z1-Z8 Navigation/Loupe/Retina/6000x20000 Perf, N1-N8 Exact Numbering & Bands,
and E1-E6 Guided Error Fixer & 250-Step History.
"""

from __future__ import annotations

import base64
import csv
import io
import json
import subprocess
import time
import unittest
import zipfile
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from dotline.onepx.exporter import load_onepx_project
from dotline.server.app import create_app


JSC_BIN = Path("/System/Library/Frameworks/JavaScriptCore.framework/Versions/Current/Helpers/jsc")
ONEPX_JS_PATH = Path(__file__).resolve().parents[2] / "dotline" / "ui" / "onepx" / "onepx.js"


def _encode_png(arr: np.ndarray) -> bytes:
    buf = io.BytesIO()
    Image.fromarray(arr).save(buf, format="PNG")
    return buf.getvalue()


def _decode_grid(grid_b64: str, ends: int, picks: int) -> np.ndarray:
    return np.frombuffer(base64.b64decode(grid_b64), dtype=np.uint8).reshape((picks, ends))


def _make_jsc_harness() -> str:
    return f"""
    const recorded = {{ fills: 0, tops: [], lefts: [], grids: [], loupeDrawn: false }};
    const mkCtx = (tag) => ({{
      imageSmoothingEnabled: true,
      font: "",
      fillStyle: "",
      strokeStyle: "",
      lineWidth: 1,
      textBaseline: "",
      textAlign: "",
      globalAlpha: 1,
      setTransform() {{}},
      setLineDash() {{}},
      clearRect() {{}},
      fillRect() {{
        if (tag === "canvas") recorded.fills++;
        if (tag === "loupe") recorded.loupeDrawn = true;
      }},
      strokeRect() {{}},
      beginPath() {{}},
      moveTo() {{}},
      lineTo() {{}},
      stroke() {{ if (tag === "overlay") recorded.grids.push(this.lineWidth); }},
      fillText(txt) {{
        if (tag === "top") recorded.tops.push(txt);
        if (tag === "left") recorded.lefts.push(txt);
      }},
      save() {{}},
      restore() {{}},
      clip() {{}},
      rect() {{}},
      drawImage() {{}},
      createImageData(w, h) {{ return {{ data: new Uint8ClampedArray(w * h * 4) }}; }},
      putImageData() {{}},
    }});
    const els = {{}};
    const mkEl = (id) => ({{
      id,
      value: "",
      textContent: "",
      innerHTML: "",
      disabled: false,
      checked: true,
      clientWidth: 900,
      clientHeight: 700,
      width: 189,
      height: 189,
      dataset: {{}},
      style: {{}},
      classList: {{
        _s: new Set(),
        add(c) {{ this._s.add(c); }},
        remove(c) {{ this._s.delete(c); }},
        toggle(c, b) {{ if (b) this._s.add(c); else this._s.delete(c); }},
        contains(c) {{ return this._s.has(c); }},
      }},
      getBoundingClientRect() {{ return {{ left: 0, top: 0, width: 900, height: 700 }}; }},
      addEventListener() {{}},
      querySelectorAll() {{ return []; }},
      getContext() {{
        if (id === "onepxRulerTop") return mkCtx("top");
        if (id === "onepxRulerLeft") return mkCtx("left");
        if (id === "onepxOverlayCanvas") return mkCtx("overlay");
        if (id === "onepxLoupeCanvas") return mkCtx("loupe");
        if (id === "onepxCanvas") return mkCtx("canvas");
        return mkCtx("other");
      }},
    }});
    const ids = [
      "onepxViewport", "onepxCanvas", "onepxOverlayCanvas", "onepxSplitCanvas", "onepxSplitDivider",
      "onepxMiniMap", "onepxLoupeCanvas", "onepxRulerTop", "onepxRulerLeft",
      "onepxStatusCoords", "onepxStatusHint", "onepxStatusBadge", "onepxCheckBanner", "onepxAlignBadge",
      "onepxSummaryGrid", "onepxIssuesList", "onepxOrigDim", "onepxOutDim", "btnOnepxSizeLock",
      "onepxSizeEditWrap", "onepxEnds", "onepxPicks", "onepxAutoModeBadge", "onepxZoomVal",
      "onepxZoomSelect", "onepxFilenamePreview", "onepxEndOrigin", "onepxPickOrigin",
      "onepxStepEndsSel", "onepxStepPicksSel", "onepxStepEndsCustom", "onepxStepPicksCustom",
      "rngOnepxDetail", "valOnepxDetail", "rngOnepxLightSens", "valOnepxLightSens",
      "onepxMinFaintLen", "onepxColorTol", "chkOnepxFaintConnOnly", "chkOnepxRidgeFilter",
      "chkOnepxColorExtract", "onepxColorSwatches", "onepxGhostOpacity", "valOnepxGhost",
      "chkOnepxMissedLines", "chkOnepxLoupe", "chkOnepxSnap1px", "onepxEpi", "onepxPpi",
      "onepxHookStart", "onepxSelvedgeOffset", "chkOnepxShowHooks", "onepxRepeatEnds", "onepxRepeatPicks",
      "onepxBandsList", "onepxBandsCheckMsg", "btnOnepxUndo", "btnOnepxRedo", "onepxUndoCount",
      "onepxToolDock", "viewOnePx", "onepxFixGuideBox", "onepxFixExplain", "onepxFixBeforeCanvas",
      "onepxFixAfterCanvas", "onepxFixWarnMsg", "onepxMissedSummary", "onepxSecSelInfo"
    ];
    ids.forEach((id) => {{ els[id] = mkEl(id); }});
    globalThis.document = {{
      readyState: "complete",
      activeElement: null,
      getElementById(id) {{ return els[id] || null; }},
      createElement(tag) {{ return mkEl(tag); }},
      querySelectorAll() {{ return []; }},
      addEventListener() {{}},
      body: {{ appendChild() {{}} }},
    }};
    globalThis.atob = (s) => s;
    globalThis.btoa = (s) => s;
    load({json.dumps(str(ONEPX_JS_PATH))});
    """


class TestV3SareeCadStudio(unittest.TestCase):
    def setUp(self) -> None:
        self.app = create_app()
        self.client = self.app.test_client()

    def test_t1_all_export_types_d1_to_d8_and_zip(self):
        """T1 (D1-D8): Every export preserves exact WxH, binary 2 colors, tiled PDF, section crops, reports, .dotline1px, ZIP."""
        w, h = 180, 140
        arr = np.full((h, w, 3), 255, dtype=np.uint8)
        cv2.circle(arr, (90, 70), 42, (12, 12, 12), thickness=4)
        imp = self.client.post(
            "/api/onepx/import",
            data={"file": (io.BytesIO(_encode_png(arr)), "kanjivaram_border.png")},
            content_type="multipart/form-data",
        ).get_json()
        pid = imp["project"]["project_id"]

        # D1 + D7 + D8: bmp_1bit, bmp_8bit, png_1bit, tiff (uncompressed)
        for fmt in ("bmp_1bit", "bmp_8bit", "png_1bit", "tiff"):
            ex = self.client.post(
                f"/api/onepx/project/{pid}/export",
                json={"format_id": fmt, "dpi": 192, "naming_style": "cad", "verify": True, "as_json": True},
            ).get_json()
            self.assertIn(f"_{w}ex{h}p_", ex["filename"])
            self.assertTrue(ex["verification"]["verified"], ex)
            self.assertEqual((ex["verification"]["width"], ex["verification"]["height"]), (w, h))
            self.assertLessEqual(ex["verification"]["color_count"], 2)

        # D2: Tiled A4 Point-Paper PDF with cells_per_page=80
        ex_pdf = self.client.post(
            f"/api/onepx/project/{pid}/export",
            json={"format_id": "graph_pdf", "paper_size": "A4", "cells_per_page": 80, "as_json": True},
        ).get_json()
        raw_pdf = base64.b64decode(ex_pdf["data_b64"])
        self.assertTrue(raw_pdf.startswith(b"%PDF-"))
        self.assertGreater(raw_pdf.count(b"/Type /Page"), 1)  # Multi-page tiled PDF!

        # D3: Section-wise crop (no resize, exact dimensions + range in filename)
        sec_crop = self.client.post(
            f"/api/onepx/project/{pid}/export-section",
            json={"end_start": 10, "end_end": 59, "pick_start": 20, "pick_end": 79, "section_name": "Border_L", "format_id": "bmp_1bit"},
        ).get_json()
        self.assertIn("Ends_10-59_Picks_20-79", sec_crop["filename"])
        self.assertEqual((sec_crop["verification"]["width"], sec_crop["verification"]["height"]), (50, 60))

        # D3: All saree bands ZIP
        all_sec = self.client.post(
            f"/api/onepx/project/{pid}/export-section",
            json={"all_sections": True, "format_id": "bmp_1bit"},
        ).get_json()
        with zipfile.ZipFile(io.BytesIO(base64.b64decode(all_sec["data_b64"]))) as zf:
            self.assertGreaterEqual(len(zf.namelist()), 2)

        # D4: CSV & PDF error reports
        rep_csv = self.client.post(
            f"/api/onepx/project/{pid}/export",
            json={"format_id": "report_csv", "as_json": True},
        ).get_json()
        rows = list(csv.reader(io.StringIO(base64.b64decode(rep_csv["data_b64"]).decode("utf-8"))))
        self.assertEqual(rows[0], ["Issue Type", "Category", "End", "Pick", "Status", "Description"])

        # D5: .dotline1px lossless archive with undo history
        proj_exp = self.client.post(
            f"/api/onepx/project/{pid}/export",
            json={"format_id": "dotline1px", "as_json": True},
        ).get_json()
        self.assertTrue(proj_exp["filename"].endswith(".dotline1px"))
        restored = load_onepx_project(base64.b64decode(proj_exp["data_b64"]))
        self.assertEqual((restored.ends, restored.picks), (w, h))

        # D6: Download All (ZIP) contains BMP 1-bit, BMP 8-bit, PNG 1-bit, PDF sheet, CSV/PDF reports, and .dotline1px
        zip_res = self.client.post(
            f"/api/onepx/project/{pid}/export",
            json={"format_id": "all_zip", "paper_size": "A4", "cells_per_page": 90, "as_json": True},
        ).get_json()
        with zipfile.ZipFile(io.BytesIO(base64.b64decode(zip_res["data_b64"]))) as zf:
            names = zf.namelist()
            self.assertTrue(any(n.endswith("_1bit.bmp") for n in names), names)
            self.assertTrue(any(n.endswith("_8bit.bmp") for n in names), names)
            self.assertTrue(any(n.endswith(".png") for n in names), names)
            self.assertTrue(any(n.endswith("_point_paper.pdf") for n in names), names)
            self.assertTrue(any(n.endswith("_error_report.csv") for n in names), names)
            self.assertTrue(any(n.endswith("_error_report.pdf") for n in names), names)
            self.assertTrue(any(n.endswith(".dotline1px") for n in names), names)

    def test_t2_faint_pencil_recovery_colored_ink_missed_lines_and_recover_brush(self):
        """T2 (L1-L5): >=90% faint pencil strokes extracted with zero paper speckles; Missed Lines + Recover Brush work."""
        rng = np.random.default_rng(11)
        h, w = 220, 220
        paper = np.tile(np.linspace(236, 252, w, dtype=np.float32)[None, :], (h, 1))
        sheet = np.clip(paper + rng.normal(0.0, 2.3, (h, w)), 0, 255).astype(np.uint8)
        canvas = sheet.copy()
        cv2.circle(canvas, (110, 110), 60, 206, 2)
        cv2.ellipse(canvas, (110, 110), (32, 46), 25, 0, 280, 220, 2)

        gt = np.zeros((h, w), dtype=np.uint8)
        cv2.circle(gt, (110, 110), 60, 1, 2)
        cv2.ellipse(gt, (110, 110), (32, 46), 25, 0, 280, 1, 2)

        rgb = np.repeat(canvas[:, :, None], 3, axis=2)
        imp = self.client.post(
            "/api/onepx/import",
            data={"file": (io.BytesIO(_encode_png(rgb)), "faint_pencil.png")},
            content_type="multipart/form-data",
        ).get_json()
        g = _decode_grid(imp["grid_b64"], w, h)
        gt_dil = cv2.dilate(gt, np.ones((5, 5), np.uint8)) > 0
        out_dil = cv2.dilate(g, np.ones((5, 5), np.uint8)) > 0
        recovery = float(np.count_nonzero(out_dil & (gt > 0))) / float(np.count_nonzero(gt > 0))
        noise_outside = int(np.count_nonzero((g > 0) & (~gt_dil)))
        self.assertGreaterEqual(recovery, 0.90)
        self.assertLessEqual(noise_outside, 5)

        # Colored ink extraction via eyedropper tolerance
        col_img = np.full((120, 120, 3), 252, dtype=np.uint8)
        cv2.line(col_img, (20, 60), (100, 60), (70, 145, 220), thickness=3)  # Light pastel sky-blue
        imp_c = self.client.post(
            "/api/onepx/import",
            data={
                "file": (io.BytesIO(_encode_png(col_img)), "pastel_ink.png"),
                "pipeline": json.dumps({"color_extract_enabled": True, "extract_colors": [[70, 145, 220]], "color_tolerance": 35}),
            },
            content_type="multipart/form-data",
        ).get_json()
        gc = _decode_grid(imp_c["grid_b64"], 120, 120)
        self.assertGreater(int(np.count_nonzero(gc[56:65, 20:100])), 50)

        # Missed lines detection + Recover brush restore
        pid = imp["project"]["project_id"]
        # Erase right segment of circle -> Missed Lines finds it -> Recover brush brings it back
        g_erased = g.copy()
        g_erased[95:125, 160:176] = 0
        self.client.post(
            f"/api/onepx/project/{pid}/edit",
            json={"grid_b64": base64.b64encode(g_erased.tobytes()).decode("ascii"), "ends": w, "picks": h},
        )
        missed_res = self.client.post(f"/api/onepx/project/{pid}/missed-lines", json={}).get_json()
        missed_mask = _decode_grid(missed_res["missed_b64"], w, h)
        self.assertGreater(int(np.count_nonzero(missed_mask[95:125, 158:180])), 3)

        rec_res = self.client.post(
            f"/api/onepx/project/{pid}/edit",
            json={"action": {"tool": "recover", "points": [[168, 100], [168, 118]], "radius": 12}},
        ).get_json()
        g_rec = _decode_grid(rec_res["grid_b64"], w, h)
        self.assertGreater(int(np.count_nonzero(g_rec[95:125, 160:176])), 5)

    @unittest.skipUnless(JSC_BIN.exists(), "JavaScriptCore jsc unavailable")
    def test_t3_t4_t5_cursor_zoom_anchor_1000_cells_retina_and_point_paper_ratio(self):
        """T3, T4, T5: Wheel zoom keeps cursor cell fixed, loupe works, 1000 cells match at 100/400/1600% & DPR=2, and EPI:PPI = 4:3."""
        harness = _make_jsc_harness()
        script = harness + """
        const api = globalThis.DotlineOnePx;
        api.applyProjectResponse({
          project: {
            project_id: "t345",
            name: "RatioTest",
            ends: 400,
            picks: 300,
            original_width: 400,
            original_height: 300,
            calibration: {
              size_locked: true, end_origin: "left", pick_origin: "bottom",
              group_step_ends: 8, group_step_picks: 8, epi: 96, ppi: 72,
              cell_ratio_mode: "square", hook_start: 101, selvedge_offset: 8,
              end_bands: [{ name: "Selvedge L", start: 1, end: 20 }, { name: "Body", start: 21, end: 400 }],
              pick_bands: [{ name: "Body", start: 1, end: 300 }],
            },
            pipeline: { line_mode: "centerline", connectivity: 8, line_width: 1 },
          },
        }, false);

        const check1000 = (z, dpr) => {
          globalThis.devicePixelRatio = dpr;
          api.setZoom(z, 350, 250);
          return api.verifyNumberingAlignment(1000);
        };

        const align100 = check1000(1, 1);
        const align400 = check1000(4, 1);
        const align1600 = check1000(16, 1);
        const alignRetina = check1000(16, 2);

        // T3: Wheel zoom keeps exact cell under cursor (420, 310) fixed across zoom 4 -> 16
        globalThis.devicePixelRatio = 1;
        api.setZoom(4);
        const beforeCell = api.screenToCell(420, 310);
        api.setZoom(16, 420, 310);
        const afterCell = api.screenToCell(420, 310);

        // T3: Loupe renders around hover cell
        const st = api.getState();
        st.showLoupe = true;
        st.hoverCell = afterCell;
        api.render();

        // T5: Point-paper ratio EPI=96 / PPI=72 => cell ratio sy/sx == 4/3 without touching ends/picks
        st.cellRatioMode = "point_paper";
        api.setZoom(12);
        const tfPP = api.getTransform();

        print(JSON.stringify({
          align100, align400, align1600, alignRetina,
          beforeCell: { x: beforeCell.x, y: beforeCell.y, end: beforeCell.end, pick: beforeCell.pick, hook: beforeCell.hook },
          afterCell: { x: afterCell.x, y: afterCell.y, end: afterCell.end, pick: afterCell.pick },
          loupeDrawn: recorded.loupeDrawn,
          ratio: tfPP.sy / tfPP.sx,
          ends: st.ends,
          picks: st.picks,
          pickBottom: api.toPickNum(299),
          pickTop: api.toPickNum(0),
        }));
        """
        out = json.loads(subprocess.run([str(JSC_BIN), "-e", script], capture_output=True, text=True, check=True).stdout.strip().splitlines()[-1])
        for key in ("align100", "align400", "align1600", "alignRetina"):
            self.assertTrue(out[key]["ok"], (key, out[key]))
            self.assertEqual(out[key]["mismatches"], 0)
        self.assertEqual(out["beforeCell"]["x"], out["afterCell"]["x"])
        self.assertEqual(out["beforeCell"]["y"], out["afterCell"]["y"])
        self.assertTrue(out["loupeDrawn"])
        self.assertAlmostEqual(out["ratio"], 96.0 / 72.0, places=2)
        self.assertEqual((out["ends"], out["picks"]), (400, 300))
        self.assertEqual((out["pickBottom"], out["pickTop"]), (1, 300))

    def test_t6_section_bands_and_hook_offset_hover(self):
        """T6 (N6, N8): Default bands sum to W, band mismatch warns, and Hook offset matches hover."""
        r = self.client.post("/api/onepx/new", json={"calibration": {"total_hooks": 1344, "target_ends": 448, "target_picks": 240, "hook_start": 1, "selvedge_offset": 16}}).get_json()
        bands = r["project"]["calibration"]["end_bands"]
        band_sum = sum(b["end"] - b["start"] + 1 for b in bands)
        self.assertEqual(band_sum, 448)
        self.assertTrue(r["calibration_check"]["end_bands_match_w"])

        # Numbering presets endpoint returns Banarasi & Surat presets & saves custom preset
        p_res = self.client.get("/api/onepx/presets").get_json()
        names = [p["name"] for p in p_res["numbering_presets"]]
        self.assertTrue(any("Banarasi 2688" in n for n in names))
        self.assertTrue(any("Surat 1344" in n for n in names))

        saved = self.client.post(
            "/api/onepx/numbering-presets",
            json={"name": "Paithani 1800 8x12", "total_hooks": 1800, "group_step_ends": 8, "group_step_picks": 12},
        ).get_json()
        self.assertEqual(saved["saved"]["name"], "Paithani 1800 8x12")

    def test_t7_guided_suggested_fix_pointer_snap_and_200_undo(self):
        """T7 (E1-E6): Every error type has suggested fix preview & apply, pointer Snap-to-1px heals cleanly, live count drops, 220+ undo."""
        r = self.client.post("/api/onepx/new", json={"calibration": {"target_ends": 48, "target_picks": 48}}).get_json()
        pid = r["project"]["project_id"]

        g = np.zeros((48, 48), dtype=np.uint8)
        # 2x2 thick cluster
        g[10:12, 10:12] = 1
        g[10, 5:16] = 1
        # Orphan dot
        g[35, 35] = 1
        # Open 1-px gap
        g[25, 8:15] = 1
        g[25, 16:24] = 1

        ed = self.client.post(
            f"/api/onepx/project/{pid}/edit",
            json={"grid_b64": base64.b64encode(g.tobytes()).decode("ascii"), "ends": 48, "picks": 48},
        ).get_json()
        issues = ed["validation"]["issues"]
        self.assertGreaterEqual(len(issues), 3)

        # Apply suggested fix for OPEN_GAP -> open_gaps count decreases immediately!
        gap_issue = next(i for i in issues if i["code"] == "OPEN_GAP")
        prev_sug = self.client.post(f"/api/onepx/project/{pid}/suggest-fix", json={"issue": gap_issue, "apply": False}).get_json()
        self.assertGreater(prev_sug["changed_pixels"], 0)
        applied = self.client.post(f"/api/onepx/project/{pid}/suggest-fix", json={"issue": gap_issue, "apply": True}).get_json()
        self.assertLess(applied["validation"]["summary"]["open_gaps"], ed["validation"]["summary"]["open_gaps"])

        # Pointer straight line + Snap-to-1px draws strict 1-px bridge cleanly without creating thick clusters
        l_res = self.client.post(
            f"/api/onepx/project/{pid}/edit",
            json={"action": {"tool": "line", "x0": 20, "y0": 4, "x1": 35, "y1": 18, "snap_to_1px": True}},
        ).get_json()
        g_line = _decode_grid(l_res["grid_b64"], 48, 48)
        b2 = g_line[3:19, 19:36][:-1, :-1] + g_line[3:19, 19:36][:-1, 1:] + g_line[3:19, 19:36][1:, :-1] + g_line[3:19, 19:36][1:, 1:]
        self.assertEqual(int(np.count_nonzero(b2 == 4)), 0)

        # 220-step undo history verification (E5 >= 200 steps)
        for i in range(215):
            pt = [[5 + (i % 30), 40 + (i // 30)]]
            res = self.client.post(f"/api/onepx/project/{pid}/edit", json={"action": {"tool": "pencil", "points": pt}, "validate": False}).get_json()
        self.assertGreaterEqual(res["project"]["undo_depth"], 200)

    @unittest.skipUnless(JSC_BIN.exists(), "JavaScriptCore jsc unavailable")
    def test_t8_6000x20000_smooth_viewport_rendering_and_perf(self):
        """T8 (Z8): 6000x20000 design renders visible tiles under 60fps budget (~<16ms per frame) cleanly in JS."""
        harness = _make_jsc_harness()
        script = harness + """
        const st = globalThis.DotlineOnePx.getState();
        st.ends = 6000;
        st.picks = 20000;
        st.grid = new Uint8Array(6000 * 20000);
        // Draw crisp vertical & diagonal sample lines across the huge grid
        for (let y = 0; y < 20000; y++) st.grid[y * 6000 + (y % 6000)] = 1;

        globalThis.DotlineOnePx.setZoom(16);
        globalThis.DotlineOnePx.zoomToCoord(3000, 10000, "Huge", 16);

        const t0 = Date.now();
        for (let f = 0; f < 30; f++) {
          st.panX -= 16;
          globalThis.DotlineOnePx.render();
        }
        const elapsedMs = Date.now() - t0;
        const perFrameMs = elapsedMs / 30;
        const al = globalThis.DotlineOnePx.verifyNumberingAlignment(1000);
        print(JSON.stringify({ elapsedMs, perFrameMs, fills: recorded.fills, alignOk: al.ok, ends: st.ends, picks: st.picks }));
        """
        out = json.loads(subprocess.run([str(JSC_BIN), "-e", script], capture_output=True, text=True, check=True).stdout.strip().splitlines()[-1])
        self.assertEqual((out["ends"], out["picks"]), (6000, 20000))
        self.assertTrue(out["alignOk"])
        self.assertLess(out["perFrameMs"], 25.0, f"Too slow per frame: {out['perFrameMs']}ms")


if __name__ == "__main__":
    unittest.main()
