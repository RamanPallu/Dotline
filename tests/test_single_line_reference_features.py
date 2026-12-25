"""Automated tests for features derived from reference video (Mirror Symmetry, Silhouette + 1-Px Cuts, Mirrored Bezier Curves & Multi-Region Fills)."""

from __future__ import annotations

import base64
import io
import pathlib
import subprocess
import unittest

import cv2
import numpy as np
from PIL import Image

from dotline.engine.punch_card import (
    convert_outline_to_silhouette_cuts,
    enforce_mirror_symmetry,
    extract_single_line_punch_card,
)
from dotline.onepx.editing import apply_manual_tool_action
from dotline.server.app import create_app

JSC_BIN = pathlib.Path("/System/Library/Frameworks/JavaScriptCore.framework/Versions/Current/Helpers/jsc")
ONEPX_JS = pathlib.Path("/Users/ramana/.gemini/antigravity/scratch/dotline/dotline/ui/onepx/onepx.js")


def _encode_png(arr: np.ndarray) -> bytes:
    buf = io.BytesIO()
    Image.fromarray(arr).save(buf, format="PNG")
    return buf.getvalue()


class TestSingleLineReferenceFeatures(unittest.TestCase):
    def setUp(self) -> None:
        self.app = create_app()
        self.client = self.app.test_client()

    def test_mirror_symmetry_and_silhouette_cuts_engine(self) -> None:
        # 61x61 lotus-like two-petal sketch with left half only -> enforce_mirror_symmetry completes right half
        h, w = 61, 61
        half_u8 = np.zeros((h, w), dtype=np.uint8)
        # Left petal (enclosed diamond sharing central stem at x=30)
        cv2.polylines(
            half_u8,
            [np.array([[30, 10], [10, 28], [16, 48], [30, 48]], dtype=np.int32)],
            isClosed=True,
            color=1,
            thickness=1,
        )
        sym = enforce_mirror_symmetry(half_u8 > 0, axis="h")
        self.assertTrue(np.array_equal(sym, np.fliplr(sym)))
        self.assertTrue(np.any(sym[:, 10:25]))
        self.assertTrue(np.any(sym[:, 36:51]))

        # Fill closed petals solidly while turning the 1-px separator outlines back to Ground 0
        cuts = convert_outline_to_silhouette_cuts(sym, fill_val=1, cut_width=1)
        self.assertEqual(cuts.shape, (h, w))
        self.assertEqual(int(cuts[0, 0]), 0)      # exterior ground
        self.assertEqual(int(cuts[30, 20]), 1)     # left enclosed petal interior filled
        self.assertEqual(int(cuts[30, 40]), 1)     # right enclosed petal interior filled
        self.assertEqual(int(cuts[28, 30]), 0)     # 1-px center separator cut stays Ground 0!

    def test_punch_card_preview_mirror_silhouette_and_handoff_to_onepx(self) -> None:
        h, w = 96, 96
        img = np.full((h, w, 3), 255, dtype=np.uint8)
        # Two crisp symmetric lotus petals drawn as dark rings touching center spine
        cv2.ellipse(img, (32, 48), (15, 26), 0, 0, 360, (15, 15, 15), 2)
        cv2.ellipse(img, (63, 48), (15, 26), 0, 0, 360, (15, 15, 15), 2)

        grid, diag = extract_single_line_punch_card(
            img,
            target_width=w,
            target_height=h,
            dot_mode="silhouette_cuts",
            mirror_axis="h",
            auto_shape_fit=True,
        )
        self.assertEqual(grid.shape, (h, w))
        self.assertTrue(diag["fill_closed_motifs"])
        self.assertEqual(diag["mirror_axis"], "h")
        self.assertEqual(int(grid[48, 32]), 1)
        self.assertEqual(int(grid[48, 63]), 1)
        self.assertEqual(int(grid[5, 5]), 0)

        # End-to-end API upload -> punch-card preview -> direct handoff to 1-Px CAD Studio
        up = self.client.post(
            "/api/upload",
            data={"file": (io.BytesIO(_encode_png(img)), "lotus.png")},
            content_type="multipart/form-data",
        )
        self.assertEqual(up.status_code, 200)
        uid = up.get_json()["upload_id"]

        pc = self.client.post(
            "/api/punch-card/preview",
            json={
                "upload_id": uid,
                "target_width": w,
                "target_height": h,
                "dot_mode": "silhouette_cuts",
                "mirror_axis": "h",
                "fill_closed_motifs": True,
            },
        )
        self.assertEqual(pc.status_code, 200)
        pc_data = pc.get_json()
        self.assertEqual((pc_data["width"], pc_data["height"]), (w, h))

        onepx = self.client.post(
            "/api/onepx/from-grid",
            json={
                "width": pc_data["width"],
                "height": pc_data["height"],
                "grid_b64": pc_data["grid_b64"],
                "name": "Lotus_SingleLine",
                "mirror_mode": "h",
            },
        )
        self.assertEqual(onepx.status_code, 200)
        op_data = onepx.get_json()
        self.assertEqual((op_data["project"]["ends"], op_data["project"]["picks"]), (w, h))
        self.assertEqual(op_data["project"]["calibration"]["mirror_mode"], "h")

    def test_onepx_editing_mirrored_bezier_cut_and_mirrored_flood_fill(self) -> None:
        h, w = 41, 41
        new_res = self.client.post(
            "/api/onepx/new",
            json={"name": "Lotus_Edit", "calibration": {"target_ends": w, "target_picks": h, "mirror_mode": "h"}},
        )
        self.assertEqual(new_res.status_code, 200)
        pid = new_res.get_json()["project"]["project_id"]

        # Start with two symmetrical filled boxes built via silhouette_cuts
        g = np.zeros((h, w), dtype=np.uint8)
        g[8:33, 6:19] = 1
        g[8:33, 22:35] = 1
        r_sync = self.client.post(
            f"/api/onepx/project/{pid}/edit",
            json={"grid_b64": base64.b64encode(g.tobytes()).decode("ascii")},
        )
        self.assertEqual(r_sync.status_code, 200)

        # Carve a edge-to-edge symmetrical 1-px WHITE Bezier separator curve (`value=0`, `mirror_mode="h"`)
        bez_cut = self.client.post(
            f"/api/onepx/project/{pid}/edit",
            json={
                "action": {
                    "tool": "bezier",
                    "x0": 6, "y0": 12,
                    "cx1": 10, "cy1": 10,
                    "cx2": 14, "cy2": 22,
                    "x1": 18, "y1": 28,
                    "value": 0,
                    "mirror_mode": "h",
                },
                "push_undo": True,
            },
        )
        self.assertEqual(bez_cut.status_code, 200)
        grid_after_cut = np.frombuffer(base64.b64decode(bez_cut.get_json()["grid_b64"]), dtype=np.uint8).reshape((h, w))
        self.assertEqual(int(grid_after_cut[12, 6]), 0)
        self.assertEqual(int(grid_after_cut[12, w - 1 - 6]), 0)
        self.assertEqual(int(grid_after_cut[28, 18]), 0)
        self.assertEqual(int(grid_after_cut[28, w - 1 - 18]), 0)
        self.assertTrue(np.array_equal(grid_after_cut, np.fliplr(grid_after_cut)))

        # Flood-fill clear top-right half inside cut petal with mirror_mode="h" -> clears BOTH sides symmetrically
        fill_res = self.client.post(
            f"/api/onepx/project/{pid}/edit",
            json={
                "action": {
                    "tool": "fill",
                    "x": 16,
                    "y": 9,
                    "value": 0,
                    "cad_fill_mode": "4-way",
                    "mirror_mode": "h",
                },
                "push_undo": True,
            },
        )
        self.assertEqual(fill_res.status_code, 200)
        grid_after_fill = np.frombuffer(base64.b64decode(fill_res.get_json()["grid_b64"]), dtype=np.uint8).reshape((h, w))
        self.assertEqual(int(grid_after_fill[9, 16]), 0)
        self.assertEqual(int(grid_after_fill[9, w - 1 - 16]), 0)
        # Other isolated half below the carved Bezier cut remains solid!
        self.assertEqual(int(grid_after_fill[30, 8]), 1)
        self.assertEqual(int(grid_after_fill[30, w - 1 - 8]), 1)

        # Undo restores previous cut state
        undo_res = self.client.post(f"/api/onepx/project/{pid}/undo", json={})
        self.assertEqual(undo_res.status_code, 200)
        grid_undo = np.frombuffer(base64.b64decode(undo_res.get_json()["grid_b64"]), dtype=np.uint8).reshape((h, w))
        self.assertEqual(int(grid_undo[9, 16]), 1)

    def test_studio_silhouette_cuts_endpoint(self) -> None:
        h, w = 80, 80
        img = np.full((h, w, 3), 255, dtype=np.uint8)
        cv2.circle(img, (26, 40), 14, (0, 0, 0), 1)
        cv2.circle(img, (54, 40), 14, (0, 0, 0), 1)
        up = self.client.post(
            "/api/upload",
            data={"file": (io.BytesIO(_encode_png(img)), "circles.png")},
            content_type="multipart/form-data",
        )
        uid = up.get_json()["upload_id"]
        conv = self.client.post(
            "/api/punch-card/convert",
            json={"upload_id": uid, "target_width": w, "target_height": h, "dot_mode": "continuous"},
        )
        self.assertEqual(conv.status_code, 200)
        pid = conv.get_json()["project"]["project_id"]

        sil = self.client.post(f"/api/project/{pid}/optimize/silhouette-cuts", json={"fill_index": 1})
        self.assertEqual(sil.status_code, 200)
        g_sil = np.frombuffer(base64.b64decode(sil.get_json()["project"]["grid_b64"]), dtype=np.uint8).reshape((h, w))
        self.assertEqual(int(g_sil[40, 26]), 1)
        self.assertEqual(int(g_sil[40, 54]), 1)
        self.assertEqual(int(g_sil[5, 5]), 0)

    def test_direct_apply_manual_tool_action_bezier_and_silhouette(self) -> None:
        g = np.zeros((31, 31), dtype=np.uint8)
        g[5:26, 5:26] = 1
        g[6:25, 6:25] = 0
        out_sil = apply_manual_tool_action(g, {"tool": "silhouette_cuts", "cut_width": 1})
        self.assertEqual(int(out_sil[15, 15]), 1)
        self.assertEqual(int(out_sil[5, 15]), 0)
        out_bez = apply_manual_tool_action(
            out_sil,
            {"tool": "bezier", "x0": 7, "y0": 15, "cx1": 12, "cy1": 10, "cx2": 18, "cy2": 20, "x1": 23, "y1": 15, "value": 0},
        )
        self.assertEqual(int(out_bez[15, 7]), 0)
        self.assertEqual(int(out_bez[15, 23]), 0)

    @unittest.skipUnless(JSC_BIN.exists(), "JavaScriptCore jsc unavailable")
    def test_js_bezier_mirror_overlay_renders_handles(self) -> None:
        script = f"""
        const recorded = {{ arcs: 0, fillRects: 0, dashedLines: 0 }};
        const mkCtx = () => ({{
          imageSmoothingEnabled: true, font: "", fillStyle: "", strokeStyle: "", lineWidth: 1,
          textBaseline: "", textAlign: "", globalAlpha: 1,
          setTransform() {{}},
          setLineDash(arr) {{ if (arr && arr.length) recorded.dashedLines++; }},
          clearRect() {{}}, beginPath() {{}}, moveTo() {{}}, lineTo() {{}}, stroke() {{}}, fill() {{}},
          arc() {{ recorded.arcs++; }},
          fillRect() {{ recorded.fillRects++; }},
          strokeRect() {{}}, fillText() {{}}, clip() {{}}, rect() {{}}, save() {{}}, restore() {{}}, drawImage() {{}},
        }});
        const mkEl = (id) => ({{
          id, style: {{}}, classList: {{ add(){{}}, remove(){{}}, toggle(){{}}, contains(){{ return id === "viewOnePx"; }} }},
          width: 400, height: 300, clientWidth: 400, clientHeight: 300, dataset: {{}}, value: "", checked: false,
          getContext: () => mkCtx(),
          getBoundingClientRect: () => ({{ left: 0, top: 0, width: 400, height: 300 }}),
          addEventListener() {{}}, querySelectorAll: () => [],
        }});
        const els = {{}};
        globalThis.window = globalThis;
        globalThis.document = {{
          readyState: "complete",
          getElementById: (id) => (els[id] || (els[id] = mkEl(id))),
          querySelectorAll: () => [],
          addEventListener() {{}},
          createElement: () => mkEl("tmp"),
        }};
        load({repr(str(ONEPX_JS))});
        const st = DotlineOnePx.getState();
        st.ends = 41; st.picks = 41; st.grid = new Uint8Array(41 * 41);
        st.zoom = 8; st.mirrorMode = "h"; st.tool = "bezier";
        st.bezierCurve = {{
          p0: {{ x: 6, y: 10 }}, c1: {{ x: 10, y: 5 }}, c2: {{ x: 14, y: 20 }}, p3: {{ x: 17, y: 25 }}, activeHandle: null
        }};
        DotlineOnePx.render();
        if (recorded.arcs < 2) throw new Error("Expected green tangent handle arcs");
        if (recorded.dashedLines < 1) throw new Error("Expected mirror symmetry dashed axis");
        print("JSC_BEZIER_MIRROR_OK");
        """
        res = subprocess.run([str(JSC_BIN), "-e", script], capture_output=True, text=True, check=False)
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        self.assertIn("JSC_BEZIER_MIRROR_OK", res.stdout)


if __name__ == "__main__":
    unittest.main()
