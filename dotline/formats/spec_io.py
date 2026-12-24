"""Production Loom Spec Sheet (.csv) exporter."""

from __future__ import annotations

import csv
import io
from typing import Tuple

from dotline.core.project import DotlineProject
from dotline.formats.bmp_io import _safe_stem


def export_spec_csv(project: DotlineProject, **_: object) -> Tuple[bytes, str]:
    """Export production loom specification & color thread breakdown CSV."""
    cloth = project.loom.calculate_cloth(project.width, project.height)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["Dotline Loom Production Sheet"])
    writer.writerow(["Design Name", project.name])
    writer.writerow(["Warp Ends (Width px)", cloth.ends])
    writer.writerow(["Weft Picks (Height px)", cloth.picks])
    writer.writerow(["EPI (Ends/inch)", cloth.epi])
    writer.writerow(["PPI (Picks/inch)", cloth.ppi])
    writer.writerow(["Recommended Jacquard Hooks", cloth.recommended_hooks])
    writer.writerow(["Cloth Width (in)", cloth.cloth_width_in])
    writer.writerow(["Cloth Height (in)", cloth.cloth_height_in])
    writer.writerow(["Cloth Width (cm)", cloth.cloth_width_cm])
    writer.writerow(["Cloth Height (cm)", cloth.cloth_height_cm])
    writer.writerow([])
    writer.writerow(["Color Index", "Hex Color", "Cell Count", "Coverage %", "Role"])
    for st in project.color_stats():
        role = "Ground / Warp Base" if st["index"] == 0 else ("Primary Motif" if st["index"] == 1 else f"Weft Shuttle {st['index']}")
        writer.writerow([st["index"], st["color"], st["pixels"], st["percent"], role])

    filename = f"{_safe_stem(project.name)}_loom_spec.csv"
    return buf.getvalue().encode("utf-8"), filename
