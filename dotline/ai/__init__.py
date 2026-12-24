"""Extensible AI & Computer Vision extraction pipeline for Dotline."""

from dotline.ai.base import BaseSketchExtractor, ExtractionConfig, ExtractionResult
from dotline.ai.registry import ExtractorRegistry, default_registry
from dotline.ai.classical import ClassicalSilkExtractor
from dotline.ai.shape_fitter import (
    BasePunchShapeFitter,
    ShapeFitConfig,
    ShapeFitResult,
    SmartCurveShapeFitter,
)

__all__ = [
    "BaseSketchExtractor",
    "BasePunchShapeFitter",
    "ExtractionConfig",
    "ExtractionResult",
    "ExtractorRegistry",
    "ShapeFitConfig",
    "ShapeFitResult",
    "SmartCurveShapeFitter",
    "default_registry",
    "ClassicalSilkExtractor",
]
