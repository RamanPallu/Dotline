"""Plugin registry for classical CV and future AI sketch/motif extractors."""

from __future__ import annotations

from typing import Dict, List, Type, Any

from dotline.ai.base import BaseSketchExtractor
from dotline.ai.classical import ClassicalSilkExtractor


class ExtractorRegistry:
    """Thread-safe registry for pluggable image-to-drawing extractors."""

    def __init__(self) -> None:
        self._extractors: Dict[str, Type[BaseSketchExtractor]] = {}

    def register(self, cls: Type[BaseSketchExtractor]) -> Type[BaseSketchExtractor]:
        self._extractors[cls.extractor_id] = cls
        return cls

    def get(self, extractor_id: str) -> BaseSketchExtractor:
        if extractor_id not in self._extractors:
            raise KeyError(f"Unknown extractor '{extractor_id}'. Available: {list(self._extractors)}")
        cls = self._extractors[extractor_id]
        if not cls.is_available():
            raise RuntimeError(f"Extractor '{extractor_id}' dependencies or model weights are not installed.")
        return cls()

    def list_extractors(self) -> List[Dict[str, Any]]:
        items: List[Dict[str, Any]] = []
        for cls in self._extractors.values():
            items.append(
                {
                    "id": cls.extractor_id,
                    "name": cls.display_name,
                    "description": cls.description,
                    "is_ai_model": cls.is_ai_model,
                    "requires_network": cls.requires_network,
                    "available": cls.is_available(),
                }
            )
        return items


default_registry = ExtractorRegistry()
default_registry.register(ClassicalSilkExtractor)
