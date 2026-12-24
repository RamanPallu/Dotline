"""Convert uploaded saree photos, sketches, or existing BMP/PNG grids into DotlineProject."""

from __future__ import annotations

import base64
import io
from typing import Optional, Tuple, List

import cv2
import numpy as np
from PIL import Image
from sklearn.cluster import MiniBatchKMeans

from dotline.ai import ExtractionConfig, default_registry
from dotline.core.loom import LoomSpec
from dotline.core.presets import DEFAULT_LOOM_PALETTE
from dotline.core.project import DotlineProject
from dotline.engine.resizer import resize_grid


def decode_image_bytes(raw_bytes: bytes) -> Tuple[np.ndarray, Optional[np.ndarray], Optional[List[str]]]:
    """Decode uploaded image bytes into RGB `(H, W, 3)`, plus indexed grid & palette if already indexed."""
    img = Image.open(io.BytesIO(raw_bytes))
    indexed_grid = None
    indexed_palette = None

    if img.mode == "1":
        arr = (np.array(img, dtype=np.uint8) > 0).astype(np.uint8)
        # Convention: 1 (white) -> 0 background, 0 (black/ink) -> 1 motif
        indexed_grid = np.where(arr == 0, np.uint8(1), np.uint8(0))
        indexed_palette = ["#FFFFFF", "#DF2424"] + list(DEFAULT_LOOM_PALETTE[2:])
    elif img.mode == "P":
        raw_idx = np.array(img, dtype=np.uint8)
        pal_raw = img.getpalette() or []
        colors: List[str] = []
        used = np.unique(raw_idx)
        max_i = int(used.max()) if used.size else 1
        for i in range(min(256, max(16, max_i + 1))):
            base = i * 3
            if base + 2 < len(pal_raw):
                r, g, b = pal_raw[base], pal_raw[base + 1], pal_raw[base + 2]
                colors.append(f"#{r:02X}{g:02X}{b:02X}")
            else:
                colors.append(DEFAULT_LOOM_PALETTE[i % len(DEFAULT_LOOM_PALETTE)])
        if len(used) <= 32:
            indexed_grid = raw_idx
            indexed_palette = colors

    rgb = np.array(img.convert("RGB"), dtype=np.uint8)
    return rgb, indexed_grid, indexed_palette


def rgb_to_indexed_quantized(
    rgb: np.ndarray,
    num_colors: int = 2,
    seed: int = 42,
) -> Tuple[np.ndarray, List[str]]:
    """Quantize an RGB image cleanly into `num_colors` crisp weave indices (largest cluster = 0)."""
    k = max(2, min(16, int(num_colors)))
    h, w, _ = rgb.shape
    flat = rgb.reshape(-1, 3)

    # Sample up to 40k pixels for fast clustering
    if len(flat) > 40000:
        rng = np.random.default_rng(seed)
        sample_idx = rng.choice(len(flat), size=40000, replace=False)
        sample = flat[sample_idx]
    else:
        sample = flat

    # Cluster in Lab space for perceptual saree color separation
    sample_lab = cv2.cvtColor(sample.reshape(1, -1, 3), cv2.COLOR_RGB2LAB).reshape(-1, 3).astype(np.float32)
    flat_lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB).reshape(-1, 3).astype(np.float32)

    kmeans = MiniBatchKMeans(n_clusters=k, random_state=seed, n_init=3, batch_size=2048)
    kmeans.fit(sample_lab)
    labels = kmeans.predict(flat_lab)

    # Compute mean RGB of each cluster and sort so dominant background/lightest border = index 0
    counts = np.bincount(labels, minlength=k)
    order = np.argsort(-counts)  # largest cluster first -> index 0 (ground)
    remap = np.zeros(k, dtype=np.uint8)
    palette = list(DEFAULT_LOOM_PALETTE)

    for new_idx, old_idx in enumerate(order):
        remap[old_idx] = new_idx
        mask = labels == old_idx
        if np.any(mask):
            mean_rgb = flat[mask].mean(axis=0).astype(int)
            palette[new_idx] = f"#{mean_rgb[0]:02X}{mean_rgb[1]:02X}{mean_rgb[2]:02X}"

    grid = remap[labels].reshape(h, w)
    return grid, palette


def encode_png_b64(img_arr: np.ndarray) -> str:
    """Encode `(H, W)` grayscale or `(H, W, 3)` RGB array to PNG data URL."""
    img = Image.fromarray(img_arr)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def extract_drawing_preview(
    rgb: np.ndarray,
    source_kind: str = "saree_photo",
    detail: float = 0.55,
    cleanliness: float = 0.55,
    invert: bool = False,
    auto_polish: bool = False,
    extractor_id: str = "classical_silk",
) -> dict:
    """Run Step 2 drawing extraction and return previews without mutating loom grid yet."""
    extractor = default_registry.get(extractor_id)
    cfg = ExtractionConfig(
        source_kind=source_kind,
        detail=detail,
        cleanliness=cleanliness,
        invert=invert,
        auto_polish=auto_polish,
    )
    res = extractor.extract(rgb, cfg)
    return {
        "drawing_b64": encode_png_b64(res.drawing_gray),
        "brocade_b64": encode_png_b64(255 - res.brocade_binary),
        "diagnostics": res.diagnostics,
        "extractor_id": res.extractor_id,
        "_result": res,
    }


