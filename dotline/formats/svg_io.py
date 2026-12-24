"""Clean RLE-compressed SVG vector exporter for woven motifs."""

from __future__ import annotations

from typing import Tuple, List

import numpy as np

from dotline.core.project import DotlineProject
from dotline.formats.bmp_io import _safe_stem


def export_svg(project: DotlineProject, true_density: bool = True, **_: object) -> Tuple[bytes, str]:
    """Export crisp horizontal run-length vector SVG grouped by palette index."""
    h, w = project.height, project.width
    aspect = project.loom.pixel_aspect_ratio if true_density else 1.0
    svg_h = round(h * aspect, 2)
    bg_hex = project.palette[0]

    parts: List[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {svg_h}" width="{w}" height="{svg_h}" shape-rendering="crispEdges">',
        f'  <rect width="{w}" height="{svg_h}" fill="{bg_hex}"/>',
    ]

    for idx in np.unique(project.grid):
        idx_int = int(idx)
        if idx_int == 0:
            continue
        color_hex = project.palette[idx_int] if idx_int < len(project.palette) else "#DF2424"
        path_cmds: List[str] = []
        mask = project.grid == idx_int
        for y in range(h):
            row = mask[y]
            if not np.any(row):
                continue
            padded = np.concatenate(([False], row, [False]))
            diffs = np.diff(padded.astype(np.int8))
            starts = np.nonzero(diffs == 1)[0]
            ends = np.nonzero(diffs == -1)[0]
            ry = round(y * aspect, 4)
            rh = round(aspect, 4)
            for s, e in zip(starts, ends):
                path_cmds.append(f"M{int(s)} {ry}h{int(e - s)}v{rh}h-{int(e - s)}z")
        if path_cmds:
            parts.append(f'  <path id="weft-{idx_int}" fill="{color_hex}" d="{"".join(path_cmds)}"/>')

    parts.append("</svg>\n")
    content = "\n".join(parts).encode("utf-8")
    filename = f"{_safe_stem(project.name)}_{w}x{h}.svg"
    return content, filename
