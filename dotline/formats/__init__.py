"""Unified format registry wiring all Dotline CAD exporters and importers."""

from __future__ import annotations

from dotline.formats.bmp_io import export_bmp_1bit, export_bmp_24bit, export_bmp_8bit
from dotline.formats.ep_io import export_ep_card, parse_ep_card
from dotline.formats.project_io import export_dotline_project, parse_dotline_project
from dotline.formats.raster_io import export_jpg_cloth, export_png_preview
from dotline.formats.registry import FormatRegistry, FormatSpec
from dotline.formats.spec_io import export_spec_csv
from dotline.formats.svg_io import export_svg
from dotline.formats.wif_io import export_wif, parse_wif

default_format_registry = FormatRegistry()

default_format_registry.register(
    FormatSpec(
        format_id="bmp_8bit",
        extension=".bmp",
        label="Loom-Ready Indexed BMP (8-bit)",
        category="loom_cad",
        description="Industry-standard indexed palette BMP with exact Ends × Picks cells for Jacquard CAD & looms.",
        mime_type="image/bmp",
        recommended=True,
        exporter=export_bmp_8bit,
    )
)
default_format_registry.register(
    FormatSpec(
        format_id="bmp_1bit",
        extension=".bmp",
        label="1-Bit Punch Card BMP (Monochrome)",
        category="loom_cad",
        description="Pure 2-tone black/white 1-bit BMP for punch card readers & single-shuttle Jacquard.",
        mime_type="image/bmp",
        exporter=export_bmp_1bit,
    )
)
default_format_registry.register(
    FormatSpec(
        format_id="bmp_24bit",
        extension=".bmp",
        label="24-Bit Full-Color BMP",
        category="loom_cad",
        description="Standard RGB BMP compatible with all Windows/Mac image & CAD viewers.",
        mime_type="image/bmp",
        exporter=export_bmp_24bit,
    )
)
default_format_registry.register(
    FormatSpec(
        format_id="jpg_cloth",
        extension=".jpg",
        label="Saree Cloth Preview (JPG)",
        category="preview",
        description="High-res JPEG scaled to true EPI/PPI cloth shape with realistic woven silk sheen.",
        mime_type="image/jpeg",
        recommended=True,
        exporter=export_jpg_cloth,
    )
)
default_format_registry.register(
    FormatSpec(
        format_id="png_grid",
        extension=".png",
        label="Crisp Grid / Preview (PNG)",
        category="preview",
        description="Lossless PNG image for sharp digital sharing or printouts.",
        mime_type="image/png",
        exporter=export_png_preview,
    )
)
default_format_registry.register(
    FormatSpec(
        format_id="wif",
        extension=".wif",
        label="Weaving Information File (.wif)",
        category="loom_cad",
        description="Universal open-standard WIF 1.1 threading, palette & liftplan file.",
        mime_type="text/plain",
        exporter=export_wif,
    )
)
default_format_registry.register(
    FormatSpec(
        format_id="ep_card",
        extension=".ep",
        label="Electronic Jacquard Card (.ep)",
        category="loom_cad",
        description="Compact Electronic Jacquard hook/pick weave matrix with EPI/PPI metadata.",
        mime_type="text/plain",
        exporter=export_ep_card,
    )
)
default_format_registry.register(
    FormatSpec(
        format_id="svg",
        extension=".svg",
        label="Vector Motif Outline (.svg)",
        category="vector_spec",
        description="Clean vector shapes grouped by weft color for CorelDRAW / Illustrator / laser.",
        mime_type="image/svg+xml",
        exporter=export_svg,
    )
)
default_format_registry.register(
    FormatSpec(
        format_id="spec_csv",
        extension=".csv",
        label="Loom Production Spec Sheet (.csv)",
        category="vector_spec",
        description="Spreadsheet with Ends, Picks, Hook Count, Cloth Size & Weft Color %.",
        mime_type="text/csv",
        exporter=export_spec_csv,
    )
)
default_format_registry.register(
    FormatSpec(
        format_id="dotline_project",
        extension=".dotline",
        label="Dotline CAD Project (.dotline)",
        category="project",
        description="Lossless editable project file keeping all loom specs, palette & layers.",
        mime_type="application/json",
        exporter=export_dotline_project,
    )
)

__all__ = [
    "default_format_registry",
    "parse_wif",
    "parse_ep_card",
    "parse_dotline_project",
]
