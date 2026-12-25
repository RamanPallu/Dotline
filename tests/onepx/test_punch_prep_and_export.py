"""Automated tests for Silk Saree Weaver Graph Printing & Jacquard Punch-Card Auto-Prep."""

from __future__ import annotations

import base64
import csv
import io
import unittest
import zipfile

import cv2
import numpy as np
from PIL import Image

from dotline.formats.ep_io import parse_ep_card
from dotline.onepx.models import OnePxCalibration, PipelineConfig
from dotline.onepx.punch_prep import (
    analyze_punch_card_metrics,
    export_piano_punch_script_csv,
    extract_guide_masks,
    guide_to_punching_graph,
    improve_for_graph_and_punch,
    recommend_card_spec,
    render_four_panel_cad_sheet,
    render_interweaving_simulation,
    render_punched_card_plates,
    render_weaver_punch_graph_sheet,
)
from dotline.server.app import create_app


def _encode_png(arr: np.ndarray) -> bytes:
    buf = io.BytesIO()
    Image.fromarray(arr).save(buf, format="PNG")
    return buf.getvalue()


class TestPunchPrepAndExports(unittest.TestCase):
    def setUp(self) -> None:
        self.app = create_app()
        self.client = self.app.test_client()

    def test_card_spec_recommendation_and_metrics(self) -> None:
        self.assertEqual(recommend_card_spec(100, 0)["hooks"], 120)
        self.assertEqual(recommend_card_spec(220, 0)["hooks"], 240)
        self.assertEqual(recommend_card_spec(500, 600)["hooks"], 600)
        self.assertEqual(recommend_card_spec(1200, 1344)["hooks"], 1344)

        grid = np.zeros((10, 16), dtype=np.uint8)
        grid[2, 3:7] = 1
        grid[3, 3:7] = 1  # Duplicate consecutive card
        cal = OnePxCalibration(target_ends=16, target_picks=10, epi=192, ppi=60)
        metrics = analyze_punch_card_metrics(grid, cal)
        self.assertEqual(metrics["total_cards"], 10)
        self.assertEqual(metrics["active_cards"], 2)
        self.assertEqual(metrics["blank_cards"], 8)
        self.assertEqual(metrics["duplicate_consecutive_cards"], 7)  # 6 zero-pair gaps + row 2->3
        self.assertEqual(metrics["total_holes"], 8)
        self.assertEqual(metrics["max_weft_float"], 4)

    def test_improve_for_graph_and_punch_1px_rules_and_size_lock(self) -> None:
        h, w = 64, 64
        g = np.zeros((h, w), dtype=np.uint8)
        # Closed rectangular loop with a 2-px break on bottom edge
        g[10, 10:40] = 1
        g[40, 10:24] = 1
        g[40, 27:40] = 1
        g[10:41, 10] = 1
        g[10:41, 40] = 1
        # Introduce an isolated 1-px wobble bump on top edge (y=10 -> y=9 at x=25)
        g[10, 25] = 0
        g[9, 25] = 1
        # Introduce an orphan 2-px stray speck and a 2-px spur
        g[5, 5:7] = 1
        g[8:10, 15] = 1

        cal = OnePxCalibration(target_ends=w, target_picks=h, epi=192, ppi=60)
        pipe = PipelineConfig(line_width=1, connectivity=8, min_fragment_len=3, max_spur_len=3, gap_bridge_px=3)

        improved, stats = improve_for_graph_and_punch(g, cal, pipe)
        self.assertEqual(improved.shape, (h, w))
        self.assertTrue(set(np.unique(improved)).issubset({0, 1}))
        self.assertGreaterEqual(stats["jaggies_smoothed"], 1)
        self.assertEqual(improved[9, 25], 0)
        self.assertEqual(improved[10, 25], 1)
        self.assertEqual(int(improved[5, 5:7].sum()), 0)
        self.assertEqual(stats["open_gaps_after"], 0)
        self.assertLessEqual(stats["issues_after"], stats["issues_before"])

    def test_improve_2px_pattern_optional_float_binding(self) -> None:
        h, w = 48, 64
        g = np.zeros((h, w), dtype=np.uint8)
        g[18:22, 10:36] = 1  # Long horizontal float > 8 picks/ends

        cal = OnePxCalibration(target_ends=w, target_picks=h)
        pipe = PipelineConfig(line_width=2, connectivity=8)

        bound_grid, stats = improve_for_graph_and_punch(
            g, cal, pipe, auto_bind_long_floats=True, max_float_len=8, bind_weave="satin_8"
        )
        self.assertEqual(bound_grid.shape, (h, w))
        self.assertTrue(set(np.unique(bound_grid)).issubset({0, 1}))
        self.assertGreater(stats["floats_bound"], 0)

    def test_weaver_graph_card_plates_and_piano_csv_direct(self) -> None:
        h, w = 18, 32
        g = np.zeros((h, w), dtype=np.uint8)
        g[4, 4:24] = 1
        g[14, 6:18] = 1
        cal = OnePxCalibration(target_ends=w, target_picks=h, total_hooks=240, pick_origin="bottom")

        pdf_bytes = render_weaver_punch_graph_sheet(g, cal, title="Test_Banarasi", fmt="pdf")
        self.assertTrue(pdf_bytes.startswith(b"%PDF"))

        png_bytes = render_weaver_punch_graph_sheet(g, cal, title="Test_Banarasi", fmt="png")
        im = Image.open(io.BytesIO(png_bytes))
        self.assertGreater(im.width, w)
        self.assertGreater(im.height, h)

        card_pdf = render_punched_card_plates(g, cal, max_cards=10, fmt="pdf")
        self.assertTrue(card_pdf.startswith(b"%PDF"))

        card_svg = render_punched_card_plates(g, cal, max_cards=10, fmt="svg").decode("utf-8")
        self.assertIn("<svg", card_svg)
        self.assertIn("Card #1", card_svg)
        self.assertIn('fill="#17201b"', card_svg)

        csv_bytes = export_piano_punch_script_csv(g, cal).decode("utf-8")
        rows = list(csv.reader(io.StringIO(csv_bytes)))
        self.assertEqual(
            rows[0],
            ["Card_No", "Pick_No", "Holes_Count", "Card_Spec", "Matrix_Positions_Row_Col", "Hook_Numbers"],
        )
        self.assertEqual(len(rows), 1 + h)
        # pick_origin="bottom": Card #1 is Pick 1 (bottom row y=17), while Pick 4 (y=14) has 12 holes
        self.assertEqual(rows[1][1], "1")
        self.assertEqual(rows[4][1], "4")
        self.assertEqual(rows[4][2], "12")

    def test_flask_routes_improve_punch_and_all_new_exports(self) -> None:
        h, w = 64, 96
        canvas = np.full((h, w, 3), 255, dtype=np.uint8)
        cv2.circle(canvas, (48, 32), 20, (0, 0, 0), 2)

        imp = self.client.post(
            "/api/onepx/import",
            data={"file": (io.BytesIO(_encode_png(canvas)), "saree_card_test.png")},
            content_type="multipart/form-data",
        )
        self.assertEqual(imp.status_code, 200)
        imp_data = imp.get_json()
        pid = imp_data["project"]["project_id"]
        self.assertEqual((imp_data["project"]["ends"], imp_data["project"]["picks"]), (w, h))
        self.assertIn("punch_summary", imp_data)
        self.assertIn("card_spec", imp_data["punch_summary"])

        # Improve for Graph & Card endpoint preserves locked WxH and supports Undo
        fix_res = self.client.post(
            f"/api/onepx/project/{pid}/improve-punch",
            json={"auto_bind_long_floats": False, "apply": True},
        )
        self.assertEqual(fix_res.status_code, 200)
        fix_data = fix_res.get_json()
        self.assertEqual((fix_data["project"]["ends"], fix_data["project"]["picks"]), (w, h))
        self.assertIn("punch_improvement", fix_data)
        self.assertTrue(fix_data["project"]["can_undo"])

        # Verify all new research-backed exports through /export route
        for fmt_id, check_fn in [
            ("weaver_graph_pdf", lambda b: b.startswith(b"%PDF")),
            ("weaver_graph_png", lambda b: Image.open(io.BytesIO(b)).format == "PNG"),
            ("card_plates_pdf", lambda b: b.startswith(b"%PDF")),
            ("card_plates_svg", lambda b: b"<svg" in b and b"Card #1" in b),
            ("cad_4panel_pdf", lambda b: b.startswith(b"%PDF")),
            ("cad_4panel_png", lambda b: Image.open(io.BytesIO(b)).width == 1754),
            ("interweave_png", lambda b: Image.open(io.BytesIO(b)).format == "PNG"),
            ("interweave_pdf", lambda b: b.startswith(b"%PDF")),
            ("punch_script_csv", lambda b: b"Card_No,Pick_No,Holes_Count" in b),
            ("wif", lambda b: b"[WIF]" in b and b"[LIFTPLAN]" in b),
        ]:
            res = self.client.post(
                f"/api/onepx/project/{pid}/export",
                json={"format_id": fmt_id, "weave_id": "damask_twill_3_1", "sss_scale": 1, "as_json": True},
            )
            self.assertEqual(res.status_code, 200, fmt_id)
            raw = base64.b64decode(res.get_json()["data_b64"])
            self.assertTrue(check_fn(raw), fmt_id)

        # Round-trip .ep electronic Jacquard card export
        ep_res = self.client.post(
            f"/api/onepx/project/{pid}/export",
            json={"format_id": "ep_card", "as_json": True},
        )
        self.assertEqual(ep_res.status_code, 200)
        ep_raw = base64.b64decode(ep_res.get_json()["data_b64"])
        ep_proj = parse_ep_card(ep_raw)
        self.assertEqual((ep_proj.width, ep_proj.height), (w, h))

        # Verify Guide -> Punch Graph weave conversion preserves locked WxH and updates undo stack
        pg_res = self.client.post(
            f"/api/onepx/project/{pid}/punch-graph",
            json={"weave_id": "saree_brocade_5", "sss_scale": 2, "apply_to_canvas": True},
        )
        self.assertEqual(pg_res.status_code, 200)
        pg_data = pg_res.get_json()
        self.assertEqual((pg_data["project"]["ends"], pg_data["project"]["picks"]), (w, h))
        self.assertGreater(pg_data["punch_graph"]["closed_interior_pixels"], 0)
        self.assertEqual(pg_data["punch_graph"]["punch_ends"], w * 2)

        # Verify complete bundle ZIP now also ships Weaver Graph, Punched Cards, 4-Panel Plate, and Piano Script
        zip_res = self.client.post(
            f"/api/onepx/project/{pid}/export",
            json={"format_id": "all_zip", "as_json": True},
        )
        self.assertEqual(zip_res.status_code, 200)
        with zipfile.ZipFile(io.BytesIO(base64.b64decode(zip_res.get_json()["data_b64"]))) as zf:
            names = zf.namelist()
            self.assertTrue(any(n.endswith("_weaver_graph.pdf") for n in names), names)
            self.assertTrue(any(n.endswith("_punched_cards.pdf") for n in names), names)
            self.assertTrue(any(n.endswith("_cad_4panel.pdf") for n in names), names)
            self.assertTrue(any(n.endswith("_piano_punch_script.csv") for n in names), names)

    def test_guide_to_punching_graph_damask_sss_48_ends_and_4panel_sheet(self) -> None:
        """ResearchGate 287534005: 16x16 Guide -> 48x48 SSS 3/1-1/3 Damask Punching Graph + 4-Panel CAD Plate."""
        g = np.zeros((16, 16), dtype=np.uint8)
        g[3:13, 3] = 1
        g[3:13, 12] = 1
        g[3, 3:13] = 1
        g[12, 3:13] = 1

        outline_m, interior_m, figure_m = extract_guide_masks(g, cad_fill_mode="4-way")
        self.assertGreater(int(interior_m.sum()), 40)
        self.assertTrue(np.all(figure_m[4:12, 4:12]))

        # SSS 3x scaling turns 16x16 guide -> 48x48 ends x picks punching graph (matching Fig. 3d 48-ends)
        punch48, pinfo = guide_to_punching_graph(
            g, weave_id="damask_twill_3_1", scale_ends=3, scale_picks=3, cad_fill_mode="4-way"
        )
        self.assertEqual(punch48.shape, (48, 48))
        self.assertTrue(set(np.unique(punch48)).issubset({0, 1}))
        self.assertLessEqual(pinfo["max_warp_float"], 6)
        self.assertLessEqual(pinfo["max_weft_float"], 6)

        cal = OnePxCalibration(target_ends=16, target_picks=16, total_hooks=120, epi=96, ppi=96)
        iw_png = render_interweaving_simulation(punch48, cal, max_ends=48, max_picks=48, fmt="png")
        iw_im = Image.open(io.BytesIO(iw_png))
        self.assertGreater(iw_im.width, 400)

        plate_pdf = render_four_panel_cad_sheet(
            g, cal, weave_id="damask_twill_3_1", scale_factor=3, title="SSS_Damask_48", fmt="pdf"
        )
        self.assertTrue(plate_pdf.startswith(b"%PDF"))

        plate_png = render_four_panel_cad_sheet(
            g, cal, weave_id="saree_brocade_5", scale_factor=1, title="Saree_Brocade", fmt="png"
        )
        self.assertEqual(Image.open(io.BytesIO(plate_png)).size, (1754, 1240))


if __name__ == "__main__":
    unittest.main()
