"""Curated saree weaving presets and indexed loom palettes."""

from __future__ import annotations

from typing import Dict, List, Any

LOOM_PRESETS: List[Dict[str, Any]] = [
    {
        "id": "kanjivaram_body",
        "name": "Kanjivaram Silk (192 EPI × 60 PPI)",
        "epi": 192.0,
        "ppi": 60.0,
        "cloth_width_in": 7.0,
        "hooks": 1344,
        "description": "Classic South Indian silk brocade & korvai border density",
    },
    {
        "id": "kanjivaram_pallu",
        "name": "Kanjivaram Pallu (192 EPI × 72 PPI)",
        "epi": 192.0,
        "ppi": 72.0,
        "cloth_width_in": 12.5,
        "hooks": 2400,
        "description": "Rich pallu repeat for 2400-hook electronic Jacquard",
    },
    {
        "id": "banarasi_brocade",
        "name": "Banarasi Brocade (160 EPI × 80 PPI)",
        "epi": 160.0,
        "ppi": 80.0,
        "cloth_width_in": 7.5,
        "hooks": 1200,
        "description": "Kadwa / Fekwa Banarasi silk & zari weave density",
    },
    {
        "id": "fine_silk_100",
        "name": "Fine Silk / Cotton (100 EPI × 75 PPI)",
        "epi": 100.0,
        "ppi": 75.0,
        "cloth_width_in": 6.0,
        "hooks": 600,
        "description": "Balanced medium-hook Jacquard motif & butta setup",
    },
    {
        "id": "paithani_border",
        "name": "Paithani / Gadwal Border (120 EPI × 84 PPI)",
        "epi": 120.0,
        "ppi": 84.0,
        "cloth_width_in": 5.0,
        "hooks": 600,
        "description": "Crisp border & peacock/lotus motif density",
    },
    {
        "id": "square_graph",
        "name": "Square Graph 1:1 (100 EPI × 100 PPI)",
        "epi": 100.0,
        "ppi": 100.0,
        "cloth_width_in": 4.0,
        "hooks": 400,
        "description": "1:1 square pixel graph for handloom punch cards & sketching",
    },
]

# Standard 16-entry indexed loom palette (index 0 = Ground/Paper White, index 1 = Classic Card Red)
DEFAULT_LOOM_PALETTE: List[str] = [
    "#FAF9F5",  # 0: Ground / Warp Base
    "#DF2424",  # 1: Primary Punch / Motif Red
    "#1C1E21",  # 2: Outline Black / Carbon
    "#D4A017",  # 3: Zari Gold
    "#15654B",  # 4: Emerald Meena
    "#1D4ED8",  # 5: Peacock Blue
    "#C026D3",  # 6: Rani Magenta
    "#EA580C",  # 7: Marigold Orange
    "#7C2D12",  # 8: Maroon Silk
    "#0D9488",  # 9: Teal Weft
    "#65A30D",  # 10: Parrot Green
    "#6D28D9",  # 11: Royal Purple
    "#E11D48",  # 12: Crimson Rose
    "#94A3B8",  # 13: Silver Zari
    "#78716C",  # 14: Stone Grey
    "#FEF08A",  # 15: Light Cream Gold
]

PALETTE_PRESETS: List[Dict[str, Any]] = [
    {
        "id": "loom_red_white",
        "name": "Classic Loom Card (Red & White)",
        "colors": ["#FAF9F5", "#DF2424"],
    },
    {
        "id": "kanjivaram_zari",
        "name": "Kanjivaram Zari (Cream, Maroon, Gold)",
        "colors": ["#FAF6EB", "#7A1624", "#D4A017", "#15654B"],
    },
    {
        "id": "meenakari_4",
        "name": "Meenakari 4-Shuttle (Ivory, Red, Gold, Emerald)",
        "colors": ["#FAF9F5", "#DF2424", "#D4A017", "#15654B", "#1D4ED8"],
    },
    {
        "id": "carbon_sketch",
        "name": "Graph Outline (White & Black)",
        "colors": ["#FFFFFF", "#18181B"],
    },
]
