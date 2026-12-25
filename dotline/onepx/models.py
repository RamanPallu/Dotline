"""Data models, presets, and compressed history for 1-Px Line Studio."""

from __future__ import annotations

import uuid
import zlib
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

SECTION_TYPES: Tuple[str, ...] = (
    "border",
    "body",
    "pallu",
    "buti",
    "jaal",
    "blouse",
    "custom",
)

REPEAT_TYPES: Tuple[str, ...] = (
    "straight",
    "half_drop",
    "brick_3",
    "brick_4",
    "mirror",
)

ONEPX_PRESETS: List[Dict[str, Any]] = [
    {
        "id": "banarasi_border_600",
        "name": "Banarasi Border 600 Hooks",
        "section_type": "border",
        "total_hooks": 600,
        "epi": 160.0,
        "ppi": 80.0,
        "target_ends": 600,
        "target_picks": 300,
        "connectivity": 8,
        "cad_fill_mode": "4-way",
        "description": "Classic 600-hook Banarasi border repeat at 160 EPI × 80 PPI",
    },
    {
        "id": "kanjivaram_buti",
        "name": "Kanjivaram Buti",
        "section_type": "buti",
        "total_hooks": 1344,
        "epi": 192.0,
        "ppi": 60.0,
        "target_ends": 224,
        "target_picks": 112,
        "connectivity": 8,
        "cad_fill_mode": "4-way",
        "description": "Single motif repeat (divides 1344 hooks cleanly ×6) at 192×60",
    },
    {
        "id": "kanjivaram_pallu",
        "name": "Kanjivaram Pallu 2400 Hooks",
        "section_type": "pallu",
        "total_hooks": 2400,
        "epi": 192.0,
        "ppi": 72.0,
        "target_ends": 2400,
        "target_picks": 1600,
        "connectivity": 4,
        "cad_fill_mode": "8-way",
        "description": "Full 2400-hook pallu panel with 4-connected leak-proof outlines",
    },
    {
        "id": "paithani_border_600",
        "name": "Paithani Border 600 Hooks",
        "section_type": "border",
        "total_hooks": 600,
        "epi": 120.0,
        "ppi": 84.0,
        "target_ends": 600,
        "target_picks": 420,
        "connectivity": 8,
        "cad_fill_mode": "4-way",
        "description": "Paithani parrot/lotus border tuned for 120 EPI × 84 PPI",
    },
    {
        "id": "fine_jaal_1200",
        "name": "Fine Jaal Body 1200 Hooks",
        "section_type": "jaal",
        "total_hooks": 1200,
        "epi": 160.0,
        "ppi": 80.0,
        "target_ends": 400,
        "target_picks": 300,
        "connectivity": 8,
        "cad_fill_mode": "4-way",
        "description": "Seamless all-over jaal tile (divides 1200 hooks cleanly ×3)",
    },
    {
        "id": "square_graph_400",
        "name": "Square Graph 1:1 (400 Hooks)",
        "section_type": "custom",
        "total_hooks": 400,
        "epi": 100.0,
        "ppi": 100.0,
        "target_ends": 400,
        "target_picks": 400,
        "connectivity": 8,
        "cad_fill_mode": "4-way",
        "description": "Square 1:1 pixel graph for handloom card punches & sketches",
    },
]

