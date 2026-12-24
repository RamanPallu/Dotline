"""True-density & realistic woven cloth renderer for JPG/PNG previews."""

from __future__ import annotations

import numpy as np
from PIL import Image

from dotline.core.loom import LoomSpec
from dotline.core.project import DotlineProject


def render_cloth_preview(
    project: DotlineProject,
    true_density: bool = True,
    weave_texture: bool = True,
    max_output_dim: int = 2400,
) -> Image.Image:
    """Render project to a crisp RGB image honoring physical EPI/PPI aspect ratio.

    When ``weave_texture`` is enabled, draws realistic silk warp/weft interlacing
    micro-shading across each loom cell for client-ready presentation JPGs.
    """
    rgb = project.to_rgb_array()
    h, w, _ = rgb.shape
    loom: LoomSpec = project.loom

    aspect = loom.pixel_aspect_ratio if true_density else 1.0

    # Determine clean upscaled pixel dimensions per cell for woven texture rendering
    if weave_texture:
        base_cell_w = max(2, min(8, max_output_dim // max(w, int(h * aspect))))
        cell_w = base_cell_w
        cell_h = max(2, int(round(base_cell_w * aspect)))
        # Keep output bounded below max_output_dim
        if w * cell_w > max_output_dim or h * cell_h > max_output_dim:
            scale = min(max_output_dim / (w * cell_w), max_output_dim / (h * cell_h))
            out_w = max(w, int(round(w * cell_w * scale)))
            out_h = max(h, int(round(h * cell_h * scale)))
            img = Image.fromarray(rgb, mode="RGB").resize((out_w, out_h), Image.Resampling.NEAREST)
            arr = np.array(img, dtype=np.float32)
            # Subtle silk thread horizontal/vertical modulation
            yy = np.sin(np.arange(out_h)[:, None] * (np.pi / max(1.5, out_h / h)))
            xx = np.sin(np.arange(out_w)[None, :] * (np.pi / max(1.5, out_w / w)))
            sheen = 1.0 + 0.06 * yy + 0.04 * xx
            arr = np.clip(arr * sheen[:, :, None], 0, 255).astype(np.uint8)
            return Image.fromarray(arr, mode="RGB")

        out_w = w * cell_w
        out_h = h * cell_h
        up = np.repeat(np.repeat(rgb, cell_h, axis=0), cell_w, axis=1).astype(np.float32)

        # Build silk thread shading profile inside each cell (rounded highlight center)
        y_prof = np.sin((np.arange(cell_h) + 0.5) / cell_h * np.pi)
        x_prof = np.sin((np.arange(cell_w) + 0.5) / cell_w * np.pi)
        cell_shade = 0.86 + 0.18 * (y_prof[:, None] * 0.65 + x_prof[None, :] * 0.35)
        tiled_shade = np.tile(cell_shade, (h, w))

        shaded = np.clip(up * tiled_shade[:, :, None], 0, 255).astype(np.uint8)
        return Image.fromarray(shaded, mode="RGB")

    # Crisp flat pixel preview (with True Density scaling if enabled)
    out_w = w
    out_h = max(1, int(round(h * aspect)))
    scale = min(1.0, max_output_dim / max(out_w, out_h))
    if scale < 1.0:
        out_w = max(1, int(round(out_w * scale)))
        out_h = max(1, int(round(out_h * scale)))
    return Image.fromarray(rgb, mode="RGB").resize((out_w, out_h), Image.Resampling.NEAREST)
