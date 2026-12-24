"""Abstract contract for pluggable sketch & motif extractors (CV and future AI models)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Dict, Any, Optional

import numpy as np


@dataclass
class ExtractionConfig:
    """User-friendly parameters passed to any sketch/motif extractor."""

    source_kind: str = "saree_photo"  # "saree_photo" | "sketch" | "cad_grid"
    detail: float = 0.55              # 0.0 (minimal bold contours) .. 1.0 (fine interior details)
    cleanliness: float = 0.55         # 0.0 (raw) .. 1.0 (aggressive speckle & texture suppression)
    invert: bool = False              # Swap foreground/background polarity
    auto_polish: bool = False         # Apply 1-px morphological line polish to extracted lines
    style: str = "brocade_solid"      # "brocade_solid" | "line_sketch" | "multi_color"
    extra: Dict[str, Any] = field(default_factory=dict)


@dataclass
class ExtractionResult:
    """Standardized output produced by every Classical CV or AI extractor."""

    drawing_gray: np.ndarray          # (H, W) uint8: 0 = black ink line, 255 = pure white paper
    foreground_mask: np.ndarray       # (H, W) uint8: 255 = solid motif region, 0 = ground
    brocade_binary: np.ndarray        # (H, W) uint8: 255 = motif minus interior detail lines, 0 = ground
    extractor_id: str
    confidence: float = 1.0
    diagnostics: Dict[str, Any] = field(default_factory=dict)


class BaseSketchExtractor(ABC):
    """Base interface for all classical and AI-powered saree image extractors.

    Future deep learning models (PyTorch ControlNet, Segment Anything, Diffusion
    Line-Art extractors, ONNX models, or Vision LLMs) implement this single
    interface and register into ``dotline.ai.default_registry``.
    """

    extractor_id: str = "base"
    display_name: str = "Base Extractor"
    description: str = ""
    is_ai_model: bool = False
    requires_network: bool = False

    @classmethod
    def is_available(cls) -> bool:
        """Return True if required runtime libraries/weights are installed."""
        return True

    @abstractmethod
    def extract(self, image_rgb: np.ndarray, config: Optional[ExtractionConfig] = None) -> ExtractionResult:
        """Convert an input RGB image ``(H, W, 3) uint8`` into clean loom-ready drawings/masks."""

    def metadata(self) -> Dict[str, Any]:
        return {
            "id": self.extractor_id,
            "name": self.display_name,
            "description": self.description,
            "is_ai_model": self.is_ai_model,
            "requires_network": self.requires_network,
            "available": self.is_available(),
        }
