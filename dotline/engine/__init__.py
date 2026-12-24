"""CAD Image Processing & Jacquard Optimization Engines."""

from dotline.engine.cloth_sim import render_cloth_preview
from dotline.engine.converter import (
    build_loom_project_from_image,
    decode_image_bytes,
    extract_drawing_preview,
    rgb_to_indexed_quantized,
)
from dotline.engine.float_guard import analyze_floats, bind_long_floats
from dotline.engine.geometry import fit_shape_from_stroke, rasterize_shape
from dotline.engine.jaal_maker import extract_submotifs, generate_dense_jaal
from dotline.engine.line_cleaner import clean_outlines_grid, thin_binary_mask
from dotline.engine.resizer import resize_grid

__all__ = [
    "analyze_floats",
    "bind_long_floats",
    "build_loom_project_from_image",
    "clean_outlines_grid",
    "decode_image_bytes",
    "extract_drawing_preview",
    "extract_submotifs",
    "fit_shape_from_stroke",
    "generate_dense_jaal",
    "rasterize_shape",
    "render_cloth_preview",
    "resize_grid",
    "rgb_to_indexed_quantized",
    "thin_binary_mask",
]
