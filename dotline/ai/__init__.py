"""Extensible AI & Computer Vision extraction pipeline for Dotline."""

from dotline.ai.base import BaseSketchExtractor, ExtractionConfig, ExtractionResult
from dotline.ai.registry import ExtractorRegistry, default_registry
from dotline.ai.classical import ClassicalSilkExtractor

__all__ = [
    "BaseSketchExtractor",
    "ExtractionConfig",
    "ExtractionResult",
    "ExtractorRegistry",
    "default_registry",
    "ClassicalSilkExtractor",
]
