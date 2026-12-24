"""JPG & PNG preview exporters (true-density cloth weave simulation and crisp grid)."""

from __future__ import annotations

import io
from typing import Tuple

from PIL import Image

from dotline.core.project import DotlineProject
from dotline.engine.cloth_sim import render_cloth_preview
from dotline.formats.bmp_io import _safe_stem


def export_jpg_cloth(
    project: DotlineProject,
    true_density: bool = True,
    weave_texture: bool = True,
    quality: int = 95,
    **_: object,
) -> Tuple[bytes, str]:
    """Export high-resolution JPEG preview (crisp dots for punch cards, silk texture for cloth)."""
    use_weave_tex = bool(weave_texture) and project.source_kind != "punch_card"
    img = render_cloth_preview(project, true_density=bool(true_density), weave_texture=use_weave_tex)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=int(quality), subsampling=0)
    tag = "punch_card" if project.source_kind == "punch_card" else ("cloth" if use_weave_tex else "preview")
    filename = f"{_safe_stem(project.name)}_{tag}.jpg"
    return buf.getvalue(), filename


def export_png_preview(
    project: DotlineProject,
    true_density: bool = False,
    weave_texture: bool = False,
    **_: object,
) -> Tuple[bytes, str]:
    """Export lossless PNG (exact grid or true-density preview)."""
    if not true_density and not weave_texture:
        img = Image.fromarray(project.to_rgb_array(), mode="RGB")
    else:
        img = render_cloth_preview(project, true_density=bool(true_density), weave_texture=bool(weave_texture))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    filename = f"{_safe_stem(project.name)}_{project.width}x{project.height}.png"
    return buf.getvalue(), filename
