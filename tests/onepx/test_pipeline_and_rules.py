"""Acceptance & unit tests for 1-Px Line Studio pipeline and hard rules (T1, T2, T4, T5, T6, T8, R1-R8)."""

from __future__ import annotations

import io
import math
import unittest

import cv2
import numpy as np
from PIL import Image, ImageDraw

from dotline.onepx.calibration import (
    build_repeat_tile_block,
    find_broken_seam_joins,
    render_woven_aspect_image,
)
from dotline.onepx.editing import cad_flood_fill_test
from dotline.onepx.models import OnePxCalibration, PipelineConfig
from dotline.onepx.pipeline import run_onepx_pipeline
from dotline.onepx.validator import validate_onepx_grid


def _png_bytes(rgb: np.ndarray) -> bytes:
    buf = io.BytesIO()
    Image.fromarray(rgb, mode="RGB").save(buf, format="PNG")
    return buf.getvalue()


class TestOnePxPipelineAndRules(unittest.TestCase):
    def test_t1_thick_circle_to_strict_1px_ring(self):
        """T1: A 5-px-thick circle -> single closed 1-px ring, no 2x2 clusters, no gaps."""
        img = Image.new("RGB", (140, 140), (255, 255, 255))
        draw = ImageDraw.Draw(img)
        draw.ellipse([25, 25, 115, 115], outline=(0, 0, 0), width=5)

        cal = OnePxCalibration(total_hooks=1400, epi=100, ppi=100, target_ends=140, target_picks=140, aspect_correction=False)
        cfg = PipelineConfig(line_mode="centerline", connectivity=8, cad_fill_mode="4-way", remove_background=False)
        res = run_onepx_pipeline(_png_bytes(np.array(img)), cal, cfg)
        grid = res["grid"]

        self.assertEqual(set(np.unique(grid).tolist()), {0, 1})
        # Zero 2x2 clusters with >=3 pixels (R1)
        b2 = grid[:-1, :-1] + grid[:-1, 1:] + grid[1:, :-1] + grid[1:, 1:]
        self.assertEqual(int(np.count_nonzero(b2 >= 3)), 0)

        # Single closed loop -> 1 foreground component, 0 open endpoints, 2 ground regions (outside + inside)
        n_fg, _ = cv2.connectedComponents(grid, connectivity=8)
        self.assertEqual(n_fg - 1, 1)
        n_bg, _ = cv2.connectedComponents((1 - grid).astype(np.uint8), connectivity=4)
        self.assertEqual(n_bg - 1, 2)

        report = validate_onepx_grid(grid, cal, cfg)
        self.assertEqual(report.status, "cad_ready", report.issues)

    def test_t2_paisley_with_small_breaks_closes_after_gap_bridging(self):
        """T2: A hand-drawn paisley sketch with <=2 px breaks closes cleanly after gap bridging."""
        h, w = 140, 140
        img = Image.new("RGB", (w, h), (255, 255, 255))
        draw = ImageDraw.Draw(img)
        pts = []
        for i in range(120):
            t = (i / 120.0) * 2 * math.pi
            x = 70 + 36 * math.sin(t) * (1 - 0.32 * math.cos(t))
            y = 70 - 44 * math.cos(t)
            pts.append((x, y))
        draw.line(pts + [pts[0]], fill=(15, 15, 15), width=2)
        arr = np.array(img)
        # Carve exact 2-px horizontal breaks along top/bottom arcs of the paisley outline
        arr[23:31, 69:71] = 255
        arr[110:118, 69:71] = 255

        cal = OnePxCalibration(total_hooks=1400, epi=100, ppi=100, target_ends=140, target_picks=140, aspect_correction=False)
        cfg = PipelineConfig(line_mode="centerline", gap_bridge_px=2, enable_gap_bridge=True, remove_background=False)
        res = run_onepx_pipeline(_png_bytes(arr), cal, cfg)
        grid = res["grid"]

        # Closed paisley creates enclosed ground region (exterior + interior >= 2)
        n_bg, _ = cv2.connectedComponents((1 - grid).astype(np.uint8), connectivity=4)
        self.assertGreaterEqual(n_bg - 1, 2)

    def test_t4_filled_logo_outline_mode_non_touching_inner_outer(self):
        """T4: Filled logo in OUTLINE mode -> inner and outer contours, each 1 px, not touching."""
        img = Image.new("RGB", (140, 140), (255, 255, 255))
        draw = ImageDraw.Draw(img)
        draw.rectangle([20, 20, 120, 120], fill=(10, 10, 10))
        draw.rectangle([48, 48, 92, 92], fill=(255, 255, 255))

        cal = OnePxCalibration(epi=100, ppi=100, target_ends=140, target_picks=140, aspect_correction=False)
        cfg = PipelineConfig(
            line_mode="outline",
            connectivity=8,
            cad_fill_mode="4-way",
            remove_background=False,
            separate_touching_lines=False,
        )
        res = run_onepx_pipeline(_png_bytes(np.array(img)), cal, cfg)
        grid = res["grid"]

        # Must have 2 separate 1-px contour components (outer square & inner square), not touching
        n_fg, _ = cv2.connectedComponents(grid, connectivity=8)
        self.assertEqual(n_fg - 1, 2)
        b2 = grid[:-1, :-1] + grid[:-1, 1:] + grid[1:, :-1] + grid[1:, 1:]
        self.assertEqual(int(np.count_nonzero(b2 >= 3)), 0)

    def test_t5_seamless_repeat_vine_joins_across_edges_in_3x3_preview(self):
        """T5: Seamless repeat mode joins vine crossing right edge cleanly onto left edge in 3x3 preview."""
        w, h = 100, 100
        img = Image.new("RGB", (w, h), (255, 255, 255))
        draw = ImageDraw.Draw(img)
        # Draw a thick sinusoidal vine wrapping from x=0..w across edge
        pts = [(x, 50 + 18 * math.sin(2 * math.pi * x / w)) for x in range(w + 1)]
        draw.line(pts, fill=(0, 0, 0), width=3)

        cal = OnePxCalibration(
            epi=100, ppi=100, target_ends=w, target_picks=h,
            aspect_correction=False, seamless_repeat=True, repeat_type="straight",
        )
        cfg = PipelineConfig(line_mode="centerline", connectivity=8, remove_background=False)
        res = run_onepx_pipeline(_png_bytes(np.array(img)), cal, cfg)
        grid = res["grid"]

        broken = find_broken_seam_joins(grid, repeat_type="straight")
        self.assertEqual(broken, [])

        tiled_row = build_repeat_tile_block(grid, repeat_type="straight", cols=3, rows=1)
        n_fg_row, _ = cv2.connectedComponents(tiled_row, connectivity=8)
        self.assertEqual(n_fg_row - 1, 1)

        tiled = build_repeat_tile_block(grid, repeat_type="straight", cols=3, rows=3)
        self.assertEqual(tiled.shape, (300, 300))
        # Each of the 3 tiled rows forms 1 continuous horizontal vine across all 3 columns
        n_fg, _ = cv2.connectedComponents(tiled, connectivity=8)
        self.assertEqual(n_fg - 1, 3)

    def test_t6_aspect_correction_circle_round_in_woven_preview(self):
        """T6: With EPI 96 / PPI 72, a circle in artwork looks round in Woven Preview."""
        img = Image.new("RGB", (240, 240), (255, 255, 255))
        draw = ImageDraw.Draw(img)
        draw.ellipse([30, 30, 210, 210], outline=(0, 0, 0), width=4)

        cal = OnePxCalibration(epi=96, ppi=72, target_ends=192, target_picks=144, aspect_correction=True)
        cfg = PipelineConfig(line_mode="centerline", remove_background=False)
        res = run_onepx_pipeline(_png_bytes(np.array(img)), cal, cfg, auto_fit_height=True)
        grid = res["grid"]
        self.assertEqual(grid.shape, (144, 192))

        woven_rgb = render_woven_aspect_image(grid, epi=96, ppi=72)
        dark = woven_rgb[:, :, 0] < 128
        ys, xs = np.nonzero(dark)
        box_w = int(xs.max() - xs.min() + 1)
        box_h = int(ys.max() - ys.min() + 1)
        self.assertLessEqual(abs(box_w - box_h), 3, f"Expected round circle in woven preview, got {box_w}x{box_h}")

    def test_t8_flood_fill_leak_prevention_4way_and_8way(self):
        """T8: Closed outlines block leaks for chosen CAD fill mode (4-way vs 8-way)."""
        img = Image.new("RGB", (100, 100), (255, 255, 255))
        draw = ImageDraw.Draw(img)
        draw.polygon([(50, 15), (85, 50), (50, 85), (15, 50)], outline=(0, 0, 0), width=3)

        cal = OnePxCalibration(epi=100, ppi=100, target_ends=100, target_picks=100, aspect_correction=False)

        # 8-connected line blocks 4-way fill
        cfg_4fill = PipelineConfig(line_mode="centerline", connectivity=8, cad_fill_mode="4-way", remove_background=False)
        g8 = run_onepx_pipeline(_png_bytes(np.array(img)), cal, cfg_4fill)["grid"]
        fill4 = cad_flood_fill_test(g8, 50, 50, cad_fill_mode="4-way")
        self.assertFalse(fill4["leaked_to_border"])
        self.assertGreater(fill4["filled_pixels"], 500)

        # 4-connected line blocks 8-way fill without leaking diagonally!
        cfg_8fill = PipelineConfig(line_mode="centerline", connectivity=4, cad_fill_mode="8-way", remove_background=False)
        g4 = run_onepx_pipeline(_png_bytes(np.array(img)), cal, cfg_8fill)["grid"]
        fill8 = cad_flood_fill_test(g4, 50, 50, cad_fill_mode="8-way")
        self.assertFalse(fill8["leaked_to_border"])
        self.assertGreater(fill8["filled_pixels"], 500)

    def test_svg_import_vector_mode_and_determinism(self):
        """SVG import + vector mode (P3d) + Q4 determinism."""
        svg = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><circle cx="50" cy="50" r="30"/></svg>'
        cal = OnePxCalibration(epi=100, ppi=100, target_ends=120, target_picks=120, aspect_correction=False)
        cfg = PipelineConfig(line_mode="vector", connectivity=8, cad_fill_mode="4-way")
        r1 = run_onepx_pipeline(svg, cal, cfg, file_ext=".svg")
        r2 = run_onepx_pipeline(svg, cal, cfg, file_ext=".svg")
        self.assertTrue(np.array_equal(r1["grid"], r2["grid"]))
        self.assertGreater(int(np.count_nonzero(r1["grid"])), 40)


if __name__ == "__main__":
    unittest.main()
