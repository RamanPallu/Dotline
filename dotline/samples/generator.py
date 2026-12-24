"""Procedural built-in saree motif generators for instant offline testing."""

from __future__ import annotations

import io
import math
from typing import List, Dict, Any

import numpy as np
from PIL import Image, ImageDraw


def _sample_silk_elephant_photo() -> bytes:
    """Create a realistic woven silk elephant & floral saree photo sample (PNG bytes)."""
    w, h = 440, 420
    # Warm cream/gold silk ground with subtle horizontal weave slubs
    rng = np.random.default_rng(7)
    base = np.full((h, w, 3), (226, 212, 178), dtype=np.float32)
    slubs = rng.normal(0, 5.5, size=(h, 1, 3)) + rng.normal(0, 2.5, size=(h, w, 1))
    arr = np.clip(base + slubs, 0, 255).astype(np.uint8)
    img = Image.fromarray(arr, mode="RGB")
    draw = ImageDraw.Draw(img)

    # Maroon woven ground hill at bottom
    draw.pieslice([-60, 240, 300, 520], 180, 360, fill=(138, 22, 34))
    draw.pieslice([180, 255, 500, 530], 180, 360, fill=(138, 22, 34))
    draw.rectangle([0, 340, w, h], fill=(138, 22, 34))

    # Stylised Kanjivaram elephant silhouette (pinkish-crimson silk brocade)
    crimson = (182, 38, 56)
    ivory = (242, 232, 206)
    emerald = (34, 108, 68)

    # Body & legs
    draw.rounded_rectangle([95, 195, 255, 310], radius=45, fill=crimson)
    draw.rounded_rectangle([108, 275, 142, 368], radius=12, fill=crimson)
    draw.rounded_rectangle([152, 275, 184, 368], radius=12, fill=crimson)
    draw.rounded_rectangle([208, 275, 242, 368], radius=12, fill=crimson)
    # Head & curled trunk
    draw.ellipse([75, 178, 155, 260], fill=crimson)
    draw.arc([38, 170, 118, 278], 80, 290, fill=crimson, width=18)
    draw.ellipse([48, 172, 76, 200], fill=crimson)
    # Tusk & Eye
    draw.arc([64, 218, 108, 254], 340, 120, fill=ivory, width=6)
    draw.ellipse([96, 204, 110, 218], fill=ivory)
    draw.ellipse([100, 208, 106, 214], fill=(40, 20, 20))
    # Caparison (elephant blanket) with emerald border & lotus badge
    draw.polygon([(145, 200), (242, 202), (248, 286), (152, 286)], fill=emerald, outline=ivory, width=3)
    draw.polygon([(185, 226), (205, 244), (185, 262), (165, 244)], fill=ivory)

    # Flowering tree above elephant
    draw.line([(320, 345), (320, 140)], fill=crimson, width=10)
    branches = [(320, 210, 255, 145), (320, 195, 385, 130), (320, 155, 295, 85), (320, 150, 355, 85)]
    for x1, y1, x2, y2 in branches:
        draw.line([(x1, y1), (x2, y2)], fill=crimson, width=6)
        # Flower starburst
        for k in range(10):
            ang = k * (math.pi * 2 / 10)
            px = x2 + math.cos(ang) * 26
            py = y2 + math.sin(ang) * 26
            draw.line([(x2, y2), (px, py)], fill=(198, 56, 78), width=5)
        draw.ellipse([x2 - 9, y2 - 9, x2 + 9, y2 + 9], fill=ivory)

    # Subtle woven thread overlay across whole photo
    arr2 = np.array(img, dtype=np.float32)
    weave_y = np.sin(np.arange(h)[:, None] * 1.8) * 6.0
    weave_x = np.cos(np.arange(w)[None, :] * 1.8) * 4.0
    arr2 = np.clip(arr2 + weave_y[:, :, None] + weave_x[:, :, None], 0, 255).astype(np.uint8)
    final = Image.fromarray(arr2, mode="RGB")
    buf = io.BytesIO()
    final.save(buf, format="PNG")
    return buf.getvalue()


