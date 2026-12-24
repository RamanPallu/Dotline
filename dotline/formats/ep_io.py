"""Electronic Jacquard Card (.ep) ASCII/Binary matrix exporter and importer."""

from __future__ import annotations

from typing import Tuple

import numpy as np

from dotline.core.loom import LoomSpec
from dotline.core.presets import DEFAULT_LOOM_PALETTE
from dotline.core.project import DotlineProject
from dotline.formats.bmp_io import _safe_stem


def export_ep_card(project: DotlineProject, **_: object) -> Tuple[bytes, str]:
    """Export Electronic Jacquard punch card matrix (.ep) with weave metadata header."""
    cloth = project.loom.calculate_cloth(project.width, project.height)
    lines = [
        "# DOTLINE ELECTRONIC JACQUARD CARD V1",
        f"# NAME: {project.name}",
        f"# ENDS: {project.width}",
        f"# PICKS: {project.height}",
        f"# EPI: {project.loom.epi}",
        f"# PPI: {project.loom.ppi}",
        f"# HOOKS: {cloth.recommended_hooks}",
        f"# PALETTE: {','.join(project.palette[:16])}",
        "# MATRIX_ROWS_HEX (0=GROUND, 1..F=WEFT_SHADE)",
    ]
    # Encode each pick row cleanly as compact hexadecimal nibbles (0..F)
    clipped = np.clip(project.grid, 0, 15)
    hex_chars = np.array(list("0123456789ABCDEF"))
    for y in range(project.height):
        lines.append("".join(hex_chars[clipped[y]]))

    content = ("\n".join(lines) + "\n").encode("utf-8")
    filename = f"{_safe_stem(project.name)}_{project.width}x{project.height}.ep"
    return content, filename


def parse_ep_card(raw_bytes: bytes, name: str = "Imported Card") -> DotlineProject:
    """Parse a Dotline `.ep` Electronic Jacquard Card file back into a DotlineProject."""
    text = raw_bytes.decode("utf-8", errors="replace")
    meta: dict[str, str] = {}
    rows: list[list[int]] = []

    for line in text.splitlines():
        s = line.strip()
        if not s:
            continue
        if s.startswith("#"):
            if ":" in s:
                k, v = s[1:].split(":", 1)
                meta[k.strip().upper()] = v.strip()
            continue
        rows.append([int(ch, 16) if ch in "0123456789ABCDEFabcdef" else 0 for ch in s])

    if not rows:
        raise ValueError("No weave matrix rows found in .ep file.")

    max_w = max(len(r) for r in rows)
    grid = np.zeros((len(rows), max_w), dtype=np.uint8)
    for y, r in enumerate(rows):
        grid[y, : len(r)] = np.array(r, dtype=np.uint8)

    palette = list(DEFAULT_LOOM_PALETTE)
    if "PALETTE" in meta:
        parsed_pal = [c.strip() for c in meta["PALETTE"].split(",") if c.strip().startswith("#")]
        for i, c in enumerate(parsed_pal[:16]):
            palette[i] = c

    epi = float(meta.get("EPI", 192.0))
    ppi = float(meta.get("PPI", 60.0))
    hooks = int(meta.get("HOOKS", max(400, max_w)))
    loom = LoomSpec(
        epi=epi,
        ppi=ppi,
        cloth_width_in=round(max_w / epi, 3),
        preset_id="custom",
        hooks=hooks,
    )
    return DotlineProject(
        name=meta.get("NAME", name),
        grid=grid,
        palette=palette,
        loom=loom,
        source_kind="cad_grid",
    )
