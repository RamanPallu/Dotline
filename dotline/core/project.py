"""Core DotlineProject data model holding the indexed loom grid and metadata."""

from __future__ import annotations

import base64
import io
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Dict, List, Any, Optional

import numpy as np
from PIL import Image

from dotline.core.loom import LoomSpec
from dotline.core.presets import DEFAULT_LOOM_PALETTE


def hex_to_rgba(hex_color: str) -> tuple[int, int, int, int]:
    """Convert `#RRGGBB` or `#RRGGBBAA` to RGBA tuple."""
    h = hex_color.strip().lstrip("#")
    if len(h) == 6:
        return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), 255
    if len(h) == 8:
        return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), int(h[6:8], 16)
    return 0, 0, 0, 255


def hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    r, g, b, _ = hex_to_rgba(hex_color)
    return r, g, b


@dataclass
class DotlineProject:
    """In-memory representation of an active Jacquard saree CAD project.

    The core weaving matrix ``grid`` is a 2D ``uint8`` NumPy array of shape
    ``(height, width)`` where each value is an index into ``palette``.
    Index ``0`` always represents ground/warp base.
    """

    name: str
    grid: np.ndarray
    palette: List[str] = field(default_factory=lambda: list(DEFAULT_LOOM_PALETTE))
    loom: LoomSpec = field(default_factory=LoomSpec)
    project_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    source_kind: str = "saree_photo"
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    locked_indices: List[int] = field(default_factory=list)
    notes: str = ""
    original_image_b64: Optional[str] = None
    drawing_image_b64: Optional[str] = None

    def __post_init__(self) -> None:
        self.grid = np.asarray(self.grid, dtype=np.uint8)
        if self.grid.ndim != 2:
            raise ValueError(f"Project grid must be 2D (height, width), got shape {self.grid.shape}")
        if not self.palette:
            self.palette = list(DEFAULT_LOOM_PALETTE)
        max_idx = int(self.grid.max()) if self.grid.size else 0
        while len(self.palette) <= max_idx:
            self.palette.append(DEFAULT_LOOM_PALETTE[len(self.palette) % len(DEFAULT_LOOM_PALETTE)])

    @property
    def height(self) -> int:
        return int(self.grid.shape[0])

    @property
    def width(self) -> int:
        return int(self.grid.shape[1])

    def copy(self) -> "DotlineProject":
        return DotlineProject(
            name=self.name,
            grid=self.grid.copy(),
            palette=list(self.palette),
            loom=LoomSpec.from_dict(self.loom.to_dict()),
            project_id=self.project_id,
            source_kind=self.source_kind,
            created_at=self.created_at,
            locked_indices=list(self.locked_indices),
            notes=self.notes,
            original_image_b64=self.original_image_b64,
            drawing_image_b64=self.drawing_image_b64,
        )

    def to_rgb_array(self) -> np.ndarray:
        """Render the indexed loom grid as an `(H, W, 3)` uint8 RGB image."""
        lut = np.zeros((256, 3), dtype=np.uint8)
        for i, hex_c in enumerate(self.palette[:256]):
            lut[i] = hex_to_rgb(hex_c)
        return lut[self.grid]

    def to_png_base64(self) -> str:
        """Encode the crisp indexed grid as a lossless PNG data URL."""
        rgb = self.to_rgb_array()
        img = Image.fromarray(rgb, mode="RGB")
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")

    def color_stats(self) -> List[Dict[str, Any]]:
        """Return pixel counts and coverage percentages for used palette entries."""
        total = max(1, int(self.grid.size))
        counts = np.bincount(self.grid.ravel(), minlength=len(self.palette))
        stats: List[Dict[str, Any]] = []
        for idx in range(len(self.palette)):
            cnt = int(counts[idx]) if idx < len(counts) else 0
            if cnt > 0 or idx < 2:
                stats.append(
                    {
                        "index": idx,
                        "color": self.palette[idx],
                        "pixels": cnt,
                        "percent": round((cnt / total) * 100.0, 2),
                        "locked": idx in self.locked_indices,
                    }
                )
        return stats

    def to_api_dict(self, include_grid_b64: bool = True) -> Dict[str, Any]:
        """Serialize project state for the desktop UI."""
        cloth = self.loom.calculate_cloth(self.width, self.height)
        payload: Dict[str, Any] = {
            "project_id": self.project_id,
            "name": self.name,
            "width": self.width,
            "height": self.height,
            "palette": self.palette,
            "loom": self.loom.to_dict(),
            "cloth": cloth.to_dict(),
            "source_kind": self.source_kind,
            "locked_indices": self.locked_indices,
            "color_stats": self.color_stats(),
            "created_at": self.created_at,
            "notes": self.notes,
        }
        if include_grid_b64:
            # Pack raw uint8 grid bytes directly for instant 60fps HTML5 canvas rendering
            payload["grid_b64"] = base64.b64encode(self.grid.tobytes()).decode("ascii")
        return payload
