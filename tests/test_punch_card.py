"""Tests for the dedicated Single-Line CAD Punch Card converter, AI shape fitter, and API."""

import io
import unittest
import numpy as np
from PIL import Image, ImageDraw

from dotline.ai.shape_fitter import ShapeFitConfig, SmartCurveShapeFitter
from dotline.engine.punch_card import extract_single_line_punch_card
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


if __name__ == "__main__":
    unittest.main()