def build_loom_project_from_image(
    raw_bytes: bytes,
    name: str,
    loom: LoomSpec,
    source_kind: str = "auto",
    style: str = "brocade_solid",
    num_colors: int = 2,
    detail: float = 0.55,
    cleanliness: float = 0.55,
    invert: bool = False,
    auto_polish: bool = False,
    proportion_mode: str = "weave_as_seen",
    resize_method: str = "weave_ready",
    keep_exact_cad_dims: bool = True,
    extractor_id: str = "classical_silk",
) -> DotlineProject:
    """Full end-to-end pipeline: Uploaded Image -> Drawing/Mask -> Loom Grid Project."""
    rgb, indexed_grid, indexed_palette = decode_image_bytes(raw_bytes)
    h, w = rgb.shape[:2]

    # Auto-detect whether uploaded file is already an indexed CAD grid
    if source_kind == "auto":
        if indexed_grid is not None:
            source_kind = "cad_grid"
        else:
            # Check if image is mostly sharp few unique colors (e.g., 24-bit CAD BMP)
            small = cv2.resize(rgb, (min(w, 256), min(h, 256)), interpolation=cv2.INTER_NEAREST)
            uniq = len(np.unique(small.reshape(-1, 3), axis=0))
            source_kind = "cad_grid" if uniq <= 16 else "saree_photo"

    if source_kind == "cad_grid":
        if indexed_grid is not None and indexed_palette is not None:
            src_grid = indexed_grid
            palette = indexed_palette
        else:
            # Exact or quantized discrete colors from 24-bit BMP/PNG
            src_grid, palette = rgb_to_indexed_quantized(rgb, num_colors=max(2, min(16, num_colors)))

        if keep_exact_cad_dims:
            final_grid = src_grid
            # Update cloth width in loom spec to match exact loaded ends
            loom = LoomSpec(
                epi=loom.epi,
                ppi=loom.ppi,
                cloth_width_in=round(final_grid.shape[1] / loom.epi, 3),
                preset_id=loom.preset_id,
                hooks=loom.hooks,
            )
        else:
            tw, th = loom.target_grid_size(w, h, proportion_mode=proportion_mode)
            final_grid = resize_grid(src_grid, tw, th, method=resize_method)

        return DotlineProject(
            name=name,
            grid=final_grid,
            palette=palette,
            loom=loom,
            source_kind="cad_grid",
            original_image_b64=encode_png_b64(rgb),
        )

    # Saree Photo or Hand Sketch -> Run Extractor
    extractor = default_registry.get(extractor_id)
    cfg = ExtractionConfig(
        source_kind=source_kind,
        detail=detail,
        cleanliness=cleanliness,
        invert=invert,
        auto_polish=auto_polish,
        style=style,
    )
    ext = extractor.extract(rgb, cfg)

    tw, th = loom.target_grid_size(w, h, proportion_mode=proportion_mode)

    if style == "multi_color" and num_colors >= 2:
        # Smooth weave noise before multi-color clustering
        smooth_rgb = cv2.bilateralFilter(rgb, d=7, sigmaColor=36, sigmaSpace=7)
        # Resize first with nearest/area? Resize smooth image cleanly then quantize for crisp cell edges
        resized_rgb = cv2.resize(smooth_rgb, (tw, th), interpolation=cv2.INTER_AREA if tw < w else cv2.INTER_CUBIC)
        final_grid, palette = rgb_to_indexed_quantized(resized_rgb, num_colors=num_colors)
    elif style == "line_sketch":
        # Pure black-line sketch -> 1-px red/white or black/white cells using Miniature mode
        src_bin = (ext.drawing_gray < 128).astype(np.uint8)
        final_grid = resize_grid(src_bin, tw, th, method="miniature", bg_index=0)
        palette = list(DEFAULT_LOOM_PALETTE)
    else:
        # Classic WeaveSetu "brocade_solid": red motif + crisp white internal detail lines
        src_bin = (ext.brocade_binary > 127).astype(np.uint8)
        final_grid = resize_grid(src_bin, tw, th, method=resize_method, bg_index=0)
        palette = list(DEFAULT_LOOM_PALETTE)

    return DotlineProject(
        name=name,
        grid=final_grid,
        palette=palette,
        loom=loom,
        source_kind=source_kind,
        original_image_b64=encode_png_b64(rgb),
        drawing_image_b64=encode_png_b64(ext.drawing_gray),
    )