NUMBERING_PRESETS: List[Dict[str, Any]] = [
    {
        "id": "banarasi_2688_8x8",
        "name": "Banarasi 2688 hooks 8×8",
        "total_hooks": 2688,
        "group_step_ends": 8,
        "group_step_picks": 8,
        "epi": 192.0,
        "ppi": 72.0,
        "end_origin": "left",
        "pick_origin": "bottom",
        "hook_start": 1,
        "selvedge_offset": 0,
    },
    {
        "id": "surat_1344",
        "name": "Surat 1344 hooks",
        "total_hooks": 1344,
        "group_step_ends": 8,
        "group_step_picks": 8,
        "epi": 160.0,
        "ppi": 60.0,
        "end_origin": "left",
        "pick_origin": "bottom",
        "hook_start": 1,
        "selvedge_offset": 0,
    },
    {
        "id": "kanjivaram_2400_8x12",
        "name": "Kanjivaram 2400 hooks 8×12",
        "total_hooks": 2400,
        "group_step_ends": 8,
        "group_step_picks": 12,
        "epi": 192.0,
        "ppi": 64.0,
        "end_origin": "left",
        "pick_origin": "bottom",
        "hook_start": 1,
        "selvedge_offset": 0,
    },
    {
        "id": "standard_10x10",
        "name": "Point Paper 10×10",
        "total_hooks": 1200,
        "group_step_ends": 10,
        "group_step_picks": 10,
        "epi": 100.0,
        "ppi": 100.0,
        "end_origin": "left",
        "pick_origin": "bottom",
        "hook_start": 1,
        "selvedge_offset": 0,
    },
]

CUSTOM_NUMBERING_PRESETS: Dict[str, Dict[str, Any]] = {}


def default_saree_end_bands(ends: int) -> List[Dict[str, Any]]:
    """Build valid default saree vertical section bands summing cleanly to `ends` (N6)."""
    if ends < 32:
        return [{"axis": "end", "name": "Body", "start": 1, "end": max(1, ends), "color": "#dff3e7"}]
    selv = max(4, min(48, round(ends * 0.04)))
    border = max(8, min(160, round(ends * 0.14)))
    kinar = max(4, min(64, round(ends * 0.04)))
    used = 2 * (selv + border + kinar)
    if used >= ends:
        return [{"axis": "end", "name": "Body", "start": 1, "end": ends, "color": "#dff3e7"}]
    pos = 1
    bands: List[Dict[str, Any]] = []
    for name, w, color in [
        ("Selvedge L", selv, "#f3e8ff"),
        ("Border L", border, "#ffe5b4"),
        ("Guard (Kinar)", kinar, "#fff3cd"),
        ("Body", ends - used, "#dff3e7"),
        ("Guard", kinar, "#fff3cd"),
        ("Border R", border, "#ffe5b4"),
        ("Selvedge R", selv, "#f3e8ff"),
    ]:
        if w > 0:
            bands.append({"axis": "end", "name": name, "start": pos, "end": pos + w - 1, "color": color})
            pos += w
    return bands


def default_saree_pick_bands(picks: int) -> List[Dict[str, Any]]:
    """Build default horizontal pick bands summing cleanly to `picks` (N6)."""
    if picks < 24:
        return [{"axis": "pick", "name": "Body", "start": 1, "end": max(1, picks), "color": "#dff3e7"}]
    blouse = max(4, round(picks * 0.15))
    pallu = max(4, round(picks * 0.25))
    p_start = max(2, round(picks * 0.05))
    body = picks - (blouse + pallu + p_start)
    if body < 4:
        return [{"axis": "pick", "name": "Body", "start": 1, "end": picks, "color": "#dff3e7"}]
    pos = 1
    bands: List[Dict[str, Any]] = []
    for name, h, color in [
        ("Body", body, "#dff3e7"),
        ("Pallu start", p_start, "#fff3cd"),
        ("Pallu", pallu, "#fde2e4"),
        ("Blouse", blouse, "#cfe2ff"),
    ]:
        if h > 0:
            bands.append({"axis": "pick", "name": name, "start": pos, "end": pos + h - 1, "color": color})
            pos += h
    return bands


