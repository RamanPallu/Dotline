"""Loom-ready Windows BMP exporters (1-bit Monochrome, 8-bit Indexed Palette, 24-bit RGB)."""

from __future__ import annotations

import io
import re
from typing import Tuple

import numpy as np
from PIL import Image

from dotline.core.project import DotlineProject, hex_to_rgb


def _safe_stem(name: str) -> str:
    stem = re.sub(r"[^A-Za-z0-9_-]+", "_", name.strip()).strip("_")
    return stem or "dotline_design"


def export_bmp_8bit(project: DotlineProject, **_: object) -> Tuple[bytes, str]:
    """Export uncompressed 8-bit Indexed Palette BMP (`Ends × Picks`, exact loom color indices)."""
    img = Image.fromarray(project.grid.astype(np.uint8), mode="P")
    flat_pal: list[int] = []
    for i in range(256):
        if i < len(project.palette):
            r, g, b = hex_to_rgb(project.palette[i])
        else:
            r, g, b = 0, 0, 0
        flat_pal.extend([r, g, b])
    img.putpalette(flat_pal)
    buf = io.BytesIO()
    img.save(buf, format="BMP")
    filename = f"{_safe_stem(project.name)}_{project.width}x{project.height}_indexed.bmp"
    return buf.getvalue(), filename


def export_bmp_1bit(project: DotlineProject, **_: object) -> Tuple[bytes, str]:
    """Export 1-bit Monochrome Jacquard Card BMP (White=Ground 0, Black=Lift/Motif >0)."""
    # Pillow mode '1': 0 = black (motif), 255 = white (ground)
    mono = np.where(project.grid == 0, np.uint8(255), np.uint8(0))
    img = Image.fromarray(mono, mode="L").convert("1", dither=Image.Dither.NONE)
    buf = io.BytesIO()
    img.save(buf, format="BMP")
    filename = f"{_safe_stem(project.name)}_{project.width}x{project.height}_1bit.bmp"
    return buf.getvalue(), filename


def export_bmp_24bit(project: DotlineProject, **_: object) -> Tuple[bytes, str]:
    """Export standard 24-bit RGB BMP."""
    rgb = project.to_rgb_array()
    img = Image.fromarray(rgb, mode="RGB")
    buf = io.BytesIO()
    img.save(buf, format="BMP")
    filename = f"{_safe_stem(project.name)}_{project.width}x{project.height}_rgb.bmp"
    return buf.getvalue(), filename
