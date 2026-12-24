"""End-to-end Flask API integration tests covering upload, setup, optimizers, and export."""

import base64
import unittest
import numpy as np

from dotline.server import create_app


class TestDotlineAPI(unittest.TestCase):
    def setUp(self):
        self.app = create_app()
        self.client = self.app.test_client()

    def test_health_and_samples(self):
        for route in ["/", "/static/styles.css", "/static/app.js"]:
            ui_res = self.client.get(route)
            self.assertEqual(ui_res.status_code, 200, f"Failed route {route}")

        res = self.client.get("/api/health")
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertEqual(data["status"], "ok")
        self.assertGreaterEqual(len(data["formats"]), 9)
        self.assertGreaterEqual(len(data["presets"]), 5)

        sres = self.client.get("/api/samples")
        self.assertEqual(sres.status_code, 200)
        self.assertEqual(len(sres.get_json()["samples"]), 3)

    def test_full_photo_to_loom_optimize_and_export_workflow(self):
        # 1. Upload built-in sample photo
        up = self.client.post("/api/upload", json={"sample_id": "kanjivaram_elephant_photo"})
        self.assertEqual(up.status_code, 200)
        up_data = up.get_json()
        self.assertEqual(up_data["mode"], "setup")
        upload_id = up_data["upload_id"]

        # 2. Extract preview at 192 EPI x 60 PPI
        prev = self.client.post(
            "/api/extract-preview",
            json={
                "upload_id": upload_id,
                "source_kind": "saree_photo",
                "detail": 0.6,
                "cleanliness": 0.55,
                "loom": {"epi": 192, "ppi": 60, "cloth_width_in": 2.0},
            },
        )
        self.assertEqual(prev.status_code, 200)
        self.assertEqual(prev.get_json()["cloth"]["ends"], 384)

        # 3. Convert to Loom Project
        conv = self.client.post(
            "/api/convert",
            json={
                "upload_id": upload_id,
                "name": "Royal Elephant",
                "source_kind": "saree_photo",
                "style": "brocade_solid",
                "loom": {"epi": 192, "ppi": 60, "cloth_width_in": 1.5},
            },
        )
        self.assertEqual(conv.status_code, 200)
        proj = conv.get_json()["project"]
        pid = proj["project_id"]
        self.assertEqual(proj["width"], 288)

        # 4. Run Jaal Motif Maker preview & apply
        m_res = self.client.post(f"/api/project/{pid}/jaal/motifs", json={})
        self.assertEqual(m_res.status_code, 200)
        j_res = self.client.post(f"/api/project/{pid}/jaal/preview", json={"target_fill_pct": 30})
        self.assertEqual(j_res.status_code, 200)
        a_res = self.client.post(f"/api/project/{pid}/jaal/apply")
        self.assertEqual(a_res.status_code, 200)

        # 5. Undo back
        u_res = self.client.post(f"/api/project/{pid}/undo")
        self.assertEqual(u_res.status_code, 200)

        # 6. Float check & auto-bind
        f_res = self.client.post(f"/api/project/{pid}/optimize/bind-floats", json={"max_float": 10})
        self.assertEqual(f_res.status_code, 200)

        # 7. Export BMP, JPG, WIF, EP, DOTLINE
        for fmt in ["bmp_8bit", "bmp_1bit", "jpg_cloth", "wif", "ep_card", "svg", "spec_csv", "dotline_project"]:
            exp = self.client.post(f"/api/project/{pid}/export", json={"format_id": fmt, "as_json": True})
            self.assertEqual(exp.status_code, 200, f"Export failed for {fmt}")
            exp_data = exp.get_json()
            self.assertGreater(exp_data["size_bytes"], 10)

    def test_reupload_exported_wif_and_dotline(self):
        import io
        blank = self.client.post("/api/new-blank", json={"width": 40, "height": 30, "name": "Reupload Test"})
        pid = blank.get_json()["project"]["project_id"]

        for fmt in ["dotline_project", "wif", "ep_card", "bmp_8bit"]:
            exp = self.client.post(f"/api/project/{pid}/export", json={"format_id": fmt, "as_json": True}).get_json()
            raw = base64.b64decode(exp["data_b64"])
            reup = self.client.post(
                "/api/upload",
                data={"file": (io.BytesIO(raw), exp["filename"])},
                content_type="multipart/form-data",
            )
            self.assertEqual(reup.status_code, 200, f"Reupload failed for {fmt}")


if __name__ == "__main__":
    unittest.main()
