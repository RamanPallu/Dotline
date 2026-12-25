"""Export purity, project roundtrip, API routes, and 4000x12000 scale tests (T7, T9, X1-X6, Q1)."""

from __future__ import annotations

import io
import time
import unittest

import numpy as np
from PIL import Image, ImageDraw

from dotline.onepx.exporter import export_onepx_file, load_onepx_project
from dotline.onepx.models import GuideSpec, OnePxCalibration, OnePxProject, PipelineConfig
from dotline.server import create_app


class TestExportAndScale(unittest.TestCase):
    def test_t7_exported_bmps_binary_and_exact_dimensions(self):
        """T7 & X1-X6: BMP 1-bit & 8-bit contain only 2 indices, exact ends x picks, auto-naming, TIFF DPI, SVG, .onepx."""
        grid = np.zeros((48, 64), dtype=np.uint8)
        grid[10:38, 12] = 1
        grid[10:38, 50] = 1
        grid[10, 12:51] = 1
        grid[38, 12:51] = 1
        cal = OnePxCalibration(epi=192, ppi=60, target_ends=64, target_picks=48, total_hooks=600)
        cfg = PipelineConfig(line_mode="centerline")
        guides = GuideSpec(selvedge_ends=4, border_ends=20)
        proj = OnePxProject(name="Temple Border", grid=grid, calibration=cal, pipeline=cfg, guides=guides)

        # BMP 1-bit
        raw1, name1, mime1 = export_onepx_file(proj, "bmp_1bit", dpi=192)
        self.assertEqual(name1, "Temple_Border_64x48_192x60_centerline.bmp")
        self.assertEqual(mime1, "image/bmp")
        im1 = Image.open(io.BytesIO(raw1))
        self.assertEqual(im1.size, (64, 48))
        self.assertLessEqual(len(np.unique(np.array(im1))), 2)

        # BMP 8-bit indexed
        raw8, name8, _ = export_onepx_file(proj, "bmp_8bit")
        im8 = Image.open(io.BytesIO(raw8))
        self.assertEqual(im8.mode, "P")
        self.assertEqual(im8.size, (64, 48))
        self.assertEqual(set(np.unique(np.array(im8)).tolist()), {0, 1})

        # PNG 1-bit & TIFF with DPI metadata & SVG
        raw_png, name_png, _ = export_onepx_file(proj, "png_1bit", tile_cols=2, tile_rows=1, include_guides=True)
        self.assertEqual(name_png, "Temple_Border_128x48_192x60_centerline.png")
        im_png = Image.open(io.BytesIO(raw_png))
        self.assertEqual(im_png.size, (128, 48))

        raw_tif, _, _ = export_onepx_file(proj, "tiff", dpi=192, tiff_compression="lzw")
        im_tif = Image.open(io.BytesIO(raw_tif))
        self.assertEqual(im_tif.size, (64, 48))
        self.assertEqual(round(im_tif.info["dpi"][0]), 192)

        raw_svg, name_svg, _ = export_onepx_file(proj, "svg")
        self.assertTrue(name_svg.endswith(".svg"))
        self.assertIn(b"<svg", raw_svg)

        # .onepx.dotline project save/load roundtrip
        raw_proj, name_proj, _ = export_onepx_file(proj, "onepx_project")
        self.assertEqual(name_proj, "Temple_Border.onepx.dotline")
        loaded = load_onepx_project(raw_proj)
        self.assertEqual(loaded.name, "Temple Border")
        self.assertTrue(np.array_equal(loaded.grid, proj.grid))
        self.assertEqual(loaded.guides.border_ends, 20)

    def test_t9_4000x12000_background_job_nonblocking(self):
        """T9: 4000 x 12000 px pallu image processes via background job without blocking HTTP."""
        app = create_app()
        client = app.test_client()

        # Draw sparse crisp motif on a 400x1200 image then scale target to 4000x12000
        img = Image.new("RGB", (400, 1200), (255, 255, 255))
        draw = ImageDraw.Draw(img)
        draw.rectangle([40, 60, 360, 1140], outline=(0, 0, 0), width=4)
        draw.ellipse([100, 400, 300, 800], outline=(0, 0, 0), width=4)
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        buf.seek(0)

        up = client.post(
            "/api/onepx/import",
            data={"file": (buf, "large_pallu.png")},
            content_type="multipart/form-data",
        )
        self.assertEqual(up.status_code, 200)
        pid = up.get_json()["project"]["project_id"]

        t0 = time.monotonic()
        apply_res = client.post(
            f"/api/onepx/project/{pid}/apply",
            json={
                "async": True,
                "calibration": {
                    "total_hooks": 4000,
                    "epi": 192,
                    "ppi": 72,
                    "target_ends": 4000,
                    "target_picks": 12000,
                    "aspect_correction": False,
                },
                "pipeline": {"line_mode": "centerline", "connectivity": 8, "remove_background": False},
            },
        )
        elapsed_submit = time.monotonic() - t0
        self.assertEqual(apply_res.status_code, 200)
        self.assertLess(elapsed_submit, 1.0, "Async job submit blocked too long")
        data = apply_res.get_json()
        self.assertEqual(data["mode"], "async")
        job_id = data["job_id"]

        # Poll job completion
        for _ in range(120):
            st = client.get(f"/api/onepx/jobs/{job_id}").get_json()
            if st["status"] in ("done", "error"):
                break
            time.sleep(0.1)

        self.assertEqual(st["status"], "done", st.get("error"))
        self.assertEqual(st["result"]["project"]["ends"], 4000)
        self.assertEqual(st["result"]["project"]["picks"], 12000)

    def test_onepx_routes_and_frontend_assets(self):
        app = create_app()
        client = app.test_client()
        for route in ["/static/onepx/onepx.css", "/static/onepx/onepx.js", "/static/onepx/canvas_worker.js", "/api/onepx/presets"]:
            r = client.get(route)
            self.assertEqual(r.status_code, 200, f"Failed {route}")


if __name__ == "__main__":
    unittest.main()
