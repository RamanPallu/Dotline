"""Native lossless `.dotline` CAD project file exporter and importer."""

from __future__ import annotations

import json
from typing import Tuple, List

import numpy as np

from dotline.core.loom import LoomSpec
from dotline.core.project import DotlineProject
from dotline.formats.bmp_io import _safe_stem


def _rle_encode(flat: np.ndarray) -> List[List[int]]:
    if flat.size == 0:
        return []
    changes = np.nonzero(flat[1:] != flat[:-1])[0] + 1
    starts = np.concatenate(([0], changes))
    ends = np.concatenate((changes, [flat.size]))
    return [[int(flat[s]), int(e - s)] for s, e in zip(starts, ends)]


def _rle_decode(runs: List[List[int]], shape: Tuple[int, int]) -> np.ndarray:
    vals = np.empty(shape[0] * shape[1], dtype=np.uint8)
    pos = 0
    for val, count in runs:
        vals[pos : pos + count] = np.uint8(val)
        pos += count
    return vals.reshape(shape)


def export_dotline_project(project: DotlineProject, **_: object) -> Tuple[bytes, str]:
    """Serialize full project (RLE grid, palette, EPI/PPI loom settings, locks) as `.dotline`."""
    payload = {
        "format": "dotline_project_v1",
        "name": project.name,
        "width": project.width,
        "height": project.height,
        "palette": project.palette,
        "loom": project.loom.to_dict(),
        "source_kind": project.source_kind,
        "locked_indices": project.locked_indices,
        "notes": project.notes,
        "grid_rle": _rle_encode(project.grid.ravel()),
    }
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    filename = f"{_safe_stem(project.name)}.dotline"
    return raw, filename


def parse_dotline_project(raw_bytes: bytes) -> DotlineProject:
    """Restore a `.dotline` CAD file cleanly."""
    payload = json.loads(raw_bytes.decode("utf-8"))
    if payload.get("format") != "dotline_project_v1":
        raise ValueError("Unrecognized .dotline project format.")
    w = int(payload["width"])
    h = int(payload["height"])
    grid = _rle_decode(payload["grid_rle"], (h, w))
    loom = LoomSpec.from_dict(payload.get("loom", {}))
    return DotlineProject(
        name=payload.get("name", "Dotline Design"),
        grid=grid,
        palette=payload.get("palette", []),
        loom=loom,
        source_kind=payload.get("source_kind", "cad_grid"),
        locked_indices=payload.get("locked_indices", []),
        notes=payload.get("notes", ""),
    )
