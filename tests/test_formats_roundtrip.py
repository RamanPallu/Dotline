"""Roundtrip tests for BMP, JPG, PNG, WIF, EP, SVG, CSV, and .dotline formats."""

import io
import unittest
import numpy as np
from PIL import Image

from dotline.core.loom import LoomSpec
from dotline.core.presets import DEFAULT_LOOM_PALETTE
from dotline.core.project import DotlineProject
from dotline.engine.converter import decode_image_bytes
from dotline.formats import (
    default_format_registry,
    parse_dotline_project,
    parse_ep_card,
    parse_wif,
)


class TestFormatsRoundtrip(unittest.TestCase):
    def setUp(self):
        grid = np.zeros((32, 48), dtype=np.uint8)
        grid[5:25, 10:35] = 1
        grid[10:20, 15:25] = 3
        self.project = DotlineProject(
            name="Kanjivaram Test",
            grid=grid,
            palette=list(DEFAULT_LOOM_PALETTE),
            loom=LoomSpec(epi=192, ppi=60, cloth_width_in=0.25, hooks=600),
        )

    def test_bmp_8bit_and_1bit_roundtrip(self):
        raw8, name8, _ = default_format_registry.export(self.project, "bmp_8bit")
        self.assertTrue(name8.endswith(".bmp"))
        img8 = Image.open(io.BytesIO(raw8))
        self.assertEqual(img8.mode, "P")
        self.assertEqual(img8.size, (48, 32))
        _, idx8, _ = decode_image_bytes(raw8)
        self.assertTrue(np.array_equal(idx8, self.project.grid))

        raw1, name1, _ = default_format_registry.export(self.project, "bmp_1bit")
        self.assertTrue(name1.endswith(".bmp"))
        img1 = Image.open(io.BytesIO(raw1))
        self.assertEqual(img1.mode, "1")
        _, idx1, _ = decode_image_bytes(raw1)
        self.assertTrue(np.array_equal(idx1 > 0, self.project.grid > 0))

    def test_jpg_cloth_and_png(self):
        raw_jpg, name_jpg, mime = default_format_registry.export(
            self.project, "jpg_cloth", true_density=True, weave_texture=True
        )
        self.assertTrue(name_jpg.endswith(".jpg"))
        self.assertEqual(mime, "image/jpeg")
        img = Image.open(io.BytesIO(raw_jpg))
        # Height scaled up by 192/60 = 3.2x aspect relative to width
        self.assertGreater(img.size[1], img.size[0])

    def test_wif_and_ep_and_dotline_roundtrips(self):
        raw_wif, name_wif, _ = default_format_registry.export(self.project, "wif")
        self.assertTrue(name_wif.endswith(".wif"))
        self.assertIn(b"[LIFTPLAN]", raw_wif)
        restored_wif = parse_wif(raw_wif)
        self.assertTrue(np.array_equal(restored_wif.grid > 0, self.project.grid > 0))

        raw_ep, name_ep, _ = default_format_registry.export(self.project, "ep_card")
        self.assertTrue(name_ep.endswith(".ep"))
        restored_ep = parse_ep_card(raw_ep)
        self.assertTrue(np.array_equal(restored_ep.grid, self.project.grid))

        raw_dl, name_dl, _ = default_format_registry.export(self.project, "dotline_project")
        self.assertTrue(name_dl.endswith(".dotline"))
        restored_dl = parse_dotline_project(raw_dl)
        self.assertTrue(np.array_equal(restored_dl.grid, self.project.grid))
        self.assertEqual(restored_dl.loom.epi, 192.0)

    def test_svg_and_csv_exports(self):
        raw_svg, name_svg, _ = default_format_registry.export(self.project, "svg")
        self.assertTrue(name_svg.endswith(".svg"))
        self.assertIn(b"<svg", raw_svg)
        self.assertIn(b"<path", raw_svg)

        raw_csv, name_csv, _ = default_format_registry.export(self.project, "spec_csv")
        self.assertTrue(name_csv.endswith(".csv"))
        self.assertIn(b"Recommended Jacquard Hooks", raw_csv)


if __name__ == "__main__":
    unittest.main()
