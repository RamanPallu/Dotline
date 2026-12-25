"""Zero-Compression Uncompressed Tile Transport & `.dlraw` Native Container Store."""

from __future__ import annotations

import json
import struct
from typing import Any, Dict, Optional, Tuple

import numpy as np

from dotline.native import native_pack_1bit, native_unpack_1bit
from dotline.onepx.models import (
    GuideSpec,
    OnePxCalibration,
    OnePxProject,
    PipelineConfig,
)

DLRAW_MAGIC = b"DLRAW001"


def slice_uncompressed_tile(
    grid: np.ndarray,
    x0: int,
    y0: int,
    tw: int,
    th: int,
    stride_step: int = 1,
) -> Tuple[bytes, int, int]:
    """Slice raw uncompressed `[y0:y0+th, x0:x0+tw]` viewport window (max-pooling on stride > 1)."""
    h, w = grid.shape
    cx0 = max(0, min(w, int(x0)))
    cy0 = max(0, min(h, int(y0)))
    cx1 = max(cx0, min(w, int(x0) + max(1, int(tw))))
    cy1 = max(cy0, min(h, int(y0) + max(1, int(th))))
    step = max(1, int(stride_step))

    sub = grid[cy0:cy1, cx0:cx1]
    if step > 1 and sub.size > 0:
        sh, sw = sub.shape
        out_h = max(1, (sh + step - 1) // step)
        out_w = max(1, (sw + step - 1) // step)
        # Preserve 1-px lines cleanly via max-pool over each stride x stride block
        pad_h = out_h * step - sh
        pad_w = out_w * step - sw
        padded = np.pad(sub, ((0, pad_h), (0, pad_w)), mode="constant", constant_values=0) if (pad_h or pad_w) else sub
        pooled = padded.reshape(out_h, step, out_w, step).max(axis=(1, 3))
        arr = np.ascontiguousarray(np.where(pooled > 0, np.uint8(1), np.uint8(0)))
        return arr.tobytes(), int(arr.shape[1]), int(arr.shape[0])

    arr = np.ascontiguousarray(np.where(sub > 0, np.uint8(1), np.uint8(0)))
    return arr.tobytes(), int(arr.shape[1]), int(arr.shape[0])


def serialize_dlraw_uncompressed(project: OnePxProject) -> bytes:
    """Serialize complete project with ZERO compression (raw 1-bit packed grid + verbatim original bytes).

    Binary layout (`DLRAW001`):
      - 8 bytes magic `DLRAW001`
      - 4 bytes uint32 meta JSON length (`meta_len`)
      - 4 bytes uint32 packed 1-bit grid length (`grid_len`)
      - 4 bytes uint32 verbatim original bytes length (`orig_len`)
      - UTF-8 meta JSON (`ends`, `picks`, `calibration`, `pipeline`, `guides`, `fix_log`, ...)
      - Raw bit-packed binary grid (`ceil(ends/8) * picks` bytes — zero compression loss)
      - Verbatim `original_bytes`
    """
    meta: Dict[str, Any] = {
        "format": "dlraw_v1",
        "name": project.name,
        "ends": project.ends,
        "picks": project.picks,
        "original_width": project.original_width,
        "original_height": project.original_height,
        "auto_detected_mode": project.auto_detected_mode,
        "original_filename": project.original_filename,
        "original_ext": project.original_ext,
        "calibration": project.calibration.to_dict(),
        "pipeline": project.pipeline.to_dict(),
        "guides": project.guides.to_dict(),
        "fix_log": project.fix_log,
    }
    meta_bytes = json.dumps(meta, separators=(",", ":")).encode("utf-8")
    packed_grid, _, _ = native_pack_1bit(project.grid)
    orig = project.original_bytes or b""

    header = DLRAW_MAGIC + struct.pack("<III", len(meta_bytes), len(packed_grid), len(orig))
    return header + meta_bytes + packed_grid + orig


def load_dlraw_uncompressed(raw: bytes) -> OnePxProject:
    """Load an uncompressed `.dlraw` native binary CAD container cleanly."""
    if len(raw) < 20 or raw[:8] != DLRAW_MAGIC:
        raise ValueError("Invalid .dlraw magic header.")
    meta_len, grid_len, orig_len = struct.unpack("<III", raw[8:20])
    pos = 20
    meta = json.loads(raw[pos : pos + meta_len].decode("utf-8"))
    pos += meta_len
    packed_grid = raw[pos : pos + grid_len]
    pos += grid_len
    orig = raw[pos : pos + orig_len] if orig_len > 0 else None

    ends = int(meta["ends"])
    picks = int(meta["picks"])
    grid = native_unpack_1bit(packed_grid, ends, picks)
    return OnePxProject(
        name=str(meta.get("name", "DLRAW_Design")),
        grid=grid,
        calibration=OnePxCalibration.from_dict(meta.get("calibration", {})),
        pipeline=PipelineConfig.from_dict(meta.get("pipeline", {})),
        guides=GuideSpec.from_dict(meta.get("guides", {})),
        original_bytes=orig,
        original_filename=str(meta.get("original_filename", "")),
        original_ext=str(meta.get("original_ext", "")),
        original_width=meta.get("original_width"),
        original_height=meta.get("original_height"),
        auto_detected_mode=meta.get("auto_detected_mode"),
        fix_log=meta.get("fix_log") or [],
    )
