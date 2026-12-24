"""Weaving Information File (.wif) 1.1 open-standard exporter and importer."""

from __future__ import annotations

from typing import Tuple, List

import numpy as np

from dotline.core.loom import LoomSpec
from dotline.core.presets import DEFAULT_LOOM_PALETTE
from dotline.core.project import DotlineProject, hex_to_rgb
from dotline.formats.bmp_io import _safe_stem


def export_wif(project: DotlineProject, **_: object) -> Tuple[bytes, str]:
    """Export open-standard WIF 1.1 file with Color Palette, Threading, and Liftplan."""
    h, w = project.height, project.width
    used_indices = sorted(set(int(x) for x in np.unique(project.grid)) | {0, 1})
    max_color_idx = max(used_indices)

    lines: List[str] = [
        "[WIF]",
        "Version=1.1",
        "Date=2026-12-25",
        "Developers=Dotline Jacquard Saree CAD",
        "Source Program=Dotline",
        "Source Version=0.1.0",
        "",
        "[CONTENTS]",
        "COLOR PALETTE=yes",
        "TEXT=yes",
        "WEAVING=yes",
        "WARP=yes",
        "WEFT=yes",
        "COLOR TABLE=yes",
        "THREADING=yes",
        "LIFTPLAN=yes",
        "WEFT COLORS=yes",
        "",
        "[TEXT]",
        f"Title={project.name}",
        "",
        "[WEAVING]",
        f"Shafts={w}",
        f"Treadles={w}",
        "Rising Shed=yes",
        "",
        "[COLOR PALETTE]",
        f"Entries={max_color_idx + 1}",
        "Form=RGB",
        "Range=0,255",
        "",
        "[COLOR TABLE]",
    ]

    for i in range(max_color_idx + 1):
        hex_c = project.palette[i] if i < len(project.palette) else "#000000"
        r, g, b = hex_to_rgb(hex_c)
        lines.append(f"{i + 1}={r},{g},{b}")

    lines.extend(
        [
            "",
            "[WARP]",
            f"Threads={w}",
            "Units=Inches",
            f"Spacing={round(1.0 / project.loom.epi, 6)}",
            "Color=1",
            "",
            "[WEFT]",
            f"Threads={h}",
            "Units=Inches",
            f"Spacing={round(1.0 / project.loom.ppi, 6)}",
            "Color=2",
            "",
            "[THREADING]",
        ]
    )
    # Straight Jacquard threading: end i connects to hook/shaft i
    for x in range(1, w + 1):
        lines.append(f"{x}={x}")

    lines.extend(["", "[WEFT COLORS]"])
    for y in range(h):
        # Dominant non-zero weft color on pick y (fallback to 1)
        row = project.grid[y]
        nz = row[row > 0]
        if nz.size:
            vals, cnts = np.unique(nz, return_counts=True)
            dom = int(vals[int(np.argmax(cnts))])
        else:
            dom = 1
        lines.append(f"{y + 1}={dom + 1}")

    lines.extend(["", "[LIFTPLAN]"])
    for y in range(h):
        lifted = np.nonzero(project.grid[y] > 0)[0] + 1
        if lifted.size:
            lines.append(f"{y + 1}=" + ",".join(map(str, lifted.tolist())))
        else:
            lines.append(f"{y + 1}=")

    content = ("\n".join(lines) + "\n").encode("utf-8")
    filename = f"{_safe_stem(project.name)}_{w}x{h}.wif"
    return content, filename


def parse_wif(raw_bytes: bytes, name: str = "Imported WIF") -> DotlineProject:
    """Import a standard `.wif` file into a DotlineProject."""
    text = raw_bytes.decode("utf-8", errors="replace")
    sections: dict[str, dict[str, str]] = {}
    current = ""
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith(";"):
            continue
        if line.startswith("[") and line.endswith("]"):
            current = line[1:-1].strip().upper()
            sections.setdefault(current, {})
            continue
        if "=" in line and current:
            k, v = line.split("=", 1)
            sections[current][k.strip()] = v.strip()

    warp_sec = sections.get("WARP", {})
    weft_sec = sections.get("WEFT", {})
    w = int(warp_sec.get("Threads", 0))
    h = int(weft_sec.get("Threads", 0))
    lift_sec = sections.get("LIFTPLAN", {})
    if h == 0 and lift_sec:
        h = max(int(k) for k in lift_sec if k.isdigit())
    if w == 0 and sections.get("THREADING"):
        w = max(int(k) for k in sections["THREADING"] if k.isdigit())
    if w <= 0 or h <= 0:
        raise ValueError("Invalid WIF file: missing WARP/WEFT thread dimensions.")

    palette = list(DEFAULT_LOOM_PALETTE)
    for k, v in sections.get("COLOR TABLE", {}).items():
        if k.isdigit():
            idx = int(k) - 1
            parts = [int(p.strip()) for p in v.split(",")]
            if 0 <= idx < len(palette) and len(parts) >= 3:
                palette[idx] = f"#{parts[0]:02X}{parts[1]:02X}{parts[2]:02X}"

    weft_colors = sections.get("WEFT COLORS", {})
    grid = np.zeros((h, w), dtype=np.uint8)
    for k, v in lift_sec.items():
        if not k.isdigit():
            continue
        y = int(k) - 1
        if not (0 <= y < h) or not v:
            continue
        c_idx = 1
        if k in weft_colors and weft_colors[k].isdigit():
            c_idx = max(1, min(15, int(weft_colors[k]) - 1))
        for tok in v.split(","):
            tok = tok.strip()
            if tok.isdigit():
                x = int(tok) - 1
                if 0 <= x < w:
                    grid[y, x] = np.uint8(c_idx)

    title = sections.get("TEXT", {}).get("Title", name)
    spacing_w = float(warp_sec.get("Spacing", 1.0 / 192.0)) or (1.0 / 192.0)
    spacing_h = float(weft_sec.get("Spacing", 1.0 / 60.0)) or (1.0 / 60.0)
    epi = round(1.0 / spacing_w, 1)
    ppi = round(1.0 / spacing_h, 1)

    loom = LoomSpec(epi=epi, ppi=ppi, cloth_width_in=round(w / epi, 3), preset_id="custom")
    return DotlineProject(name=title, grid=grid, palette=palette, loom=loom, source_kind="cad_grid")
