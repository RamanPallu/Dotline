"""Format exporter registry and unified export/import entrypoints."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Dict, List, Any, Tuple

from dotline.core.project import DotlineProject


@dataclass
class FormatSpec:
    format_id: str
    extension: str
    label: str
    category: str       # "loom_cad" | "preview" | "vector_spec" | "project"
    description: str
    mime_type: str
    recommended: bool = False
    exporter: Callable[..., Tuple[bytes, str]] | None = None


class FormatRegistry:
    def __init__(self) -> None:
        self._formats: Dict[str, FormatSpec] = {}

    def register(self, spec: FormatSpec) -> None:
        self._formats[spec.format_id] = spec

    def list_formats(self) -> List[Dict[str, Any]]:
        return [
            {
                "id": f.format_id,
                "extension": f.extension,
                "label": f.label,
                "category": f.category,
                "description": f.description,
                "mime_type": f.mime_type,
                "recommended": f.recommended,
            }
            for f in self._formats.values()
        ]

    def export(self, project: DotlineProject, format_id: str, **options: Any) -> Tuple[bytes, str, str]:
        """Export `project` in `format_id`. Returns `(raw_bytes, filename, mime_type)`."""
        if format_id not in self._formats:
            raise KeyError(f"Unsupported export format '{format_id}'.")
        spec = self._formats[format_id]
        assert spec.exporter is not None
        data, filename = spec.exporter(project, **options)
        return data, filename, spec.mime_type
