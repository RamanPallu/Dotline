"""Loom specification and weave-as-seen physical dimension calculations."""

from __future__ import annotations

from dataclasses import dataclass, asdict
from typing import Dict, Any, Tuple


@dataclass
class ClothCalculation:
    """Computed loom & physical cloth metrics for a design grid."""

    width_px: int
    height_px: int
    ends: int
    picks: int
    epi: float
    ppi: float
    cloth_width_in: float
    cloth_height_in: float
    cloth_width_cm: float
    cloth_height_cm: float
    aspect_stretch_pct: float
    recommended_hooks: int

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def recommend_jacquard_hooks(ends: int) -> int:
    """Return the smallest standard Jacquard hook capacity fitting `ends`."""
    standard_hooks = [400, 600, 800, 1200, 1344, 1440, 2400, 2688, 3200, 4800, 5376, 6144, 10752]
    for cap in standard_hooks:
        if ends <= cap:
            return cap
    return ((ends + 1199) // 1200) * 1200


@dataclass
class LoomSpec:
    """Physical loom density and target width configuration."""

    epi: float = 192.0
    ppi: float = 60.0
    cloth_width_in: float = 7.0
    preset_id: str = "kanjivaram_body"
    hooks: int = 1344

    def __post_init__(self) -> None:
        self.epi = max(1.0, float(self.epi))
        self.ppi = max(1.0, float(self.ppi))
        self.cloth_width_in = max(0.25, float(self.cloth_width_in))
        self.hooks = max(8, int(self.hooks))

    @property
    def pixel_aspect_ratio(self) -> float:
        """Physical cell height / cell width ratio (`EPI / PPI`).

        When EPI > PPI (e.g. 192 EPI vs 60 PPI), each woven cell is physically
        taller than it is wide by `EPI / PPI`.
        """
        return self.epi / self.ppi

    def target_grid_size(
        self,
        source_width: int,
        source_height: int,
        proportion_mode: str = "weave_as_seen",
        target_width_px: int | None = None,
        target_height_px: int | None = None,
    ) -> Tuple[int, int]:
        """Compute target `(width_px, height_px)` honoring EPI/PPI weave physics.

        Args:
            source_width: Original image width in pixels.
            source_height: Original image height in pixels.
            proportion_mode:
                - ``weave_as_seen``: Adjusts rows by ``PPI / EPI`` so woven cloth matches
                  the visual aspect ratio of the input image.
                - ``keep_px_ratio``: Keeps raw pixel aspect ratio unchanged.
                - ``free``: Uses explicit ``target_width_px`` and ``target_height_px``.
            target_width_px: Optional explicit warp ends override.
            target_height_px: Optional explicit weft picks override.
        """
        src_w = max(1, int(source_width))
        src_h = max(1, int(source_height))

        w_px = int(round(target_width_px)) if target_width_px else max(8, int(round(self.cloth_width_in * self.epi)))

        if proportion_mode == "free" and target_height_px:
            h_px = max(8, int(round(target_height_px)))
        elif proportion_mode == "keep_px_ratio":
            h_px = max(8, int(round(w_px * (src_h / src_w))))
        else:
            # weave_as_seen: physical height = physical width * (src_h / src_w)
            # height_px = physical_height_in * PPI = (w_px / EPI) * (src_h / src_w) * PPI
            h_px = max(8, int(round(w_px * (src_h / src_w) * (self.ppi / self.epi))))

        return w_px, h_px

    def calculate_cloth(self, width_px: int, height_px: int) -> ClothCalculation:
        """Compute exact cloth measurements for a pixel grid."""
        w = max(1, int(width_px))
        h = max(1, int(height_px))
        cloth_w_in = w / self.epi
        cloth_h_in = h / self.ppi
        stretch_pct = (self.epi / self.ppi - 1.0) * 100.0
        return ClothCalculation(
            width_px=w,
            height_px=h,
            ends=w,
            picks=h,
            epi=round(self.epi, 2),
            ppi=round(self.ppi, 2),
            cloth_width_in=round(cloth_w_in, 3),
            cloth_height_in=round(cloth_h_in, 3),
            cloth_width_cm=round(cloth_w_in * 2.54, 2),
            cloth_height_cm=round(cloth_h_in * 2.54, 2),
            aspect_stretch_pct=round(stretch_pct, 1),
            recommended_hooks=recommend_jacquard_hooks(w),
        )

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "LoomSpec":
        return cls(
            epi=data.get("epi", 192.0),
            ppi=data.get("ppi", 60.0),
            cloth_width_in=data.get("cloth_width_in", 7.0),
            preset_id=data.get("preset_id", "kanjivaram_body"),
            hooks=data.get("hooks", 1344),
        )
