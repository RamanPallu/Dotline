"""Offline Computer-Vision extractor tuned for silk saree photos and hand sketches."""

from __future__ import annotations

from typing import Optional

import cv2
import numpy as np

from dotline.ai.base import BaseSketchExtractor, ExtractionConfig, ExtractionResult


def _remove_small_components(binary_mask: np.ndarray, min_area: int) -> np.ndarray:
    """Drop connected components smaller than `min_area` pixels."""
    if min_area <= 1:
        return binary_mask
    num_labels, labels, stats, _ = cv2.connectedComponentsWithStats((binary_mask > 0).astype(np.uint8), connectivity=8)
    if num_labels <= 1:
        return binary_mask
    areas = stats[:, cv2.CC_STAT_AREA]
    keep = areas >= min_area
    keep[0] = False
    cleaned = np.where(keep[labels], np.uint8(255), np.uint8(0))
    return cleaned


def _estimate_border_lab(lab: np.ndarray) -> np.ndarray:
    """Estimate dominant background Lab color from image borders and low-gradient regions."""
    h, w = lab.shape[:2]
    margin_y = max(2, h // 20)
    margin_x = max(2, w // 20)
    border_pixels = np.concatenate(
        [
            lab[:margin_y, :, :].reshape(-1, 3),
            lab[-margin_y:, :, :].reshape(-1, 3),
            lab[:, :margin_x, :].reshape(-1, 3),
            lab[:, -margin_x:, :].reshape(-1, 3),
        ],
        axis=0,
    )
    return np.median(border_pixels, axis=0).astype(np.float32)


class ClassicalSilkExtractor(BaseSketchExtractor):
    """Texture-aware Lab + Bilateral + Multi-Scale Line & Brocade Extractor.

    Designed specifically for woven silk/cotton saree photos (suppressing slub
    weave texture while preserving zari/thread motif boundaries) and paper sketches.
    Runs 100% offline with zero external model downloads.
    """

    extractor_id = "classical_silk"
    display_name = "Smart Silk & Sketch Extractor (Offline CV)"
    description = (
        "Separates woven saree motifs from silk texture and paper shading using "
        "Lab color gradients, bilateral smoothing, and adaptive line extraction."
    )
    is_ai_model = False
    requires_network = False

    def extract(self, image_rgb: np.ndarray, config: Optional[ExtractionConfig] = None) -> ExtractionResult:
        cfg = config or ExtractionConfig()
        rgb = np.asarray(image_rgb, dtype=np.uint8)
        if rgb.ndim == 2:
            rgb = np.stack([rgb, rgb, rgb], axis=-1)
        elif rgb.shape[2] == 4:
            rgb = rgb[:, :, :3]

        h, w = rgb.shape[:2]
        detail = float(np.clip(cfg.detail, 0.0, 1.0))
        clean = float(np.clip(cfg.cleanliness, 0.0, 1.0))

        # 1. Smooth silk weave slubs while keeping motif edges razor sharp
        if cfg.source_kind == "sketch":
            smooth = cv2.bilateralFilter(rgb, d=5, sigmaColor=24, sigmaSpace=5)
        else:
            # Two-pass bilateral smoothing calms woven warp/weft grain cleanly
            pass1 = cv2.bilateralFilter(rgb, d=7, sigmaColor=38, sigmaSpace=7)
            smooth = cv2.bilateralFilter(pass1, d=5, sigmaColor=28, sigmaSpace=5)

        lab = cv2.cvtColor(smooth, cv2.COLOR_RGB2LAB).astype(np.float32)
        gray = cv2.cvtColor(smooth, cv2.COLOR_RGB2GRAY)

        # 2. Illumination-normalized grayscale for clean sketch lines
        blur_sigma = max(11.0, min(h, w) * 0.045)
        ksize = int(blur_sigma * 2) | 1
        bg_l = cv2.GaussianBlur(gray.astype(np.float32), (ksize, ksize), blur_sigma)
        norm_gray = np.clip((gray.astype(np.float32) / np.maximum(bg_l, 12.0)) * 235.0, 0, 255).astype(np.uint8)

        # 3. Extract line art depending on source_kind
        if cfg.source_kind == "sketch":
            # Adaptive dark-ink extraction + crisp XDoG detail
            block = max(11, (min(h, w) // 28) | 1)
            c_val = int(4 + (1.0 - detail) * 14)
            ink = cv2.adaptiveThreshold(
                norm_gray,
                255,
                cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                cv2.THRESH_BINARY_INV,
                blockSize=block,
                C=c_val,
            )
            # Also capture dark solid strokes directly
            dark_cutoff = int(115 + detail * 65)
            dark_strokes = (gray < dark_cutoff).astype(np.uint8) * 255
            line_mask = cv2.bitwise_or(ink, dark_strokes)
        else:
            # Saree fabric photo: combine Lab multi-channel edge gradient + local contrast
            gx_l = cv2.Scharr(lab[:, :, 0], cv2.CV_32F, 1, 0)
            gy_l = cv2.Scharr(lab[:, :, 0], cv2.CV_32F, 0, 1)
            gx_a = cv2.Scharr(lab[:, :, 1], cv2.CV_32F, 1, 0)
            gy_a = cv2.Scharr(lab[:, :, 1], cv2.CV_32F, 0, 1)
            gx_b = cv2.Scharr(lab[:, :, 2], cv2.CV_32F, 1, 0)
            gy_b = cv2.Scharr(lab[:, :, 2], cv2.CV_32F, 0, 1)

            grad_mag = np.sqrt(
                (gx_l ** 2 + gy_l ** 2)
                + 1.35 * (gx_a ** 2 + gy_a ** 2)
                + 1.35 * (gx_b ** 2 + gy_b ** 2)
            )
            grad_norm = cv2.normalize(grad_mag, None, 0, 255, cv2.NORM_MINMAX).astype(np.uint8)

            # High-sensitivity edge threshold mapped from `detail`
            edge_thresh = int(85 - detail * 55)
            edges = (grad_norm >= edge_thresh).astype(np.uint8) * 255

            # Local dark detail (e.g., eyes, embroidery lines, feathers)
            block = max(13, (min(h, w) // 24) | 1)
            local_lines = cv2.adaptiveThreshold(
                norm_gray,
                255,
                cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                cv2.THRESH_BINARY_INV,
                blockSize=block,
                C=int(6 + (1.0 - detail) * 12),
            )
            line_mask = cv2.bitwise_or(edges, local_lines)

        # 4. Suppress small weave specks based on `cleanliness`
        min_speck = int(2 + clean * (max(h, w) * 0.025))
        line_mask = _remove_small_components(line_mask, min_area=min_speck)

        if clean > 0.35:
            kernel = np.ones((2, 2), np.uint8)
            line_mask = cv2.morphologyEx(line_mask, cv2.MORPH_CLOSE, kernel)

        # 5. Foreground Motif Silhouette (for Brocade Solid + White Detail Lines)
        bg_lab = _estimate_border_lab(lab)
        # Delta-E distance from ground silk color
        dl = (lab[:, :, 0] - bg_lab[0]) * 0.85
        da = (lab[:, :, 1] - bg_lab[1]) * 1.25
        db = (lab[:, :, 2] - bg_lab[2]) * 1.25
        dist = np.sqrt(dl ** 2 + da ** 2 + db ** 2)
        dist_u8 = np.clip(dist * 2.2, 0, 255).astype(np.uint8)

        otsu_thresh, _ = cv2.threshold(dist_u8, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        # Adjust sensitivity slightly by `detail`
        adj_thresh = max(14, int(otsu_thresh * (1.15 - 0.35 * detail)))
        fg_mask = (dist_u8 >= adj_thresh).astype(np.uint8) * 255

        if cfg.source_kind == "sketch":
            # For sketches, foreground IS the dark ink strokes unless filled
            fg_mask = line_mask.copy()
        else:
            fg_mask = _remove_small_components(fg_mask, min_area=max(8, min_speck * 2))
            fg_mask = cv2.morphologyEx(fg_mask, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))

        if cfg.invert:
            fg_mask = 255 - fg_mask

        # Combine solid foreground with white-carved interior detail lines (Video 2 look)
        # Only carve internal dark/edge lines inside solid regions
        interior_lines = cv2.bitwise_and(line_mask, fg_mask)
        # Keep lines thin so shapes stay legible
        interior_thin = cv2.erode(interior_lines, np.ones((2, 2), np.uint8), iterations=1)
        if np.count_nonzero(interior_thin) < np.count_nonzero(interior_lines) * 0.15:
            interior_thin = interior_lines
        brocade_binary = cv2.bitwise_and(fg_mask, cv2.bitwise_not(interior_thin))

        if cfg.auto_polish:
            from dotline.engine.line_cleaner import thin_binary_mask
            thinned = thin_binary_mask(line_mask > 0, prune_spurs=2, min_component_size=max(3, min_speck))
            line_mask = (thinned.astype(np.uint8)) * 255

        # drawing_gray: 0 = black lines, 255 = white paper
        drawing_gray = np.where(line_mask > 0, np.uint8(0), np.uint8(255))

        return ExtractionResult(
            drawing_gray=drawing_gray,
            foreground_mask=fg_mask,
            brocade_binary=brocade_binary,
            extractor_id=self.extractor_id,
            confidence=0.92,
            diagnostics={
                "source_kind": cfg.source_kind,
                "bg_lab": [round(float(x), 1) for x in bg_lab],
                "line_density_pct": round(float(np.mean(line_mask > 0) * 100.0), 2),
                "motif_coverage_pct": round(float(np.mean(fg_mask > 0) * 100.0), 2),
            },
        )