@dataclass
class OnePxCalibration:
    """Loom, point-paper, and saree section calibration. Output WxH locks to uploaded WxH unless unlocked."""

    total_hooks: int = 1344
    epi: float = 192.0
    ppi: float = 60.0
    target_ends: int = 400
    target_picks: int = 300
    size_locked: bool = True
    end_origin: str = "left"             # "left" | "right" (N2)
    pick_origin: str = "bottom"          # "bottom" | "top" (N3)
    flip_for_loom: bool = False          # Explicit grid flip only (N3)
    grid_step: int = 8                   # Legacy alias synced with group_step_ends
    group_step_ends: int = 8             # 8 (default) / 10 / 12 / 16 / custom (N4)
    group_step_picks: int = 8            # Independent pick group interval (N4)
    cell_ratio_mode: str = "square"      # "square" | "point_paper" (N5 display only)
    hook_start: int = 1                  # First hook number (N6)
    selvedge_offset: int = 0             # Hook mapping offset (N6)
    show_hooks_on_ruler: bool = False    # Display hook numbers on end ruler (N6)
    repeat_ends: Optional[int] = None    # Optional repeat width overlay (N7)
    repeat_picks: Optional[int] = None   # Optional repeat height overlay (N7)
    end_bands: List[Dict[str, Any]] = field(default_factory=list)
    pick_bands: List[Dict[str, Any]] = field(default_factory=list)
    section_type: str = "body"
    aspect_correction: bool = False
    repeat_type: str = "straight"
    seamless_repeat: bool = False
    mirror_mode: str = "none"  # none | h | v | quad
    section_hooks: Optional[int] = None
    body_repeat_picks: Optional[int] = None

    def __post_init__(self) -> None:
        self.total_hooks = max(8, int(self.total_hooks))
        self.epi = max(1.0, float(self.epi))
        self.ppi = max(1.0, float(self.ppi))
        self.target_ends = max(1, min(32768, int(self.target_ends)))
        self.target_picks = max(1, min(32768, int(self.target_picks)))
        self.size_locked = bool(self.size_locked)
        if self.end_origin not in ("left", "right"):
            self.end_origin = "left"
        if self.pick_origin not in ("bottom", "top"):
            self.pick_origin = "bottom"
        self.flip_for_loom = bool(self.flip_for_loom)
        self.group_step_ends = max(2, min(512, int(self.group_step_ends or self.grid_step or 8)))
        self.group_step_picks = max(2, min(512, int(self.group_step_picks or self.grid_step or 8)))
        self.grid_step = self.group_step_ends
        if self.cell_ratio_mode not in ("square", "point_paper"):
            self.cell_ratio_mode = "square"
        self.hook_start = int(self.hook_start)
        self.selvedge_offset = int(self.selvedge_offset)
        self.show_hooks_on_ruler = bool(self.show_hooks_on_ruler)
        self.repeat_ends = max(1, int(self.repeat_ends)) if self.repeat_ends else None
        self.repeat_picks = max(1, int(self.repeat_picks)) if self.repeat_picks else None
        self.end_bands = list(self.end_bands) if self.end_bands else []
        self.pick_bands = list(self.pick_bands) if self.pick_bands else []
        if self.section_type not in SECTION_TYPES:
            self.section_type = "custom"
        if self.repeat_type not in REPEAT_TYPES:
            self.repeat_type = "straight"
        if self.mirror_mode not in ("none", "h", "v", "quad"):
            self.mirror_mode = "none"
        if self.section_hooks is not None:
            self.section_hooks = max(8, int(self.section_hooks))
        if self.body_repeat_picks is not None:
            self.body_repeat_picks = max(1, int(self.body_repeat_picks))

    @property
    def effective_section_hooks(self) -> int:
        return self.section_hooks if self.section_hooks is not None else self.total_hooks

    @property
    def aspect_ratio(self) -> float:
        return self.epi / self.ppi

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "OnePxCalibration":
        legacy_step = data.get("grid_step", 8)
        g_ends = data.get("group_step_ends", legacy_step)
        g_picks = data.get("group_step_picks", legacy_step)
        return cls(
            total_hooks=data.get("total_hooks", 1344),
            epi=data.get("epi", 192.0),
            ppi=data.get("ppi", 60.0),
            target_ends=data.get("target_ends", 400),
            target_picks=data.get("target_picks", 300),
            size_locked=bool(data.get("size_locked", True)),
            end_origin=data.get("end_origin", "left"),
            pick_origin=data.get("pick_origin", "bottom"),
            flip_for_loom=bool(data.get("flip_for_loom", False)),
            grid_step=g_ends,
            group_step_ends=g_ends,
            group_step_picks=g_picks,
            cell_ratio_mode=data.get("cell_ratio_mode", "square"),
            hook_start=data.get("hook_start", 1),
            selvedge_offset=data.get("selvedge_offset", 0),
            show_hooks_on_ruler=bool(data.get("show_hooks_on_ruler", False)),
            repeat_ends=data.get("repeat_ends"),
            repeat_picks=data.get("repeat_picks"),
            end_bands=data.get("end_bands") or [],
            pick_bands=data.get("pick_bands") or [],
            section_type=data.get("section_type", "body"),
            aspect_correction=bool(data.get("aspect_correction", False)),
            repeat_type=data.get("repeat_type", "straight"),
            seamless_repeat=bool(data.get("seamless_repeat", False)),
            mirror_mode=data.get("mirror_mode", "none"),
            section_hooks=data.get("section_hooks"),
            body_repeat_picks=data.get("body_repeat_picks"),
        )


