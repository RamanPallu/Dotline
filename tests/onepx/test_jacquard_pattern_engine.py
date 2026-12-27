"""Automated tests for zero-dependency ES6 jacquardPatternEngine.js and backend RLE export."""

from __future__ import annotations

import base64
import io
import pathlib
import subprocess
import unittest
import zipfile

import numpy as np
from PIL import Image

from dotline.server.app import create_app

JSC_BIN = pathlib.Path("/System/Library/Frameworks/JavaScriptCore.framework/Versions/Current/Helpers/jsc")
ENGINE_JS = pathlib.Path("/Users/ramana/.gemini/antigravity/scratch/dotline/dotline/ui/onepx/jacquardPatternEngine.js")


def _encode_png(arr: np.ndarray) -> bytes:
    buf = io.BytesIO()
    Image.fromarray(arr).save(buf, format="PNG")
    return buf.getvalue()


class TestJacquardPatternEngine(unittest.TestCase):
    def setUp(self) -> None:
        self.app = create_app()
        self.client = self.app.test_client()

    @unittest.skipUnless(JSC_BIN.exists(), "JavaScriptCore jsc unavailable")
    def test_es6_all_6_generators_compose_medallion_rle_and_preview(self) -> None:
        script = f"""
        import({repr(str(ENGINE_JS))}).then(eng => {{
          const {{
            createMatrix, applyPointedDraftMirror, generateCascadingCrown,
            generateMirroredPaisleyCore, generateRadialPetalFan,
            applyWeaveFill, enforceMaxFloatLimit, exportRLE, exportRLELines,
            composeMedallion, applySeriesPatternToInput,
            renderASCIIPreview, renderToCanvas, toFlatBuffer
          }} = eng;

          // 1. applyPointedDraftMirror: left half (120 cols) -> symmetric 240 cols (1..N..1)
          const half = createMatrix(120, 40, 0);
          half[10][15] = 1;
          half[10][119] = 1;
          const mir = applyPointedDraftMirror(half);
          if (mir[0].length !== 240) throw new Error("Expected mirrored 240 cols, got " + mir[0].length);
          if (mir[10][15] !== 1 || mir[10][224] !== 1 || mir[10][119] !== 1 || mir[10][120] !== 1) {{
            throw new Error("Pointed draft mirror failed");
          }}

          // 2, 3, 4. Individual generators on blank matrix
          const m = createMatrix(240, 240, 0);
          generateCascadingCrown(m, 4, 24, 14, 3);
          generateMirroredPaisleyCore(m, 120, 110, 40, 56, 0.28);
          generateRadialPetalFan(m, 120, 145, 7, 22, 16, 46);

          // 5. applyWeaveFill inside closed box cavity with 5-end satin step 2
          const box = createMatrix(40, 40, 0);
          for (let i = 4; i < 36; i++) {{ box[4][i] = 1; box[35][i] = 1; box[i][4] = 1; box[i][35] = 1; }}
          const bMask = box.map(r => new Uint8Array(r));
          applyWeaveFill(box, bMask, 5, 2);
          let fillOnes = 0;
          for (let x = 6; x < 34; x++) if (box[12][x] === 1) fillOnes++;
          if (fillOnes < 4) throw new Error("Expected satin fill inside closed box");
          for (let y = 8; y < 32; y++) {{
            let zeroRun = 0;
            for (let x = 6; x < 34; x++) {{
              zeroRun = box[y][x] === 0 ? zeroRun + 1 : 0;
              if (zeroRun > 4) throw new Error("Satin interior weft float exceeded satinEnd-1: " + zeroRun);
            }}
          }}

          // 6. enforceMaxFloatLimit caps both 1-runs and 0-runs strictly <= 7
          const bad = createMatrix(60, 4, 0);
          for (let x = 5; x < 35; x++) bad[0][x] = 1;
          enforceMaxFloatLimit(bad, 7);
          for (let p = 0; p < 4; p++) {{
            let cur = bad[p][0], run = 1;
            for (let x = 1; x < 60; x++) {{
              run = bad[p][x] === cur ? run + 1 : 1;
              cur = bad[p][x];
              if (run > 7) throw new Error("Float exceeded maxFloat=7 at p=" + p + " x=" + x);
            }}
          }}

          // Master composeMedallion (240x240) + RLE format check
          const med = composeMedallion({{ totalHooks: 240, totalPicks: 240, maxFloat: 7 }});
          if (med.width !== 240 || med.height !== 240 || med.matrix.length !== 240) throw new Error("Bad dims");
          if (med.stats.maxFloatUp > 7 || med.stats.maxFloatDown > 7) throw new Error("Medallion float exceeded 7");
          if (!/^Pick 1: \\d+ (up|down)/.test(med.rleLines[0])) throw new Error("Bad RLE line: " + med.rleLines[0]);

          // Input design adapter across arbitrary uploaded 120x80 grid
          const inputGrid = createMatrix(120, 80, 0);
          for (let i = 10; i < 50; i++) {{ inputGrid[10][i] = 1; inputGrid[40][i] = 1; inputGrid[i][10] = 1; inputGrid[i][49] = 1; }}
          const flatIn = toFlatBuffer(inputGrid);
          const applied = applySeriesPatternToInput(flatIn, 120, 80, "satin_fill", {{ satinEnd: 5, moveNumber: 2 }});
          if (applied.flatBuffer.length !== 120 * 80) throw new Error("Flat buffer length mismatch");
          const mirrored = applySeriesPatternToInput(applied.flatBuffer, 120, 80, "pointed_mirror", {{}});
          if (mirrored.matrix[10][109] !== 1) throw new Error("Input mirror failed on arbitrary 120x80 grid");

          // ASCII & Canvas preview helpers
          const ascii = renderASCIIPreview(med.matrix, 60, 30);
          if (ascii.split("\\n").length !== 30 || !ascii.includes("#")) throw new Error("Bad ASCII preview");

          let putCalled = 0;
          const mockCanvas = {{
            width: 0, height: 0,
            getContext: () => ({{
              imageSmoothingEnabled: true,
              createImageData: (w, h) => ({{ data: new Uint8ClampedArray(w * h * 4) }}),
              putImageData: () => {{ putCalled++; }},
              drawImage: () => {{}},
            }})
          }};
          renderToCanvas(med.matrix, mockCanvas, {{ scale: 1 }});
          if (putCalled !== 1) throw new Error("Expected canvas putImageData");

          print("ESM_PATTERN_ENGINE_OK");
        }}).catch(err => {{
          print("ERR:", err, err && err.stack);
          quit(1);
        }});
        """
        res = subprocess.run([str(JSC_BIN), "-e", script], capture_output=True, text=True, check=False)
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        self.assertIn("ESM_PATTERN_ENGINE_OK", res.stdout)

    def test_weaver_rle_txt_export_route_and_zip_bundle(self) -> None:
        h, w = 24, 48
        img = np.full((h, w, 3), 255, dtype=np.uint8)
        img[6:18, 12:36] = (0, 0, 0)

        imp = self.client.post(
            "/api/onepx/import",
            data={"file": (io.BytesIO(_encode_png(img)), "rle_test.png")},
            content_type="multipart/form-data",
        )
        self.assertEqual(imp.status_code, 200)
        pid = imp.get_json()["project"]["project_id"]

        rle_res = self.client.post(
            f"/api/onepx/project/{pid}/export",
            json={"format_id": "rle_txt", "as_json": True},
        )
        self.assertEqual(rle_res.status_code, 200)
        rle_txt = base64.b64decode(rle_res.get_json()["data_b64"]).decode("utf-8")
        lines = rle_txt.strip().splitlines()
        self.assertEqual(len(lines), h)
        self.assertTrue(lines[0].startswith("Pick 1: "))

        zip_res = self.client.post(
            f"/api/onepx/project/{pid}/export",
            json={"format_id": "all_zip", "as_json": True},
        )
        self.assertEqual(zip_res.status_code, 200)
        with zipfile.ZipFile(io.BytesIO(base64.b64decode(zip_res.get_json()["data_b64"]))) as zf:
            self.assertTrue(any(n.endswith("_weaver_rle.txt") for n in zf.namelist()), zf.namelist())

        js_asset = self.client.get("/static/onepx/jacquardPatternEngine.js")
        self.assertEqual(js_asset.status_code, 200)
        self.assertIn("composeMedallion", js_asset.get_data(as_text=True))
        js_asset.close()


if __name__ == "__main__":
    unittest.main()
