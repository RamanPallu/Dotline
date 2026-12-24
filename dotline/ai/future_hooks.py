"""Extensible future AI hooks (PyTorch / ONNX / Gemini Vision templates).

Register any subclass in ``dotline.ai.default_registry`` once model weights or
API credentials are configured. See ``docs/ROADMAP.md`` for integration steps.
"""

from __future__ import annotations

from typing import Optional

import numpy as np

from dotline.ai.base import BaseSketchExtractor, ExtractionConfig, ExtractionResult


class PyTorchControlNetHook(BaseSketchExtractor):
    """Future hook for local PyTorch / ONNX Hed/Lineart/ControlNet saree sketch extraction."""

    extractor_id = "pytorch_lineart"
    display_name = "AI Line-Art Model (PyTorch / ONNX)"
    description = "Plug in a fine-tuned PyTorch or ONNX saree motif-to-sketch neural model."
    is_ai_model = True
    requires_network = False

    @classmethod
    def is_available(cls) -> bool:
        try:
            import torch  # noqa: F401
            return False  # Enable once weights path is configured
        except ImportError:
            return False

    def extract(self, image_rgb: np.ndarray, config: Optional[ExtractionConfig] = None) -> ExtractionResult:
        raise NotImplementedError(
            "PyTorchLineart model weights not configured. See docs/ROADMAP.md to attach weights."
        )


class GeminiVisionExtractorHook(BaseSketchExtractor):
    """Future hook for Gemini Vision / multimodal clean motif extraction & weave tagging."""

    extractor_id = "gemini_vision"
    display_name = "Gemini Vision Motif Extractor (Cloud AI)"
    description = "Uses Gemini multimodal models to isolate complex saree pallu/border motifs cleanly."
    is_ai_model = True
    requires_network = True

    @classmethod
    def is_available(cls) -> bool:
        return False  # Enable when GEMINI_API_KEY and prompt pipeline are activated

    def extract(self, image_rgb: np.ndarray, config: Optional[ExtractionConfig] = None) -> ExtractionResult:
        raise NotImplementedError(
            "GeminiVisionExtractorHook is an extension point. Configure GEMINI_API_KEY to activate."
        )