@dataclass
class GuideSpec:
    """Saree section guide markers (end/pick boundaries)."""

    selvedge_ends: int = 0
    border_ends: int = 0
    kinar_ends: int = 0
    body_start_end: int = 0
    custom_ends: List[int] = field(default_factory=list)
    custom_picks: List[int] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "GuideSpec":
        return cls(
            selvedge_ends=max(0, int(data.get("selvedge_ends", 0))),
            border_ends=max(0, int(data.get("border_ends", 0))),
            kinar_ends=max(0, int(data.get("kinar_ends", 0))),
            body_start_end=max(0, int(data.get("body_start_end", 0))),
            custom_ends=[int(v) for v in data.get("custom_ends", [])],
            custom_picks=[int(v) for v in data.get("custom_picks", [])],
        )


@dataclass
class PipelineConfig:
    """Deterministic processing configuration for art-faithful 1-Px line extraction."""

    line_mode: str = "centerline"          # centerline | outline | edge | vector
    auto_line_mode: bool = False           # Enabled on fresh uploads to auto-pick Centreline vs Outline
    connectivity: int = 8                  # 8 | 4
    cad_fill_mode: str = "4-way"           # 4-way | 8-way
    line_width: int = 1                    # 1 | 2 | 3 (1-px strict or symmetric 2/3-px CAD lines)
    simplicity_detail: float = 0.5         # 0.0 (Low) .. 1.0 (High)
    use_detail_macro: bool = True          # Detail slider drives threshold, noise & fragment limits

    # Pre-process (P2)
    enable_preprocess: bool = True
    brightness: float = 0.0                # -100..100
    contrast: float = 1.0                  # 0.3..2.5
    denoise_mode: str = "bilateral"        # none | bilateral | median
    denoise_strength: float = 0.25         # Light denoise preserving fine strokes
    remove_background: bool = False
    invert: bool = False

    # Faint / colored line extraction (L1-L5)
    light_line_sensitivity: int = 60       # 0..100 (default 60)
    min_faint_len: int = 6                 # min continuous px for isolated faint lines
    keep_faint_connected_only: bool = True # keep faint traces only if joined to strong lines
    enable_ridge_filter: bool = True       # tubular ridge/stroke enhancement
    remove_uneven_bg: bool = True          # remove scanner shading / paper gradient first
    color_extract_enabled: bool = False    # extract lines matching eyedropper colors
    extract_colors: List[List[int]] = field(default_factory=list)
    color_tolerance: int = 38              # RGB/Lab Euclidean color distance tolerance

    # Line extraction (P3)
    threshold_mode: str = "auto"           # auto | sauvola_hysteresis | otsu | adaptive | manual
    manual_threshold: int = 128            # 0..255
    morph_clean: int = 1                   # 0..3
    thin_algorithm: str = "zhang_suen"     # zhang_suen | guo_hall
    canny_low: int = 50                    # 5..250
    canny_high: int = 150                  # 10..255
    vector_tolerance: float = 1.2          # 0.2..6.0
    vector_smooth: float = 0.35            # 0.0..1.0

    # Post-clean (P4 / F1.4)
    enable_postclean: bool = True
    min_fragment_len: int = 3              # N (< 3 px removed)
    max_spur_len: int = 4                  # M (< 4 px spurs removed)
    enable_spur_prune: bool = True
    gap_bridge_px: int = 2                 # G (<= 2 px gaps closed)
    enable_gap_bridge: bool = True
    min_spacing_px: int = 1                # S: 1..3 (keep >= 1 px between separate lines)
    separate_touching_lines: bool = False  # Never shift art lines unless explicitly requested
    min_region_area: int = 6               # A (tiny regions flagged)
    straighten_sensitivity: float = 0.0    # 0.0 = never straighten or deform curves
    enable_straighten: bool = False

    def __post_init__(self) -> None:
        if self.line_mode not in ("centerline", "outline", "edge", "vector"):
            self.line_mode = "centerline"
        self.connectivity = 4 if int(self.connectivity) == 4 else 8
        self.cad_fill_mode = "8-way" if self.connectivity == 4 else "4-way"
        self.line_width = max(1, min(3, int(self.line_width)))
        self.simplicity_detail = float(np.clip(self.simplicity_detail, 0.0, 1.0))
        self.light_line_sensitivity = max(0, min(100, int(self.light_line_sensitivity)))
        self.min_faint_len = max(2, min(200, int(self.min_faint_len)))
        self.keep_faint_connected_only = bool(self.keep_faint_connected_only)
        self.enable_ridge_filter = bool(self.enable_ridge_filter)
        self.remove_uneven_bg = bool(self.remove_uneven_bg)
        self.color_extract_enabled = bool(self.color_extract_enabled)
        self.extract_colors = [[int(c[0]), int(c[1]), int(c[2])] for c in (self.extract_colors or []) if len(c) >= 3]
        self.color_tolerance = max(5, min(180, int(self.color_tolerance)))
        self.brightness = float(np.clip(self.brightness, -100.0, 100.0))
        self.contrast = float(np.clip(self.contrast, 0.3, 2.5))
        if self.denoise_mode not in ("none", "bilateral", "median"):
            self.denoise_mode = "bilateral"
        self.denoise_strength = float(np.clip(self.denoise_strength, 0.0, 1.0))
        if self.threshold_mode not in ("auto", "sauvola_hysteresis", "otsu", "adaptive", "manual"):
            self.threshold_mode = "auto"
        self.manual_threshold = max(0, min(255, int(self.manual_threshold)))
        self.morph_clean = max(0, min(3, int(self.morph_clean)))
        if self.thin_algorithm not in ("zhang_suen", "guo_hall"):
            self.thin_algorithm = "zhang_suen"
        self.canny_low = max(1, min(250, int(self.canny_low)))
        self.canny_high = max(self.canny_low + 5, min(255, int(self.canny_high)))
        self.vector_tolerance = float(np.clip(self.vector_tolerance, 0.1, 10.0))
        self.vector_smooth = float(np.clip(self.vector_smooth, 0.0, 1.0))
        self.min_fragment_len = max(1, min(100, int(self.min_fragment_len)))
        self.max_spur_len = max(0, min(50, int(self.max_spur_len)))
        self.gap_bridge_px = max(0, min(20, int(self.gap_bridge_px)))
        self.min_spacing_px = max(1, min(3, int(self.min_spacing_px)))
        self.min_region_area = max(1, min(500, int(self.min_region_area)))
        self.straighten_sensitivity = float(np.clip(self.straighten_sensitivity, 0.0, 1.0))

    def resolved(self) -> "PipelineConfig":
        """Apply unified Detail slider (Low <-> High) cleanly without altering art geometry."""
        if not self.use_detail_macro:
            return self
        d = self.simplicity_detail
        cfg = PipelineConfig.from_dict(self.to_dict())
        cfg.use_detail_macro = False
        # Medium (d=0.5) => min_fragment=3, max_spur=4, light denoise=0.25
        cfg.min_fragment_len = max(2, int(round(5 - d * 4)))
        cfg.max_spur_len = max(2, int(round(6 - d * 4)))
        cfg.denoise_strength = round(0.50 - d * 0.40, 2)
        cfg.morph_clean = 1 if d >= 0.2 else 2
        cfg.manual_threshold = int(round(105 + d * 55))
        return cfg

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "PipelineConfig":
        valid_fields = {f for f in cls.__dataclass_fields__}
        filtered = {k: v for k, v in data.items() if k in valid_fields}
        return cls(**filtered)


