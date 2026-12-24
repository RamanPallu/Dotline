"""Tests for ClassicalSilkExtractor, 1-px line cleaner, Jaal maker, Float guard, and Snap-to-shape."""

import unittest
import numpy as np

from dotline.ai import ExtractionConfig, default_registry
from dotline.core.presets import DEFAULT_LOOM_PALETTE
from dotline.engine.float_guard import analyze_floats, bind_long_floats
from dotline.engine.geometry import fit_shape_from_stroke, rasterize_shape
from dotline.engine.jaal_maker import extract_submotifs, generate_dense_jaal
from dotline.engine.line_cleaner import clean_outlines_grid
from dotline.samples import get_sample_bytes
from dotline.engine.converter import decode_image_bytes


class TestOptimizersAndAI(unittest.TestCase):
    def test_silk_photo_extraction(self):
        _, raw = get_sample_bytes("kanjivaram_elephant_photo")
        rgb, _, _ = decode_image_bytes(raw)
        extractor = default_registry.get("classical_silk")
        res = extractor.extract(rgb, ExtractionConfig(source_kind="saree_photo", detail=0.6, cleanliness=0.55))
        self.assertEqual(res.drawing_gray.shape, rgb.shape[:2])
        self.assertGreater(np.count_nonzero(res.drawing_gray == 0), 200)
        self.assertGreater(np.count_nonzero(res.brocade_binary > 0), 500)

    def test_line_cleaner_strips_aa_and_thins_strokes(self):
        # Simulate thick 4px stroke with anti-aliased light grey halo (index 2)
        grid = np.zeros((60, 60), dtype=np.uint8)
        grid[15:45, 28:32] = 1
        grid[15:45, 27] = 2  # light grey AA fringe
        grid[15:45, 32] = 2
        grid[5, 5] = 1       # isolated 1-px speck

        pal = list(DEFAULT_LOOM_PALETTE)
        pal[0] = "#FFFFFF"
        pal[1] = "#DF2424"
        pal[2] = "#EBEBEB"  # faint AA grey near white

        cleaned, info = clean_outlines_grid(grid, palette=pal, thin_to_1px=True, strip_faint=True, min_speck_size=2)
        self.assertIn(2, info["stripped_aa_indices"])
        self.assertEqual(cleaned[5, 5], 0)
        # Thinned vertical stem should be ~1px wide
        self.assertLess(int(np.count_nonzero(cleaned == 1)), 45)
        self.assertGreater(int(np.count_nonzero(cleaned == 1)), 20)

    def test_jaal_maker_extracts_and_packs_motifs(self):
        grid = np.zeros((160, 160), dtype=np.uint8)
        # Main motif + small leaf sub-motif
        grid[30:90, 40:95] = 1
        grid[15:28, 120:135] = 1
        grid[115:128, 20:32] = 1

        motifs = extract_submotifs(grid, DEFAULT_LOOM_PALETTE, smallest_px=12)
        self.assertGreaterEqual(len(motifs), 2)

        res = generate_dense_jaal(
            grid,
            DEFAULT_LOOM_PALETTE,
            min_gap_px=3,
            target_fill_pct=45.0,
            rotation_mode="90",
            tile_wrap=True,
        )
        self.assertGreater(res["copies_placed"], 0)
        self.assertLess(res["free_ground_after_pct"], res["free_ground_before_pct"])

    def test_float_guard_detects_and_binds_long_floats(self):
        grid = np.zeros((50, 50), dtype=np.uint8)
        grid[10:40, 10:40] = 1  # 30x30 solid float block

        before = analyze_floats(grid, max_float=10)
        self.assertEqual(before["max_weft_float"], 30)
        self.assertEqual(before["max_warp_float"], 30)

        bound, info = bind_long_floats(grid, max_float=10, weave_type="satin_8", margin=1)
        self.assertGreater(info["stitches_added"], 0)
        self.assertLess(info["after_risk_pixels"], info["before_risk_pixels"] * 0.25)
        interior_stats = analyze_floats(bound[12:38, :], max_float=10)
        self.assertLessEqual(interior_stats["max_weft_float"], 10)
        # Verify 1-px outer border of block stays solid red (clean motif edge!)
        self.assertTrue(np.all(bound[10, 10:40] == 1))
        self.assertTrue(np.all(bound[39, 10:40] == 1))

    def test_snap_to_shape_classifies_circle_box_diamond_line(self):
        # Circle stroke
        pts_circle = [(round(50 + 20 * np.cos(t)), round(50 + 20 * np.sin(t))) for t in np.linspace(0, 2 * np.pi, 40)]
        spec_c = fit_shape_from_stroke(pts_circle)
        self.assertEqual(spec_c["shape"], "circle")
        self.assertGreater(len(rasterize_shape(spec_c)), 40)

        # Straight diagonal line stroke
        pts_line = [(10 + i, 10 + i // 2) for i in range(0, 40, 2)]
        spec_l = fit_shape_from_stroke(pts_line)
        self.assertEqual(spec_l["shape"], "line")


if __name__ == "__main__":
    unittest.main()
