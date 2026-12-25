"""Validator, Auto-Fix, Calibration, and Manual Editing tests (T3, L4, L6, V1-V3, E2-E3)."""

from __future__ import annotations

import unittest

import numpy as np

from dotline.onepx.calibration import apply_mirror_symmetry, check_calibration_rules
from dotline.onepx.editing import apply_manual_tool_action
from dotline.onepx.models import OnePxCalibration, OnePxProject, PipelineConfig
from dotline.onepx.validator import (
    auto_fix_onepx_grid,
    render_closed_region_preview,
    validate_onepx_grid,
)


class TestValidatorAndCalibration(unittest.TestCase):
    def test_t3_parallel_lines_spacing_validator(self):
        """T3: Two parallel lines 1 px apart -> flagged as TOO_CLOSE_LINES when S = 2."""
        grid = np.zeros((40, 60), dtype=np.uint8)
        grid[10, 5:50] = 1
        grid[12, 5:50] = 1  # Row 11 is empty -> 1 empty pixel between lines

        cal = OnePxCalibration(epi=100, ppi=100, target_ends=60, target_picks=40, total_hooks=600)

        # S = 1 -> valid
        rep1 = validate_onepx_grid(grid, cal, PipelineConfig(min_spacing_px=1))
        self.assertFalse(any(i.code == "TOO_CLOSE_LINES" for i in rep1.issues))

        # S = 2 -> flagged
        rep2 = validate_onepx_grid(grid, cal, PipelineConfig(min_spacing_px=2))
        spacing_issues = [i for i in rep2.issues if i.code == "TOO_CLOSE_LINES"]
        self.assertGreater(len(spacing_issues), 0)

    def test_validator_catches_and_autofixes_issues(self):
        """V1 & V2: Catch thick block, orphan, spur, open gap, small region, and auto-fix."""
        grid = np.zeros((50, 50), dtype=np.uint8)
        # Thick 2x2 spot + spur
        grid[10:12, 10:12] = 1
        grid[11, 12:25] = 1
        grid[12:14, 18] = 1  # 2-px spur (< M=4)
        # Orphan 2-px dot (< N=3)
        grid[5, 5:7] = 1
        # Open gap of 1 empty pixel
        grid[30, 10:20] = 1
        grid[30, 21:31] = 1
        # Tiny 2x2 interior pocket (area 4 < A=6)
        grid[35:39, 35:39] = 1
        grid[36:38, 36:38] = 0

        cal = OnePxCalibration(epi=100, ppi=100, target_ends=50, target_picks=50, total_hooks=500)
        cfg = PipelineConfig(connectivity=8, cad_fill_mode="4-way", min_fragment_len=3, max_spur_len=4, gap_bridge_px=2, min_region_area=6)
        rep = validate_onepx_grid(grid, cal, cfg)
        codes = {i.code for i in rep.issues}
        self.assertTrue({"THICK_CLUSTER", "ORPHAN_FRAGMENT", "SHORT_SPUR", "OPEN_GAP", "SMALL_REGION"}.issubset(codes), codes)

        fixed = auto_fix_onepx_grid(grid, cal, cfg)
        rep_after = validate_onepx_grid(fixed, cal, cfg)
        self.assertEqual(rep_after.status, "cad_ready", rep_after.issues)

        # Region preview returns crisp RGB image
        rgb = render_closed_region_preview(fixed, cad_fill_mode="4-way")
        self.assertEqual(rgb.shape, (50, 50, 3))

    def test_l4_hook_repeat_and_border_body_sync(self):
        """L4: Warn on non-divisible hook widths and unsynced Border-Body picks."""
        cal = OnePxCalibration(total_hooks=1344, target_ends=500, target_picks=150, body_repeat_picks=100)
        chk = check_calibration_rules(cal)
        self.assertFalse(chk["divides_evenly"])
        self.assertGreater(len(chk["nearest_valid_ends"]), 0)
        self.assertFalse(chk["border_body_synced"])
        self.assertIsNotNone(chk["hook_warning"])
        self.assertIsNotNone(chk["sync_warning"])

    def test_l6_mirror_symmetry_odd_and_even_widths(self):
        """L6: Mirror symmetry preserves exact 1-px centerline on odd widths."""
        grid = np.zeros((11, 11), dtype=np.uint8)
        grid[2:9, 2] = 1
        grid[2, 2:6] = 1  # touches center col 5
        mir = apply_mirror_symmetry(grid, "h")
        self.assertEqual(int(mir[2, 5]), 1)
        self.assertEqual(int(mir[5, 8]), int(mir[5, 2]))

    def test_e2_e3_manual_tools_and_100plus_undo(self):
        """E2 & E3: Bezier, ellipse, selection move/rotate 90, and 110-step undo/redo."""
        proj = OnePxProject(name="ToolTest", calibration=OnePxCalibration(target_ends=60, target_picks=60))
        proj.grid = apply_manual_tool_action(proj.grid, {"tool": "ellipse", "cx": 30, "cy": 30, "rx": 12, "ry": 8})
        self.assertGreater(int(np.count_nonzero(proj.grid)), 20)

        proj.grid = apply_manual_tool_action(proj.grid, {"tool": "bezier", "x0": 5, "y0": 5, "cx1": 15, "cy1": 25, "cx2": 35, "cy2": 5, "x1": 45, "y1": 20})
        proj.grid = apply_manual_tool_action(proj.grid, {"tool": "selection", "x0": 20, "y0": 20, "x1": 40, "y1": 40, "op": "rot90"})

        # Verify 110 undo/redo steps work cleanly
        for step in range(110):
            proj.push_undo()
            proj.grid[0, step % 60] = 1
        self.assertEqual(len(proj.undo_stack), 110)
        for _ in range(110):
            self.assertTrue(proj.undo())
        for _ in range(110):
            self.assertTrue(proj.redo())


if __name__ == "__main__":
    unittest.main()
