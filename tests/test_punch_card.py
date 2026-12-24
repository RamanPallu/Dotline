"""Tests for the dedicated Single-Line CAD Punch Card converter and API."""

import io
import unittest
import numpy as np
from PIL import Image, ImageDraw

from dotline.core.loom import LoomSpec
from dotline.engine.punch_card import build_punch_card_project, extract_single_line_punch_card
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

    def test_punch_card_project_and_api_end_to_end(self):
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

        prev = client.post(
            "/api/punch-card/preview",
            json={
                "upload_id": upload_id,
                "fit_hooks": 600,
                "dot_mode": "dotted_2",
                "clarity": 0.65,
                "cleanliness": 0.55,
            },
        )
        self.assertEqual(prev.status_code, 200)
        pdata = prev.get_json()
        self.assertEqual(pdata["width"], 600)
        self.assertEqual(pdata["height"], 300)
        self.assertGreater(pdata["diagnostics"]["punched_dots"], 200)

        conv = client.post(
            "/api/punch-card/convert",
            json={
                "upload_id": upload_id,
                "fit_hooks": 600,
                "dot_mode": "dotted_2",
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