@dataclass
class ValidationIssue:
    """Single validation diagnostic pointing to an exact (end, pick) grid location."""

    issue_id: str
    code: str
    severity: str       # "error" | "warning"
    category: str
    message: str
    end: int
    pick: int
    count: int = 1
    fixable: bool = True
    details: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class ValidationReport:
    """Summary of all Loom-Ready checks on a 1-Px Line Studio grid."""

    status: str         # "loom_ready" | "warnings" | "errors"
    error_count: int
    warning_count: int
    issues: List[ValidationIssue] = field(default_factory=list)
    summary: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "status": self.status,
            "error_count": self.error_count,
            "warning_count": self.warning_count,
            "issues": [i.to_dict() for i in self.issues],
            "summary": self.summary,
        }


def _compress_binary_grid(grid: np.ndarray) -> Tuple[bytes, Tuple[int, int]]:
    h, w = grid.shape
    packed = np.packbits((grid > 0).astype(np.uint8).ravel())
    return zlib.compress(packed.tobytes(), level=1), (h, w)


def _decompress_binary_grid(blob: bytes, shape: Tuple[int, int]) -> np.ndarray:
    h, w = shape
    raw = np.frombuffer(zlib.decompress(blob), dtype=np.uint8)
    bits = np.unpackbits(raw)[: h * w]
    return bits.reshape((h, w)).astype(np.uint8)


