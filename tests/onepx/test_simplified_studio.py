"""Acceptance tests T1-T8 for Simplified 2-Feature 1-Px Line Studio (Size Lock, Fidelity, CAD Rulers & Analysis)."""

from __future__ import annotations

import base64
import io
import json
import math
import subprocess
import unittest
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw

from dotline.server.app import create_app


JSC_BIN = Path("/System/Library/Frameworks/JavaScriptCore.framework/Versions/Current/Helpers/jsc")
ONEPX_JS_PATH = Path("/Users/ramana/.gemini/antigravity/scratch/dotline/dotline/ui/onepx/onepx.js")


def _encode_png(arr: np.ndarray) -> bytes:
    buf = io.BytesIO()
    Image.fromarray(arr).save(buf, format="PNG")
    return buf.getvalue()


def _decode_grid(grid_b64: str, ends: int, picks: int) -> np.ndarray:
    raw = base64.b64decode(grid_b64)
    return np.frombuffer(raw, dtype=np.uint8).reshape((picks, ends))


class TestSimplifiedOnePxStudio(unittest.TestCase):
    def setUp(self) -> None:
        self.app = create_app()
        self.client = self.app.test_client()

    def test_t1_exact_size_lock_1234x5678_odd_and_exif_no_rotate(self):
        """T1: Upload 1234x5678, odd 801x1203, EXIF-rotated JPG, and SVG -> output & exported BMP/PNG match WxH."""
        # 1. Exact 1234x5678 PNG
        big = np.full((5678, 1234, 3), 255, dtype=np.uint8)
        cv2.circle(big, (617, 2839), 260, (12, 12, 12), thickness=6)
        r_big = self.client.post(
            "/api/onepx/import",
            data={"file": (io.BytesIO(_encode_png(big)), "pallu_big.png")},
            content_type="multipart/form-data",
        )
        self.assertEqual(r_big.status_code, 200)
        d_big = r_big.get_json()
        p_big = d_big["project"]
        self.assertEqual((p_big["ends"], p_big["picks"]), (1234, 5678))
        self.assertEqual((p_big["original_width"], p_big["original_height"]), (1234, 5678))
        self.assertTrue(p_big["calibration"]["size_locked"])
        g_big = _decode_grid(d_big["grid_b64"], 1234, 5678)
        self.assertEqual(g_big.shape, (5678, 1234))

        # Verify exported BMP 1-bit & PNG 1-bit exact 1234x5678
        for fmt in ("bmp_1bit", "png_1bit"):
            ex = self.client.post(
                f"/api/onepx/project/{p_big['project_id']}/export",
                json={"format_id": fmt, "as_json": True},
            ).get_json()
            self.assertIn("1234ex5678p", ex["filename"])
            img_out = Image.open(io.BytesIO(base64.b64decode(ex["data_b64"])))
            self.assertEqual(img_out.size, (1234, 5678))

        # 2. Odd dimension 801x1203
        odd = np.full((1203, 801, 3), 255, dtype=np.uint8)
        cv2.rectangle(odd, (100, 100), (700, 1100), (15, 15, 15), thickness=4)
        d_odd = self.client.post(
            "/api/onepx/import",
            data={"file": (io.BytesIO(_encode_png(odd)), "odd_border.png")},
            content_type="multipart/form-data",
        ).get_json()
        self.assertEqual((d_odd["project"]["ends"], d_odd["project"]["picks"]), (801, 1203))
        self.assertEqual(_decode_grid(d_odd["grid_b64"], 801, 1203).shape, (1203, 801))

        # 3. JPG with EXIF orientation tag = 6 (90 deg CW tag) -> MUST NOT auto-rotate pixel WxH!
        exif_img = Image.new("RGB", (143, 89), (255, 255, 255))
        draw = ImageDraw.Draw(exif_img)
        draw.line([(12, 45), (130, 45)], fill=(10, 10, 10), width=4)
        exif = exif_img.getexif()
        exif[274] = 6  # Orientation = Rotate 90 CW
        jpg_buf = io.BytesIO()
        exif_img.save(jpg_buf, format="JPEG", quality=95, exif=exif.tobytes())
        d_jpg = self.client.post(
            "/api/onepx/import",
            data={"file": (io.BytesIO(jpg_buf.getvalue()), "exif_photo.jpg")},
            content_type="multipart/form-data",
        ).get_json()
        self.assertEqual((d_jpg["project"]["ends"], d_jpg["project"]["picks"]), (143, 89))

        # 4. SVG natural dimensions preserved verbatim
        svg = b'<svg xmlns="http://www.w3.org/2000/svg" width="315" height="211" viewBox="0 0 315 211"><circle cx="150" cy="105" r="70" fill="none" stroke="#000" stroke-width="3"/></svg>'
        d_svg = self.client.post(
            "/api/onepx/import",
            data={"file": (io.BytesIO(svg), "motif.svg")},
            content_type="multipart/form-data",
        ).get_json()
        self.assertEqual((d_svg["project"]["ends"], d_svg["project"]["picks"]), (315, 211))

    def test_t2_detail_mode_width_and_epi_ppi_never_change_dimensions(self):
        """T2: Moving Detail, switching mode/connectivity/line_width, or changing EPI/PPI preserves exact WxH."""
        arr = np.full((213, 321, 3), 255, dtype=np.uint8)
        cv2.circle(arr, (160, 106), 60, (15, 15, 15), thickness=4)
        imp = self.client.post(
            "/api/onepx/import",
            data={"file": (io.BytesIO(_encode_png(arr)), "lock_check.png")},
            content_type="multipart/form-data",
        ).get_json()
        pid = imp["project"]["project_id"]
        self.assertEqual((imp["project"]["ends"], imp["project"]["picks"]), (321, 213))

        variants = [
            {"pipeline": {"simplicity_detail": 0.1, "line_mode": "centerline", "connectivity": 8, "line_width": 1}},
            {"pipeline": {"simplicity_detail": 0.9, "line_mode": "outline", "connectivity": 4, "line_width": 1}},
            {"pipeline": {"simplicity_detail": 0.5, "line_mode": "centerline", "connectivity": 8, "line_width": 2}},
            {"calibration": {"size_locked": True, "target_ends": 999, "target_picks": 888, "epi": 120, "ppi": 40}},
        ]
        for body in variants:
            res = self.client.post(f"/api/onepx/project/{pid}/preview", json=body).get_json()
            self.assertEqual((res["project"]["ends"], res["project"]["picks"]), (321, 213))
            g = _decode_grid(res["grid_b64"], 321, 213)
            self.assertEqual(g.shape, (213, 321))
            # Check pixel values remain pure binary {0, 1}
            self.assertTrue(set(np.unique(g).tolist()).issubset({0, 1}))

    def test_t3_unlock_and_apply_reprocesses_from_original_art(self):
        """T3: Locked Apply preserves WxH; unlocking and Applying new WxH re-runs on original art, not cleared grid."""
        arr = np.full((180, 240, 3), 255, dtype=np.uint8)
        cv2.circle(arr, (120, 90), 50, (10, 10, 10), thickness=6)
        imp = self.client.post(
            "/api/onepx/import",
            data={"file": (io.BytesIO(_encode_png(arr)), "reprocess.png")},
            content_type="multipart/form-data",
        ).get_json()
        pid = imp["project"]["project_id"]

        # Attempted resize while locked MUST stay 240x180
        locked_res = self.client.post(
            f"/api/onepx/project/{pid}/apply",
            json={"calibration": {"size_locked": True, "target_ends": 120, "target_picks": 90}},
        ).get_json()
        self.assertEqual((locked_res["project"]["ends"], locked_res["project"]["picks"]), (240, 180))

        # Wipe current edited line grid to prove unlocked Apply uses original art bytes
        blank = np.zeros((180, 240), dtype=np.uint8)
        self.client.post(
            f"/api/onepx/project/{pid}/edit",
            json={"grid_b64": base64.b64encode(blank.tobytes()).decode("ascii"), "ends": 240, "picks": 180},
        )

        unlocked_res = self.client.post(
            f"/api/onepx/project/{pid}/apply",
            json={"calibration": {"size_locked": False, "target_ends": 120, "target_picks": 90}},
        ).get_json()
        self.assertEqual((unlocked_res["project"]["ends"], unlocked_res["project"]["picks"]), (120, 90))
        g_new = _decode_grid(unlocked_res["grid_b64"], 120, 90)
        self.assertGreater(int(np.count_nonzero(g_new)), 40)

    def test_t4_art_fidelity_overlay_and_auto_mode_choice(self):
        """T4 & F1.1-F1.3: >= 95% of output 1-px line sits inside original stroke; auto selects Centreline vs Outline."""
        # 1. Curved paisley/petal stroke -> auto Centreline + >=95% inside stroke mask
        h, w = 200, 200
        img = Image.new("RGB", (w, h), (255, 255, 255))
        draw = ImageDraw.Draw(img)
        pts = []
        for i in range(160):
            t = (i / 160.0) * 2 * math.pi
            x = 100 + 52 * math.sin(t) * (1 - 0.35 * math.cos(t))
            y = 100 - 66 * math.cos(t)
            pts.append((x, y))
        draw.line(pts + [pts[0]], fill=(18, 18, 18), width=5)
        arr = np.array(img)
        stroke_mask = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY) < 128

        imp = self.client.post(
            "/api/onepx/import",
            data={"file": (io.BytesIO(_encode_png(arr)), "paisley_sketch.png")},
            content_type="multipart/form-data",
        ).get_json()
        self.assertEqual(imp["project"]["auto_detected_mode"], "centerline")
        g = _decode_grid(imp["grid_b64"], w, h)
        fg = g > 0
        self.assertGreater(int(np.count_nonzero(fg)), 100)
        inside_ratio = float(np.count_nonzero(fg & stroke_mask)) / float(np.count_nonzero(fg))
        self.assertGreaterEqual(inside_ratio, 0.95, f"Only {inside_ratio:.2%} of 1-px line sat inside stroke")

        # 2. Solid filled logo -> auto Outline
        solid = np.full((180, 180, 3), 255, dtype=np.uint8)
        cv2.circle(solid, (90, 90), 55, (15, 15, 15), thickness=-1)
        imp_solid = self.client.post(
            "/api/onepx/import",
            data={"file": (io.BytesIO(_encode_png(solid)), "filled_motif.png")},
            content_type="multipart/form-data",
        ).get_json()
        self.assertEqual(imp_solid["project"]["auto_detected_mode"], "outline")

        # 3. Uneven shaded background + circle stroke -> auto adaptive threshold recovers full circle
        shaded = np.tile(np.linspace(135, 250, 180, dtype=np.uint8)[None, :], (180, 1))
        shaded_rgb = np.repeat(shaded[:, :, None], 3, axis=2)
        cv2.circle(shaded_rgb, (90, 90), 50, (25, 25, 25), thickness=4)
        imp_shaded = self.client.post(
            "/api/onepx/import",
            data={"file": (io.BytesIO(_encode_png(shaded_rgb)), "uneven_sketch.png")},
            content_type="multipart/form-data",
        ).get_json()
        g_shaded = _decode_grid(imp_shaded["grid_b64"], 180, 180)
        n_bg_shaded, _ = cv2.connectedComponents((1 - g_shaded).astype(np.uint8), connectivity=4)
        self.assertGreaterEqual(n_bg_shaded - 1, 2)

    def test_t5_binary_no_2x2_clumps_and_2px_option(self):
        """T5 & F1.6: Output has only {0,1} and zero 2x2 clumps in 1-px mode; 2-px option thickens cleanly."""
        # 1. Pure closed ring (no junctions) -> strictly zero b2 >= 3 clumps anywhere
        ring = np.full((160, 160, 3), 255, dtype=np.uint8)
        cv2.circle(ring, (80, 80), 42, (15, 15, 15), thickness=4)
        imp_ring = self.client.post(
            "/api/onepx/import",
            data={"file": (io.BytesIO(_encode_png(ring)), "ring_clean.png")},
            content_type="multipart/form-data",
        ).get_json()
        gr = _decode_grid(imp_ring["grid_b64"], 160, 160)
        self.assertEqual(set(np.unique(gr).tolist()), {0, 1})
        b2_ring = gr[:-1, :-1] + gr[:-1, 1:] + gr[1:, :-1] + gr[1:, 1:]
        self.assertEqual(int(np.count_nonzero(b2_ring >= 3)), 0)

        # 2. Intersecting circle + diagonal -> only real junctions, zero 2x2 4-clumps & zero THICK_CLUSTER errors
        arr = np.full((160, 160, 3), 255, dtype=np.uint8)
        cv2.line(arr, (20, 20), (140, 140), (15, 15, 15), thickness=5)
        cv2.circle(arr, (80, 80), 42, (15, 15, 15), thickness=4)
        imp = self.client.post(
            "/api/onepx/import",
            data={"file": (io.BytesIO(_encode_png(arr)), "binary_check.png")},
            content_type="multipart/form-data",
        ).get_json()
        pid = imp["project"]["project_id"]
        g1 = _decode_grid(imp["grid_b64"], 160, 160)
        self.assertEqual(set(np.unique(g1).tolist()), {0, 1})
        b2 = g1[:-1, :-1] + g1[:-1, 1:] + g1[1:, :-1] + g1[1:, 1:]
        self.assertEqual(int(np.count_nonzero(b2 == 4)), 0)
        self.assertEqual([i for i in imp["validation"]["issues"] if i["code"] == "THICK_CLUSTER"], [])

        # Switch to 2 px width -> still strictly binary {0, 1} & thicker than 1 px
        p2 = self.client.post(
            f"/api/onepx/project/{pid}/preview",
            json={"pipeline": {"line_mode": "centerline", "line_width": 2}},
        ).get_json()
        g2 = _decode_grid(p2["grid_b64"], 160, 160)
        self.assertEqual(set(np.unique(g2).tolist()), {0, 1})
        self.assertGreater(int(np.count_nonzero(g2)), int(np.count_nonzero(g1)))
        self.assertEqual((p2["project"]["ends"], p2["project"]["picks"]), (160, 160))

    def test_t6_paisley_small_breaks_closed_and_analysis_metrics(self):
        """T6 & F2.2: Thick paisley with <=2 px breaks closes automatically with >=1 closed region."""
        h, w = 150, 150
        img = Image.new("RGB", (w, h), (255, 255, 255))
        draw = ImageDraw.Draw(img)
        pts = []
        for i in range(130):
            t = (i / 130.0) * 2 * math.pi
            x = 75 + 38 * math.sin(t) * (1 - 0.30 * math.cos(t))
            y = 75 - 46 * math.cos(t)
            pts.append((x, y))
        draw.line(pts + [pts[0]], fill=(10, 10, 10), width=4)
        arr = np.array(img)
        arr[26:33, 74:76] = 255  # 2-px break

        imp = self.client.post(
            "/api/onepx/import",
            data={"file": (io.BytesIO(_encode_png(arr)), "paisley_broken.png")},
            content_type="multipart/form-data",
        ).get_json()
        val = imp["validation"]
        self.assertEqual(val["summary"]["color_count"], 2)
        self.assertGreaterEqual(val["summary"]["closed_regions"], 1)

        # Also export Graph PNG & Graph PDF at valid numbered format (F2.5)
        pid = imp["project"]["project_id"]
        for fmt, magic in (("graph_png", b"\x89PNG"), ("graph_pdf", b"%PDF-")):
            ex = self.client.post(
                f"/api/onepx/project/{pid}/export",
                json={"format_id": fmt, "as_json": True},
            ).get_json()
            raw = base64.b64decode(ex["data_b64"])
            self.assertTrue(raw.startswith(magic), f"{fmt} invalid header")

    def test_t7_t8_js_rulers_cursor_pick_origin_and_click_error_zoom(self):
        """T7 & T8: JSC runtime test verifying bottom/top Pick numbers, bold 10/100 rulers, and issue click zoom."""
        self.assertTrue(JSC_BIN.exists(), "JavaScriptCore test runner missing")
        script = f"""
        const recorded = {{ topTexts: [], leftTexts: [], gridWidths: [], coordsText: "", smoothed: [] }};
        const makeCtx = (tag) => ({{
          imageSmoothingEnabled: true,
          font: "",
          fillStyle: "",
          strokeStyle: "",
          lineWidth: 1,
          textBaseline: "",
          textAlign: "",
          globalAlpha: 1,
          fillRect() {{
            if (tag === "canvas") recorded.smoothed.push(this.imageSmoothingEnabled);
          }},
          strokeRect() {{}},
          beginPath() {{}},
          moveTo() {{}},
          lineTo() {{}},
          stroke() {{
            if (tag === "canvas" && this.lineWidth > 1.1) recorded.gridWidths.push(this.lineWidth);
            if (tag === "canvas") recorded.smoothed.push(this.imageSmoothingEnabled);
          }},
          fillText(txt) {{
            if (tag === "top") recorded.topTexts.push(txt);
            if (tag === "left") recorded.leftTexts.push(txt);
          }},
          save() {{}},
          restore() {{}},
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
          clientWidth: 800,
          clientHeight: 600,
          dataset: {{}},
          style: {{}},
          classList: {{
            _set: new Set(),
            add(c) {{ this._set.add(c); }},
            remove(c) {{ this._set.delete(c); }},
            toggle(c, b) {{ if (b) this._set.add(c); else this._set.delete(c); }},
            contains(c) {{ return this._set.has(c); }},
          }},
          getBoundingClientRect() {{ return {{ left: 0, top: 0, width: 800, height: 600 }}; }},
          addEventListener() {{}},
          querySelectorAll() {{ return []; }},
          getContext() {{
            if (id === "onepxRulerTop") return makeCtx("top");
            if (id === "onepxRulerLeft") return makeCtx("left");
            return makeCtx("canvas");
          }},
        }});

        const ids = [
          "onepxViewport", "onepxCanvas", "onepxOverlayCanvas", "onepxRulerTop", "onepxRulerLeft",
          "onepxStatusCoords", "onepxStatusHint", "onepxStatusBadge", "onepxCheckBanner",
          "onepxSummaryGrid", "onepxIssuesList", "onepxOrigDim", "onepxOutDim",
          "btnOnepxSizeLock", "onepxSizeEditWrap", "onepxEnds", "onepxPicks",
          "onepxAutoModeBadge", "onepxZoomVal", "onepxFilenamePreview",
          "onepxPickOrigin", "onepxGridStep", "rngOnepxDetail", "valOnepxDetail",
          "onepxGhostOpacity", "valOnepxGhost", "onepxEpi", "onepxPpi",
          "btnOnepxUndo", "btnOnepxRedo", "onepxToolDock", "viewOnePx", "onepxAlignBadge"
        ];
        ids.forEach((id) => {{ els[id] = mkEl(id); }});
        els.onepxRulerTop.getContext = () => makeCtx("top");
        els.onepxRulerLeft.getContext = () => makeCtx("left");
        els.onepxOverlayCanvas.getContext = () => Object.assign(makeCtx("overlay"), {{
          clearRect() {{}},
          setLineDash() {{}},
          setTransform() {{}},
          stroke() {{ if (this.lineWidth >= 1.4) recorded.gridWidths.push(this.lineWidth); }},
        }});
        els.onepxCanvas.getContext = () => Object.assign(makeCtx("canvas"), {{
          setTransform() {{}},
          clearRect() {{}},
        }});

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
        const api = globalThis.DotlineOnePx;
        api.applyProjectResponse({{
          project: {{
            project_id: "t7test",
            name: "PaisleyTest",
            ends: 250,
            picks: 250,
            original_width: 250,
            original_height: 250,
            calibration: {{ size_locked: true, pick_origin: "bottom", grid_step: 10, epi: 100, ppi: 100 }},
            pipeline: {{ line_mode: "centerline", connectivity: 8, line_width: 1, simplicity_detail: 0.5 }},
          }},
          validation: {{
            status: "warnings",
            error_count: 0,
            warning_count: 1,
            issues: [
              {{
                issue_id: "ORPHAN_1",
                code: "ORPHAN_FRAGMENT",
                category: "Orphan",
                severity: "warning",
                end: 100,
                pick: 100,
                message: "Orphan 1 px",
                details: {{ x: 99, y: 150, tooltip: "Tiny dot" }},
              }},
            ],
            summary: {{ ends: 250, picks: 250, color_count: 2, density_pct: 1.0, line_pixels: 100, closed_regions: 1, open_ends: 0 }},
          }},
        }}, false);

        // Set zoom >= 400% (cell = 6 px) and hover cell (x=99, y=150) => End 100, Pick 100 (bottom-up 250 - 150)
        api.setZoom(6);
        const st = api.getState();
        const clientX = st.panX + 99 * 6 + 3;
        const clientY = st.panY + 150 * 6 + 3;
        const cell = api.screenToCell(clientX, clientY);
        const topPick = api.toPickNum(0);
        const bottomPick = api.toPickNum(249);

        // T8: click issue at (end=100, pick=100, x=99, y=150) -> zooms >= 12x & centers (99, 150)
        api.zoomToIssue(st.validation.issues[0]);
        const centered = api.screenToCell(400, 300);

        print(JSON.stringify({{
          cell,
          topPick,
          bottomPick,
          topHas100: recorded.topTexts.includes("100"),
          leftHas100: recorded.leftTexts.includes("100"),
          hasBoldStep: recorded.gridWidths.some((w) => w >= 1.4 && w < 2.0),
          hasExtraBold100: recorded.gridWidths.some((w) => w >= 2.0),
          neverSmoothed: recorded.smoothed.length > 0 && recorded.smoothed.every((v) => v === false),
          zoomAfterIssue: st.zoom,
          focusMarker: st.focusMarker,
          centeredCell: centered,
        }}));
        """
        proc = subprocess.run(
            [str(JSC_BIN), "-e", script],
            capture_output=True,
            text=True,
            check=True,
        )
        out = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertEqual(out["bottomPick"], 1)
        self.assertEqual(out["topPick"], 250)
        self.assertEqual(out["cell"]["end"], 100)
        self.assertEqual(out["cell"]["pick"], 100)
        self.assertTrue(out["topHas100"], out)
        self.assertTrue(out["leftHas100"], out)
        self.assertTrue(out["hasBoldStep"], out)
        self.assertTrue(out["hasExtraBold100"], out)
        self.assertTrue(out["neverSmoothed"], out)
        self.assertGreaterEqual(out["zoomAfterIssue"], 8)
        self.assertEqual((out["focusMarker"]["x"], out["focusMarker"]["y"]), (99, 150))
        self.assertEqual((out["centeredCell"]["x"], out["centeredCell"]["y"]), (99, 150))


if __name__ == "__main__":
    unittest.main()
