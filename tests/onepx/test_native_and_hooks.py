"""Tests for Native C11 CAD Engine (`dl_core`), 1/2/3-px symmetric patterns,
uncompressed `.dlraw` & raw tile endpoint, and Jacquard Hook Optimizer.
"""

from __future__ import annotations

import base64
import csv
import io
import json
import unittest

import cv2
import numpy as np
from PIL import Image

from dotline.native import native_available, native_pack_1bit, native_unpack_1bit
from dotline.onepx.tile_store import load_dlraw_uncompressed
from dotline.server.app import create_app


def _encode_png(arr: np.ndarray) -> bytes:
    buf = io.BytesIO()
    Image.fromarray(arr).save(buf, format="PNG")
    return buf.getvalue()


def _decode_grid(grid_b64: str, ends: int, picks: int) -> np.ndarray:
    return np.frombuffer(base64.b64decode(grid_b64), dtype=np.uint8).reshape((picks, ends))


class TestNativeCoreAndHooks(unittest.TestCase):
    def setUp(self) -> None:
        self.app = create_app()
        self.client = self.app.test_client()

    def test_native_c_engine_loaded_and_health_reports_true(self):
        """Native C11 shared library is compiled & loaded cleanly."""
        self.assertTrue(native_available())
        h = self.client.get("/api/health").get_json()
        self.assertTrue(h["native_c_engine"])

    def test_1px_2px_3px_symmetric_patterns_and_binary_export(self):
        """1 px, 2 px normal-offset, and 3 px symmetric patterns stay strictly binary {0,1} at exact WxH."""
        arr = np.full((120, 120, 3), 255, dtype=np.uint8)
        cv2.line(arr, (20, 60), (100, 60), (10, 10, 10), thickness=5)
        cv2.line(arr, (60, 20), (60, 100), (10, 10, 10), thickness=5)
        imp = self.client.post(
            "/api/onepx/import",
            data={"file": (io.BytesIO(_encode_png(arr)), "cross_widths.png")},
            content_type="multipart/form-data",
        ).get_json()
        pid = imp["project"]["project_id"]

        counts = {}
        for lw in (1, 2, 3):
            res = self.client.post(
                f"/api/onepx/project/{pid}/preview",
                json={"pipeline": {"line_mode": "centerline", "line_width": lw}},
            ).get_json()
            g = _decode_grid(res["grid_b64"], 120, 120)
            self.assertEqual(set(np.unique(g).tolist()), {0, 1})
            self.assertEqual((res["project"]["ends"], res["project"]["picks"]), (120, 120))
            counts[lw] = int(np.count_nonzero(g))

            ex = self.client.post(
                f"/api/onepx/project/{pid}/export",
                json={"format_id": "bmp_1bit", "naming_style": "cad", "verify": True},
            ).get_json()
            self.assertIn(f"_{lw}px.bmp", ex["filename"])
            self.assertTrue(ex["verification"]["verified"])

        # Strict monotonic progression: 1px < 2px < 3px
        self.assertLess(counts[1], counts[2])
        self.assertLess(counts[2], counts[3])
        # Horizontal segment y=60 in 3px mode spans rows 59,60,61 at x=30 (width 3)
        g3 = _decode_grid(
            self.client.post(
                f"/api/onepx/project/{pid}/preview",
                json={"pipeline": {"line_mode": "centerline", "line_width": 3}},
            ).get_json()["grid_b64"],
            120,
            120,
        )
        self.assertEqual(int(g3[58:63, 30].sum()), 3)

    def test_uncompressed_dlraw_roundtrip_and_raw_binary_tile_endpoint(self):
        """Zero-compression .dlraw binary container & raw /tile byte slicing preserve every pixel verbatim."""
        arr = np.full((100, 160, 3), 255, dtype=np.uint8)
        cv2.circle(arr, (80, 50), 30, (15, 15, 15), thickness=4)
        imp = self.client.post(
            "/api/onepx/import",
            data={"file": (io.BytesIO(_encode_png(arr)), "dlraw_test.png")},
            content_type="multipart/form-data",
        ).get_json()
        pid = imp["project"]["project_id"]
        g_orig = _decode_grid(imp["grid_b64"], 160, 100)

        # Native 1-bit bit-pack round-trip
        packed, pw, ph = native_pack_1bit(g_orig)
        self.assertEqual((pw, ph), (160, 100))
        self.assertTrue(np.array_equal(native_unpack_1bit(packed, pw, ph), g_orig))

        # Raw uncompressed tile slice [40:120, 20:80]
        tile_res = self.client.get(f"/api/onepx/project/{pid}/tile?x0=40&y0=20&w=80&h=60")
        self.assertEqual(tile_res.status_code, 200)
        self.assertEqual((tile_res.headers["X-Tile-Width"], tile_res.headers["X-Tile-Height"]), ("80", "60"))
        tile_arr = np.frombuffer(tile_res.data, dtype=np.uint8).reshape((60, 80))
        self.assertTrue(np.array_equal(tile_arr, g_orig[20:80, 40:120]))

        # .dlraw save & reload via /import preserves original bytes and exact line layer
        ex_dl = self.client.post(
            f"/api/onepx/project/{pid}/export",
            json={"format_id": "dlraw", "as_json": True},
        ).get_json()
        self.assertTrue(ex_dl["filename"].endswith(".dlraw"))
        raw_dl = base64.b64decode(ex_dl["data_b64"])
        loaded = load_dlraw_uncompressed(raw_dl)
        self.assertTrue(np.array_equal(loaded.grid, g_orig))

        reimp = self.client.post(
            "/api/onepx/import",
            data={"file": (io.BytesIO(raw_dl), ex_dl["filename"])},
            content_type="multipart/form-data",
        ).get_json()
        self.assertTrue(np.array_equal(_decode_grid(reimp["grid_b64"], 160, 100), g_orig))

    def test_jacquard_hook_optimizer_detects_mirror_duplicates_dead_cols_and_trims(self):
        """Hook Optimizer detects dead selvedge columns, mirror symmetry pairs, tie CSV & trims dead margins."""
        # Create a 64x48 symmetric motif with 8 dead blank columns on each side
        g = np.zeros((48, 64), dtype=np.uint8)
        g[10:38, 12:20] = 1
        g[10:38, 44:52] = 1  # Exact mirror of 12..19 around center!
        g[10, 12:52] = 1
        g[37, 12:52] = 1

        proj_res = self.client.post(
            "/api/onepx/new",
            json={"calibration": {"target_ends": 64, "target_picks": 48, "total_hooks": 600}},
        ).get_json()
        pid = proj_res["project"]["project_id"]
        ed = self.client.post(
            f"/api/onepx/project/{pid}/edit",
            json={"grid_b64": base64.b64encode(g.tobytes()).decode("ascii"), "ends": 64, "picks": 48},
        ).get_json()
        hk = ed["hooks_summary"]
        self.assertEqual(hk["dead_columns"], 24)  # 0..11 (12 cols) + 52..63 (12 cols)
        self.assertEqual(hk["symmetry_ratio"], 1.0)
        self.assertGreater(hk["duplicate_tie_savings"], 0)
        self.assertLess(hk["unique_hooks_needed"], hk["active_columns"])

        # CSV export & optimize endpoint
        opt = self.client.post(f"/api/onepx/project/{pid}/optimize-hooks", json={}).get_json()
        rows = list(csv.reader(io.StringIO(base64.b64decode(opt["tie_csv_b64"]).decode("utf-8"))))
        self.assertEqual(rows[0], ["End", "Assigned_Hook", "Raw_Tie_Class", "Symmetry_Mirror"])
        self.assertEqual(rows[1][2], "Dead / Cast-Out Ground")

        # Apply "trim_dead_margins" -> trims empty 12+12 columns leaving active 40 ends!
        trimmed = self.client.post(
            f"/api/onepx/project/{pid}/optimize-hooks",
            json={"mode": "trim_dead_margins"},
        ).get_json()
        self.assertEqual(trimmed["project"]["ends"], 40)
        self.assertEqual(trimmed["hooks_summary"]["dead_columns"], 0)


if __name__ == "__main__":
    unittest.main()
