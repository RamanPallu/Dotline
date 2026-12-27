"""Tests for the dedicated Single-Line CAD Punch Card converter, AI shape fitter, and API."""

import base64
import io
import pathlib
import subprocess
import unittest
import numpy as np
from PIL import Image, ImageDraw

from dotline.ai.shape_fitter import ShapeFitConfig, SmartCurveShapeFitter
from dotline.engine.punch_card import extract_single_line_punch_card
from dotline.onepx.dot2line import polish_dotted_to_smooth_1px
from dotline.server import create_app


class TestSingleLinePunchCard(unittest.TestCase):
    def _make_dense_sketch_rgb(self) -> np.ndarray:
        img = Image.new("RGB", (360, 180), (236, 234, 228))
        draw = ImageDraw.Draw(img)
        ink = (25, 25, 28)
        # Diagonal border + horizontal border + dense flower petals
        draw.line([(20, 160), (220, 20)], fill=ink, width=3)
        draw.line([(160, 90), (340, 90)], fill=ink, width=3)
        for k in range(12):
            ang = k * (np.pi * 2 / 12)
            x2 = 90 + int(np.cos(ang) * 45)
            y2 = 85 + int(np.sin(ang) * 45)
            draw.line([(90, 85), (x2, y2)], fill=ink, width=2)
        draw.ellipse([65, 60, 115, 110], outline=ink, width=3)
        return np.array(img, dtype=np.uint8)

    def test_dotted_and_continuous_modes_preserve_diagonals_and_curves(self):
        rgb = self._make_dense_sketch_rgb()
        cont, diag_c = extract_single_line_punch_card(rgb, 600, 300, dot_mode="continuous")
        dot2, diag_d2 = extract_single_line_punch_card(rgb, 600, 300, dot_mode="dotted_2")
        dot3, diag_d3 = extract_single_line_punch_card(rgb, 600, 300, dot_mode="dotted_3")

        self.assertEqual(cont.shape, (300, 600))
        self.assertEqual(set(np.unique(cont).tolist()), {0, 1})
        self.assertEqual(set(np.unique(dot2).tolist()), {0, 1})

        # Dotted 2 punches roughly half of continuous 1-px skeleton cells; dotted 3 fewer still
        self.assertGreater(diag_d2["punched_dots"], diag_c["punched_dots"] * 0.35)
        self.assertLess(diag_d2["punched_dots"], diag_c["punched_dots"] * 0.65)
        self.assertLess(diag_d3["punched_dots"], diag_d2["punched_dots"])

    def test_ai_shape_fitter_heals_collinear_gaps_without_merging_parallel_strokes(self):
        skel = np.zeros((80, 100), dtype=bool)
        # Broken horizontal line with a 5-px collinear gap (cols 42..46)
        skel[20, 15:42] = True
        skel[20, 47:75] = True

        # Two parallel horizontal lines 4px apart (should NOT merge across y=45..49)
        skel[45, 20:70] = True
        skel[49, 20:70] = True

        fitter = SmartCurveShapeFitter()
        res = fitter.fit(skel, config=ShapeFitConfig(enabled=True, max_gap_px=8, fit_strength=0.6))

        self.assertGreaterEqual(res.gaps_bridged, 1)
        # Gap at row 20 cols 42..46 is bridged
        self.assertTrue(np.all(res.skeleton[20, 20:70]))
        # Parallel lines remain cleanly separated (empty rows 46..48)
        self.assertFalse(np.any(res.skeleton[46:49, 25:65]))

    def test_punch_card_shape_fit_toggle_and_api_diagnostics(self):
        app = create_app()
        client = app.test_client()

        rgb = self._make_dense_sketch_rgb()
        buf = io.BytesIO()
        Image.fromarray(rgb).save(buf, format="PNG")
        buf.seek(0)

        up = client.post(
            "/api/upload",
            data={"file": (buf, "dense_floral.png")},
            content_type="multipart/form-data",
        )
        self.assertEqual(up.status_code, 200)
        upload_id = up.get_json()["upload_id"]

        # With auto_shape_fit disabled
        raw_prev = client.post(
            "/api/punch-card/preview",
            json={"upload_id": upload_id, "fit_hooks": 600, "auto_shape_fit": False},
        ).get_json()
        self.assertEqual(raw_prev["diagnostics"]["shape_model_id"], "none")
        self.assertEqual(raw_prev["diagnostics"]["gaps_bridged"], 0)

        # With auto_shape_fit enabled
        prev = client.post(
            "/api/punch-card/preview",
            json={
                "upload_id": upload_id,
                "fit_hooks": 600,
                "dot_mode": "dotted_2",
                "clarity": 0.65,
                "cleanliness": 0.55,
                "auto_shape_fit": True,
                "max_gap_px": 8,
                "shape_fit_strength": 0.65,
            },
        )
        self.assertEqual(prev.status_code, 200)
        pdata = prev.get_json()
        self.assertEqual(pdata["width"], 600)
        self.assertEqual(pdata["height"], 300)
        self.assertEqual(pdata["diagnostics"]["shape_model_id"], "smart_curve_ml")
        self.assertGreater(pdata["diagnostics"]["shapes_refined"], 0)

        conv = client.post(
            "/api/punch-card/convert",
            json={
                "upload_id": upload_id,
                "fit_hooks": 600,
                "dot_mode": "dotted_2",
                "auto_shape_fit": True,
            },
        )
        self.assertEqual(conv.status_code, 200)
        proj = conv.get_json()["project"]
        self.assertEqual(proj["source_kind"], "punch_card")
        pid = proj["project_id"]

        for fmt in ["bmp_1bit", "bmp_8bit", "jpg_cloth", "wif", "ep_card"]:
            exp = client.post(f"/api/project/{pid}/export", json={"format_id": fmt, "as_json": True})
            self.assertEqual(exp.status_code, 200)
            self.assertGreater(exp.get_json()["size_bytes"], 50)

    def test_polish_dotted_to_smooth_1px_in_punch_card(self):
        h, w = 80, 100
        dots = np.zeros((h, w), dtype=np.uint8)
        # Dotted bend + L-corner micro-cluster
        for x in (10, 12, 13, 15, 17, 19, 21, 22, 24):
            dots[14, x] = 1
        for y in (16, 18, 20, 22, 24):
            dots[y, 24] = 1
        # Parallel 2-px apart dotted lines (y=40 and y=42)
        for x in range(12, 61, 2):
            dots[40, x] = 1
            dots[42, x] = 1
        # Dotted circle center (74, 42) radius 14
        for deg in range(0, 360, 12):
            px = int(round(74 + 14 * np.cos(np.deg2rad(deg))))
            py = int(round(42 + 14 * np.sin(np.deg2rad(deg))))
            dots[py, px] = 1

        # 1. Direct polish helper produces strict 1-px (max_line_width=1, 0 2x2, 0 thick clumps, parallel separate)
        pol = polish_dotted_to_smooth_1px(
            np.where(dots > 0, np.uint8(0), np.uint8(255)),
            smooth_strength=0.45,
            strip_l_corners=True,
            connectivity=8,
        )
        self.assertTrue(pol["ok"], pol)
        rep = pol["report"]
        self.assertEqual(rep["blocks_2x2"], 0)
        self.assertEqual(rep["non_junction_thick_pixels"], 0)
        self.assertEqual(rep["max_line_width"], 1)
        self.assertEqual(rep["strokes_merged"], 0)
        self.assertFalse(np.any(pol["grid"][41, 12:61] > 0))

        # 2. Through Flask Punch Card API (/api/upload -> /api/punch-card/preview -> /api/punch-card/convert)
        app = create_app()
        client = app.test_client()
        bmp_buf = io.BytesIO()
        Image.fromarray(np.where(dots > 0, np.uint8(0), np.uint8(255)), mode="L").convert("1").save(bmp_buf, format="BMP")
        bmp_buf.seek(0)
        up = client.post("/api/upload", data={"file": (bmp_buf, "dotted_test.bmp")}, content_type="multipart/form-data")
        self.assertEqual(up.status_code, 200)
        uid = up.get_json()["upload_id"]

        # Exact size smooth 1-px continuous + 4-way check + scaled 120x96 check
        prev = client.post(
            "/api/punch-card/preview",
            json={
                "upload_id": uid,
                "target_width": w,
                "target_height": h,
                "dot_mode": "continuous",
                "polish_dotted": True,
                "dot_smooth_strength": 0.45,
                "strip_l_corners": True,
                "dot_connectivity": 8,
            },
        )
        self.assertEqual(prev.status_code, 200)
        pdata = prev.get_json()
        diag = pdata["diagnostics"]
        self.assertTrue(diag["polish_dotted"])
        self.assertIsNone(diag["polish_warning"])
        self.assertEqual(diag["polish_report"]["blocks_2x2"], 0)
        self.assertEqual(diag["polish_report"]["non_junction_thick_pixels"], 0)
        self.assertEqual(diag["shape_model_id"], "dot2line_polish_1px")

        prev_scaled = client.post(
            "/api/punch-card/preview",
            json={
                "upload_id": uid,
                "target_width": 120,
                "target_height": 96,
                "dot_mode": "continuous",
                "polish_dotted": True,
                "dot_connectivity": 4,
            },
        ).get_json()
        self.assertEqual(prev_scaled["width"], 120)
        self.assertEqual(prev_scaled["height"], 96)
        self.assertEqual(prev_scaled["diagnostics"]["polish_report"]["blocks_2x2"], 0)

        # Solid non-dotted sketch with polish_dotted=True gracefully falls back with clear warning
        solid_buf = io.BytesIO()
        Image.fromarray(self._make_dense_sketch_rgb()).save(solid_buf, format="PNG")
        solid_buf.seek(0)
        up_solid = client.post("/api/upload", data={"file": (solid_buf, "sketch.png")}, content_type="multipart/form-data")
        suid = up_solid.get_json()["upload_id"]
        prev_solid = client.post(
            "/api/punch-card/preview",
            json={"upload_id": suid, "fit_hooks": 400, "polish_dotted": True},
        ).get_json()
        self.assertFalse(prev_solid["diagnostics"]["polish_dotted"])
        self.assertIsNotNone(prev_solid["diagnostics"]["polish_warning"])

    def test_punch_card_polish_ui_placed_below_fit_to_jacquard(self):
        root = pathlib.Path("/Users/ramana/.gemini/antigravity/scratch/dotline")
        html = (root / "dotline" / "ui" / "index.html").read_text(encoding="utf-8")
        pos_fit = html.index("2 · Fit to Jacquard CAD Card")
        pos_polish = html.index("2b · Polish Dotted → Smooth 1-Px")
        pos_shape = html.index("3 · AI Shape Fit &amp; Gap Heal")
        self.assertLess(pos_fit, pos_polish)
        self.assertLess(pos_polish, pos_shape)
        for eid in (
            "chkPunchPolishDotted",
            "rngPunchDotSmooth",
            "chkPunchStripLCorners",
            "punchDotConnGroup",
            "btnPunchPolishDotted",
            "punchPolishReport",
        ):
            self.assertIn(eid, html)


if __name__ == "__main__":
    unittest.main()
