"""Tests for LoomSpec weave math and Weave-Ready / Miniature resizers."""

import unittest
import numpy as np

from dotline.core.loom import LoomSpec, recommend_jacquard_hooks
from dotline.core.project import DotlineProject
from dotline.engine.resizer import resize_grid


class TestLoomAndResizer(unittest.TestCase):
    def test_weave_as_seen_math_matches_video_densities(self):
        # 192 EPI x 60 PPI at 7 in -> 1344 ends; 1:1 image weaves ~420 picks
        loom = LoomSpec(epi=192, ppi=60, cloth_width_in=7.0)
        w, h = loom.target_grid_size(1000, 1000, proportion_mode="weave_as_seen")
        self.assertEqual(w, 1344)
        self.assertEqual(h, 420)

        calc = loom.calculate_cloth(w, h)
        self.assertEqual(calc.cloth_width_in, 7.0)
        self.assertEqual(calc.cloth_height_in, 7.0)
        self.assertEqual(calc.recommended_hooks, 1344)

    def test_hook_recommendation_boundaries(self):
        self.assertEqual(recommend_jacquard_hooks(400), 400)
        self.assertEqual(recommend_jacquard_hooks(601), 800)
        self.assertEqual(recommend_jacquard_hooks(1344), 1344)
        self.assertEqual(recommend_jacquard_hooks(1500), 2400)

    def test_miniature_resize_preserves_1px_outlines(self):
        # Create a 120x120 1-px outline box + diagonal stroke
        grid = np.zeros((120, 120), dtype=np.uint8)
        grid[20, 20:100] = 1
        grid[99, 20:100] = 1
        grid[20:100, 20] = 1
        grid[20:100, 99] = 1
        for i in range(20, 100):
            grid[i, i] = 1

        resized = resize_grid(grid, 60, 45, method="miniature")
        self.assertEqual(resized.shape, (45, 60))
        # Ensure lines did not drop out and remain thin (<= 30% density)
        active = int(np.count_nonzero(resized == 1))
        self.assertGreater(active, 60)
        self.assertLess(active, 450)

    def test_weave_ready_resize_keeps_exact_indices(self):
        grid = np.zeros((40, 40), dtype=np.uint8)
        grid[10:30, 10:30] = 3
        resized = resize_grid(grid, 80, 60, method="weave_ready")
        self.assertEqual(resized.shape, (60, 80))
        self.assertEqual(set(np.unique(resized).tolist()), {0, 3})


if __name__ == "__main__":
    unittest.main()