def _sample_paisley_butta() -> bytes:
    """Create a crisp Banarasi/Kanjivaram Paisley Butta artwork (PNG bytes)."""
    w, h = 280, 320
    img = Image.new("RGB", (w, h), (250, 249, 245))
    draw = ImageDraw.Draw(img)
    red = (223, 36, 36)
    white = (250, 249, 245)

    # Paisley teardrop curve
    pts = []
    for i in range(120):
        t = (i / 120.0) * 2 * math.pi
        x = 140 + 78 * math.sin(t) * (1 - 0.35 * math.cos(t)) - 22 * math.sin(2 * t)
        y = 175 - 108 * math.cos(t) + 18 * math.sin(t)
        pts.append((x, y))
    draw.polygon(pts, fill=red)
    # Hooked paisley tip
    draw.arc([88, 35, 165, 115], 120, 350, fill=red, width=22)
    draw.ellipse([78, 72, 108, 102], fill=red)

    # Carved white inner petals & swirls (brocade style)
    draw.ellipse([112, 145, 178, 225], outline=white, width=5)
    for k in range(7):
        ang = -math.pi * 0.8 + k * 0.44
        cx = 145 + math.cos(ang) * 44
        cy = 185 + math.sin(ang) * 52
        draw.ellipse([cx - 11, cy - 16, cx + 11, cy + 16], fill=white)
        draw.ellipse([cx - 6, cy - 10, cx + 6, cy + 10], fill=red)
    draw.ellipse([130, 170, 160, 200], fill=white)
    draw.ellipse([137, 177, 153, 193], fill=red)

    # Small side buds & leaves (great for Jaal Maker extraction!)
    for bx, by, r in [(48, 85, 14), (224, 96, 15), (46, 238, 16), (228, 245, 14)]:
        draw.polygon([(bx, by - r), (bx + r, by + 4), (bx, by + r), (bx - r // 2, by)], fill=red)

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _sample_peacock_sketch() -> bytes:
    """Create a hand-sketch style Temple Peacock & Lotus outline (PNG bytes)."""
    w, h = 320, 320
    # Slight warm paper shading so Step 2 sketch cleaner shines!
    yy, xx = np.mgrid[0:h, 0:w]
    paper = 244 - ((xx - w * 0.3) ** 2 + (yy - h * 0.3) ** 2) / 3800.0
    paper = np.clip(paper, 212, 252).astype(np.uint8)
    img = Image.fromarray(np.stack([paper, paper - 2, paper - 6], axis=-1), mode="RGB")
    draw = ImageDraw.Draw(img)
    ink = (28, 28, 32)

    # Peacock head, neck, beak, crest
    draw.ellipse([70, 58, 118, 102], outline=ink, width=4)
    draw.polygon([(74, 76), (42, 86), (74, 92)], outline=ink, width=4)
    draw.ellipse([86, 72, 98, 84], outline=ink, width=3)
    draw.ellipse([90, 76, 94, 80], fill=ink)
    # Crest feathers
    for cx, cy in [(94, 34), (108, 32), (120, 38)]:
        draw.line([(98, 58), (cx, cy)], fill=ink, width=3)
        draw.ellipse([cx - 5, cy - 5, cx + 5, cy + 5], outline=ink, width=3)

    # S-curved neck & body
    draw.arc([88, 88, 168, 200], 270, 95, fill=ink, width=4)
    draw.arc([68, 92, 138, 206], 300, 120, fill=ink, width=4)
    draw.ellipse([105, 155, 258, 255], outline=ink, width=4)
    # Wing & ornamental pearls
    draw.arc([120, 168, 245, 242], 15, 215, fill=ink, width=3)
    for k in range(7):
        px = 132 + k * 17
        py = 195 + int(12 * math.sin(k * 0.6))
        draw.ellipse([px - 6, py - 6, px + 6, py + 6], outline=ink, width=3)

    # Lotus petals at base
    for lx in [95, 140, 185, 230]:
        draw.polygon([(lx, 248), (lx - 22, 292), (lx + 22, 292)], outline=ink, width=3)
        draw.arc([lx - 14, 260, lx + 14, 292], 180, 360, fill=ink, width=2)

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


SAMPLES_CATALOG: List[Dict[str, Any]] = [
    {
        "id": "kanjivaram_elephant_photo",
        "name": "Kanjivaram Elephant Saree Photo",
        "subtitle": "Woven silk photo → auto drawing → loom cells",
        "source_kind": "saree_photo",
        "style": "brocade_solid",
        "preset_id": "kanjivaram_body",
        "generator": _sample_silk_elephant_photo,
    },
    {
        "id": "banarasi_paisley_butta",
        "name": "Banarasi Paisley Butta",
        "subtitle": "Ready to test Jaal Maker & Repeat Tile",
        "source_kind": "cad_grid",
        "style": "brocade_solid",
        "preset_id": "banarasi_brocade",
        "generator": _sample_paisley_butta,
    },
    {
        "id": "temple_peacock_sketch",
        "name": "Temple Peacock Sketch",
        "subtitle": "Paper sketch → 1-px crisp outline polish",
        "source_kind": "sketch",
        "style": "line_sketch",
        "preset_id": "paithani_border",
        "generator": _sample_peacock_sketch,
    },
]


def get_sample_bytes(sample_id: str) -> tuple[Dict[str, Any], bytes]:
    for item in SAMPLES_CATALOG:
        if item["id"] == sample_id:
            return item, item["generator"]()
    raise KeyError(f"Unknown sample '{sample_id}'")