class OnePxProject:
    """Self-contained project state for 1-Px Line Studio with 250-step compressed history (E5)."""

    MAX_HISTORY = 250

    def __init__(
        self,
        name: str = "Saree_1Px_Design",
        grid: Optional[np.ndarray] = None,
        calibration: Optional[OnePxCalibration] = None,
        pipeline: Optional[PipelineConfig] = None,
        guides: Optional[GuideSpec] = None,
        project_id: Optional[str] = None,
        original_bytes: Optional[bytes] = None,
        original_filename: str = "",
        original_ext: str = "",
        original_width: Optional[int] = None,
        original_height: Optional[int] = None,
        auto_detected_mode: Optional[str] = None,
        vector_paths: Optional[List[List[Tuple[float, float]]]] = None,
        fix_log: Optional[List[Dict[str, Any]]] = None,
    ) -> None:
        self.project_id = project_id or uuid.uuid4().hex[:12]
        self.name = name
        self.calibration = calibration or OnePxCalibration()
        self.pipeline = pipeline or PipelineConfig()
        self.guides = guides or GuideSpec()
        if grid is None:
            self.grid = np.zeros((self.calibration.target_picks, self.calibration.target_ends), dtype=np.uint8)
        else:
            self.grid = np.where(np.asarray(grid) > 0, np.uint8(1), np.uint8(0))
            self.calibration.target_picks, self.calibration.target_ends = self.grid.shape
        if not self.calibration.end_bands:
            self.calibration.end_bands = default_saree_end_bands(self.ends)
        if not self.calibration.pick_bands:
            self.calibration.pick_bands = default_saree_pick_bands(self.picks)
        self.original_bytes = original_bytes
        self.original_filename = original_filename
        self.original_ext = original_ext
        self.original_width = original_width if original_width is not None else self.ends
        self.original_height = original_height if original_height is not None else self.picks
        self.auto_detected_mode = auto_detected_mode or self.pipeline.line_mode
        self.vector_paths: List[List[Tuple[float, float]]] = vector_paths or []
        self.fix_log: List[Dict[str, Any]] = list(fix_log or [])
        self.created_at = datetime.now(timezone.utc).isoformat()
        self.undo_stack: List[Tuple[bytes, Tuple[int, int]]] = []
        self.redo_stack: List[Tuple[bytes, Tuple[int, int]]] = []
        self.last_report: Optional[ValidationReport] = None

    @property
    def ends(self) -> int:
        return int(self.grid.shape[1])

    @property
    def picks(self) -> int:
        return int(self.grid.shape[0])

    def push_undo(self) -> None:
        self.undo_stack.append(_compress_binary_grid(self.grid))
        if len(self.undo_stack) > self.MAX_HISTORY:
            self.undo_stack.pop(0)
        self.redo_stack.clear()

    def undo(self) -> bool:
        if not self.undo_stack:
            return False
        self.redo_stack.append(_compress_binary_grid(self.grid))
        blob, shape = self.undo_stack.pop()
        self.grid = _decompress_binary_grid(blob, shape)
        self.calibration.target_picks, self.calibration.target_ends = self.grid.shape
        return True

    def redo(self) -> bool:
        if not self.redo_stack:
            return False
        self.undo_stack.append(_compress_binary_grid(self.grid))
        blob, shape = self.redo_stack.pop()
        self.grid = _decompress_binary_grid(blob, shape)
        self.calibration.target_picks, self.calibration.target_ends = self.grid.shape
        return True

    def export_history(self) -> Dict[str, Any]:
        """Serialize compressed undo/redo stacks (up to 250 steps) for `.dotline1px` persistence (D5, E5)."""
        import base64
        return {
            "undo": [[base64.b64encode(b).decode("ascii"), list(sh)] for b, sh in self.undo_stack],
            "redo": [[base64.b64encode(b).decode("ascii"), list(sh)] for b, sh in self.redo_stack],
        }

    def restore_history(self, hist: Optional[Dict[str, Any]]) -> None:
        if not hist:
            return
        import base64
        self.undo_stack = [(base64.b64decode(b), (int(sh[0]), int(sh[1]))) for b, sh in hist.get("undo", [])][-self.MAX_HISTORY :]
        self.redo_stack = [(base64.b64decode(b), (int(sh[0]), int(sh[1]))) for b, sh in hist.get("redo", [])][-self.MAX_HISTORY :]

    def hook_for_end(self, end_1based: int) -> int:
        return int(self.calibration.hook_start) + (int(end_1based) - 1) + int(self.calibration.selvedge_offset)

    def section_for_coord(self, end_1based: int, pick_1based: int) -> str:
        end_name = ""
        for b in self.calibration.end_bands:
            if int(b.get("start", 0)) <= end_1based <= int(b.get("end", -1)):
                end_name = str(b.get("name", ""))
                break
        pick_name = ""
        for b in self.calibration.pick_bands:
            if int(b.get("start", 0)) <= pick_1based <= int(b.get("end", -1)):
                pick_name = str(b.get("name", ""))
                break
        if end_name and pick_name:
            return f"{end_name} / {pick_name}"
        return end_name or pick_name or "Unassigned"

    def to_meta_dict(self) -> Dict[str, Any]:
        cloth_w_in = round(self.ends / self.calibration.epi, 3)
        cloth_h_in = round(self.picks / self.calibration.ppi, 3)
        return {
            "project_id": self.project_id,
            "name": self.name,
            "ends": self.ends,
            "picks": self.picks,
            "active_pixels": int(np.count_nonzero(self.grid)),
            "cloth_width_in": cloth_w_in,
            "cloth_height_in": cloth_h_in,
            "cloth_width_cm": round(cloth_w_in * 2.54, 2),
            "cloth_height_cm": round(cloth_h_in * 2.54, 2),
            "has_original": self.original_bytes is not None,
            "original_filename": self.original_filename,
            "original_width": self.original_width,
            "original_height": self.original_height,
            "auto_detected_mode": self.auto_detected_mode,
            "can_undo": len(self.undo_stack) > 0,
            "can_redo": len(self.redo_stack) > 0,
            "undo_depth": len(self.undo_stack),
            "redo_depth": len(self.redo_stack),
            "fix_log_count": len(self.fix_log),
            "calibration": self.calibration.to_dict(),
            "pipeline": self.pipeline.to_dict(),
            "guides": self.guides.to_dict(),
            "created_at": self.created_at,
        }
