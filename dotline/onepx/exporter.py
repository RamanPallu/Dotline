"""Complete CAD Download / Extract Suite (D1-D8) and `.dotline1px` Project Persistence (E5)."""

from __future__ import annotations

import base64
import csv
import io
import json
import math
import re
import zipfile
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw

from dotline.core.loom import LoomSpec
from dotline.core.presets import DEFAULT_LOOM_PALETTE
from dotline.core.project import DotlineProject
from dotline.formats.ep_io import export_ep_card
from dotline.formats.project_io import _rle_decode, _rle_encode
from dotline.formats.wif_io import export_wif
from dotline.onepx.calibration import build_repeat_tile_block
from dotline.onepx.hooks import build_harness_tie_csv
from dotline.onepx.models import (
    GuideSpec,
    OnePxCalibration,
    OnePxProject,
    PipelineConfig,
)
from dotline.onepx.punch_prep import (
    export_piano_punch_script_csv,
    export_weaver_rle_txt,
    render_four_panel_cad_sheet,
    render_interweaving_simulation,
    render_punched_card_plates,
    render_weaver_punch_graph_sheet,
)
from dotline.onepx.svg_io import export_vector_svg
from dotline.onepx.tile_store import load_dlraw_uncompressed, serialize_dlraw_uncompressed
from dotline.onepx.validator import validate_onepx_grid
from dotline.onepx.vectorize import trace_binary_paths


def _safe_slug(name: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9_-]+", "_", (name or "").strip()).strip("_")
    return slug or "dotline_1px"


def build_export_filename(
    project: OnePxProject,
    ext: str,
    ends: int,
    picks: int,
    naming_style: str = "legacy",
    section_label: Optional[str] = None,
    end_range: Optional[Tuple[int, int]] = None,
    pick_range: Optional[Tuple[int, int]] = None,
) -> str:
    """Build deterministic CAD export filename.

    - `naming_style == "cad"` (D7): `<name>_<W>e x <H>p_<EPI>x<PPI>_<1px|2px>.<ext>` (safe slug `ex`/`p` form `<W>ex<H>p`)
    - Section crops (D3): embeds real section name + End/Pick range.
    """
    stem = _safe_slug(project.name)
    epi = int(round(project.calibration.epi))
    ppi = int(round(project.calibration.ppi))
    ext_clean = ext.lstrip(".")
    lw_tag = f"{int(getattr(project.pipeline, 'line_width', 1))}px"

    sec_part = ""
    if section_label:
        sec_part += f"_{_safe_slug(section_label)}"
    if end_range is not None and pick_range is not None:
        sec_part += f"_Ends_{end_range[0]}-{end_range[1]}_Picks_{pick_range[0]}-{pick_range[1]}"

    if naming_style == "cad" or sec_part:
        return f"{stem}{sec_part}_{ends}ex{picks}p_{epi}x{ppi}_{lw_tag}.{ext_clean}"
    mode = project.pipeline.line_mode
    return f"{stem}_{ends}x{picks}_{epi}x{ppi}_{mode}.{ext_clean}"


def verify_exported_binary_image(
    raw_bytes: bytes,
    expected_w: int,
    expected_h: int,
    max_colors: int = 2,
) -> Dict[str, Any]:
    """Re-open saved BMP/PNG/TIFF in memory and verify exact W×H and pure binary palette (D8)."""
    try:
        im = Image.open(io.BytesIO(raw_bytes))
        im.load()
        actual_w, actual_h = im.size
        arr = np.array(im)
        color_count = int(len(np.unique(arr)))
        dims_match = (actual_w == int(expected_w)) and (actual_h == int(expected_h))
        colors_ok = color_count <= int(max_colors)
        ok = bool(dims_match and colors_ok)
        err = None
        if not dims_match:
            err = f"Dimension mismatch after save: got {actual_w}×{actual_h}, expected {expected_w}×{expected_h}."
        elif not colors_ok:
            err = f"Color count mismatch after save: got {color_count} colors, expected <= {max_colors}."
        return {
            "verified": ok,
            "width": int(actual_w),
            "height": int(actual_h),
            "expected_width": int(expected_w),
            "expected_height": int(expected_h),
            "color_count": color_count,
            "error": err,
        }
    except Exception as exc:
        return {
            "verified": False,
            "width": 0,
            "height": 0,
            "expected_width": int(expected_w),
            "expected_height": int(expected_h),
            "color_count": 0,
            "error": f"Failed to verify saved file: {exc}",
        }


def _prepare_export_grid(
    project: OnePxProject,
    tile_cols: int = 1,
    tile_rows: int = 1,
    include_guides: bool = False,
) -> np.ndarray:
    """Prepare strictly binary (0/1) export array, optionally tiled and guide-marked (X3, X4)."""
    grid = np.where(project.grid > 0, np.uint8(1), np.uint8(0))
    if getattr(project.calibration, "flip_for_loom", False):
        grid = np.flipud(grid).copy()

    if tile_cols > 1 or tile_rows > 1:
        grid = build_repeat_tile_block(
            grid,
            repeat_type=project.calibration.repeat_type,
            cols=max(1, int(tile_cols)),
            rows=max(1, int(tile_rows)),
        )

    if include_guides:
        grid = grid.copy()
        h, w = grid.shape
        g = project.guides
        for gx in [g.selvedge_ends, g.border_ends, g.kinar_ends, g.body_start_end] + list(g.custom_ends):
            if 0 < gx < w:
                grid[0 : min(4, h), gx] = 1
                grid[max(0, h - 4) : h, gx] = 1
        for gy in g.custom_picks:
            if 0 < gy < h:
                grid[gy, 0 : min(4, w)] = 1
                grid[gy, max(0, w - 4) : w] = 1

    return grid


def _encode_grid_raster(
    grid: np.ndarray,
    format_id: str,
    dpi_val: float,
    tiff_compression: str = "raw",
) -> Tuple[bytes, str, str]:
    """Encode a pure 0/1 numpy grid into strict 1-bit/8-bit BMP, 1-bit PNG, or uncompressed TIFF (D1)."""
    dpi_tuple = (float(dpi_val), float(dpi_val))
    bin_grid = np.where(grid > 0, np.uint8(1), np.uint8(0))

    if format_id == "bmp_1bit":
        mono = np.where(bin_grid == 0, np.uint8(255), np.uint8(0))
        img = Image.fromarray(mono, mode="L").convert("1", dither=Image.Dither.NONE)
        buf = io.BytesIO()
        img.save(buf, format="BMP", dpi=dpi_tuple)
        return buf.getvalue(), "bmp", "image/bmp"

    if format_id == "bmp_8bit":
        img = Image.fromarray(bin_grid.astype(np.uint8), mode="P")
        pal = [255, 255, 255, 17, 19, 21] + [0, 0, 0] * 254
        img.putpalette(pal)
        buf = io.BytesIO()
        img.save(buf, format="BMP", dpi=dpi_tuple)
        return buf.getvalue(), "bmp", "image/bmp"

    if format_id == "png_1bit":
        mono = np.where(bin_grid == 0, np.uint8(255), np.uint8(0))
        img = Image.fromarray(mono, mode="L").convert("1", dither=Image.Dither.NONE)
        buf = io.BytesIO()
        img.save(buf, format="PNG", bits=1, dpi=dpi_tuple)
        return buf.getvalue(), "png", "image/png"

    if format_id == "tiff":
        mono = np.where(bin_grid == 0, np.uint8(255), np.uint8(0))
        img = Image.fromarray(mono, mode="L").convert("1", dither=Image.Dither.NONE)
        comp = "tiff_lzw" if tiff_compression in ("lzw", "tiff_lzw") else "raw"
        buf = io.BytesIO()
        img.save(buf, format="TIFF", compression=comp, dpi=dpi_tuple)
        return buf.getvalue(), "tiff", "image/tiff"

    raise KeyError(f"Unsupported binary raster format '{format_id}'.")


def export_onepx_file(
    project: OnePxProject,
    format_id: str,
    dpi: Optional[float] = None,
    tiff_compression: str = "raw",  # D1: uncompressed TIFF default
    tile_cols: int = 1,
    tile_rows: int = 1,
    include_guides: bool = False,
    true_density_svg: bool = False,
    naming_style: str = "legacy",
    paper_size: str = "A4",
    cells_per_page: int = 0,
    verify: bool = False,
    weave_id: str = "damask_twill_3_1",
    sss_scale: int = 1,
) -> Tuple[bytes, str, str]:
    """Export 1-Px Line Studio grid in strict binary CAD, tiled point-paper, report, or archive formats."""
    grid = _prepare_export_grid(project, tile_cols=tile_cols, tile_rows=tile_rows, include_guides=include_guides)
    h, w = grid.shape
    dpi_val = float(dpi if dpi is not None else project.calibration.epi)

    if format_id in ("bmp_1bit", "bmp_8bit", "png_1bit", "tiff"):
        raw, ext, mime = _encode_grid_raster(grid, format_id, dpi_val, tiff_compression=tiff_compression)
        if verify:
            check = verify_exported_binary_image(raw, w, h, max_colors=2)
            if not check["verified"]:
                raise ValueError(check["error"] or "Post-export image verification failed.")
        return raw, build_export_filename(project, ext, w, h, naming_style=naming_style), mime

    if format_id == "svg":
        paths = project.vector_paths or [pts for pts, _ in trace_binary_paths(grid > 0, mode="centerline")]
        raw_svg = export_vector_svg(
            paths=paths,
            ends=w,
            picks=h,
            epi=project.calibration.epi,
            ppi=project.calibration.ppi,
            true_density=bool(true_density_svg),
        )
        return raw_svg, build_export_filename(project, "svg", w, h, naming_style=naming_style), "image/svg+xml"

    if format_id in ("graph_png", "graph_pdf"):
        ext = "png" if format_id == "graph_png" else "pdf"
        mime = "image/png" if format_id == "graph_png" else "application/pdf"
        if cells_per_page and int(cells_per_page) > 0:
            raw_graph = render_tiled_point_paper_sheets(
                grid,
                fmt=ext,
                paper_size=paper_size,
                cells_per_page=int(cells_per_page),
                end_origin=project.calibration.end_origin,
                pick_origin=project.calibration.pick_origin,
                step_ends=project.calibration.group_step_ends,
                step_picks=project.calibration.group_step_picks,
                title=project.name,
            )
        else:
            raw_graph = render_numbered_graph_export(
                grid,
                fmt=ext,
                end_origin=project.calibration.end_origin,
                pick_origin=project.calibration.pick_origin,
                step_ends=project.calibration.group_step_ends,
                step_picks=project.calibration.group_step_picks,
                title=project.name,
            )
        fname = f"{_safe_slug(project.name)}_{w}ex{h}p_point_paper.{ext}"
        return raw_graph, fname, mime

    if format_id == "report_csv":
        raw_csv = export_error_report(project, fmt="csv")
        return raw_csv, f"{_safe_slug(project.name)}_{w}ex{h}p_error_report.csv", "text/csv"

    if format_id == "report_pdf":
        raw_pdf = export_error_report(project, fmt="pdf")
        return raw_pdf, f"{_safe_slug(project.name)}_{w}ex{h}p_error_report.pdf", "application/pdf"

    if format_id in ("onepx_project", "dotline1px"):
        raw = serialize_onepx_project(project)
        ext = "dotline1px" if format_id == "dotline1px" else "onepx.dotline"
        return raw, f"{_safe_slug(project.name)}.{ext}", "application/json"

    if format_id == "dlraw":
        raw_bin = serialize_dlraw_uncompressed(project)
        return raw_bin, f"{_safe_slug(project.name)}_{w}ex{h}p.dlraw", "application/octet-stream"

    if format_id == "harness_tie_csv":
        raw_tie = build_harness_tie_csv(grid, project.calibration)
        return raw_tie, f"{_safe_slug(project.name)}_{w}ex{h}p_harness_tie.csv", "text/csv"

    if format_id in ("weaver_graph_pdf", "weaver_graph_png"):
        ext = "pdf" if format_id == "weaver_graph_pdf" else "png"
        mime = "application/pdf" if ext == "pdf" else "image/png"
        raw_wg = render_weaver_punch_graph_sheet(grid, project.calibration, title=project.name, fmt=ext)
        return raw_wg, f"{_safe_slug(project.name)}_{w}ex{h}p_weaver_graph.{ext}", mime

    if format_id in ("card_plates_pdf", "card_plates_svg"):
        ext = "pdf" if format_id == "card_plates_pdf" else "svg"
        mime = "application/pdf" if ext == "pdf" else "image/svg+xml"
        raw_cp = render_punched_card_plates(grid, project.calibration, fmt=ext, title=project.name)
        return raw_cp, f"{_safe_slug(project.name)}_{w}ex{h}p_punched_cards.{ext}", mime

    if format_id == "punch_script_csv":
        raw_ps = export_piano_punch_script_csv(grid, project.calibration)
        return raw_ps, f"{_safe_slug(project.name)}_{w}ex{h}p_piano_punch_script.csv", "text/csv"

    if format_id == "rle_txt":
        raw_rle = export_weaver_rle_txt(grid, project.calibration)
        return raw_rle, f"{_safe_slug(project.name)}_{w}ex{h}p_weaver_rle.txt", "text/plain"

    if format_id in ("cad_4panel_pdf", "cad_4panel_png"):
        ext = "pdf" if format_id == "cad_4panel_pdf" else "png"
        mime = "application/pdf" if ext == "pdf" else "image/png"
        raw_4p = render_four_panel_cad_sheet(
            grid,
            project.calibration,
            weave_id=weave_id,
            scale_factor=max(1, min(4, int(sss_scale or 1))),
            cad_fill_mode=project.pipeline.cad_fill_mode,
            title=project.name,
            fmt=ext,
        )
        return raw_4p, f"{_safe_slug(project.name)}_{w}ex{h}p_cad_4panel.{ext}", mime

    if format_id in ("interweave_png", "interweave_pdf"):
        ext = "pdf" if format_id == "interweave_pdf" else "png"
        mime = "application/pdf" if ext == "pdf" else "image/png"
        raw_iw = render_interweaving_simulation(grid, project.calibration, fmt=ext, title=project.name)
        return raw_iw, f"{_safe_slug(project.name)}_{w}ex{h}p_interweave.{ext}", mime

    if format_id in ("ep_card", "wif"):
        dl_proj = DotlineProject(
            name=project.name,
            grid=np.where(grid > 0, np.uint8(1), np.uint8(0)),
            palette=list(DEFAULT_LOOM_PALETTE[:2]),
            loom=LoomSpec(
                epi=project.calibration.epi,
                ppi=project.calibration.ppi,
                cloth_width_in=max(0.25, w / max(1.0, project.calibration.epi)),
                hooks=max(8, int(project.calibration.total_hooks)),
            ),
            source_kind="onepx_cad",
        )
        if format_id == "ep_card":
            raw_ep, fname_ep = export_ep_card(dl_proj)
            return raw_ep, fname_ep, "application/octet-stream"
        raw_wif, fname_wif = export_wif(dl_proj)
        return raw_wif, fname_wif, "text/plain"

    if format_id == "all_zip":
        raw_zip, check_summary = export_all_bundle_zip(
            project,
            paper_size=paper_size,
            cells_per_page=int(cells_per_page or 0),
        )
        if verify and not check_summary.get("all_verified", True):
            raise ValueError(check_summary.get("error") or "ZIP export verification failed.")
        return raw_zip, f"{_safe_slug(project.name)}_{w}ex{h}p_complete_bundle.zip", "application/zip"

    raise KeyError(f"Unsupported 1-Px export format '{format_id}'.")


def _draw_point_paper_page(
    sub_grid: np.ndarray,
    end_start_x: int,
    pick_start_y: int,
    total_w: int,
    total_h: int,
    end_origin: str = "left",
    pick_origin: str = "bottom",
    step_ends: int = 8,
    step_picks: int = 8,
    page_w_px: int = 1240,
    page_h_px: int = 1754,
    header_text: str = "",
) -> Image.Image:
    """Render one crisp page/tile of a numbered point-paper sheet."""
    sh, sw = sub_grid.shape
    margin_l, margin_t, margin_r, margin_b = 72, 62, 24, 28
    avail_w = max(80, page_w_px - margin_l - margin_r)
    avail_h = max(80, page_h_px - margin_t - margin_b)
    cell_px = max(2, min(20, min(avail_w // max(1, sw), avail_h // max(1, sh))))
    body_w = sw * cell_px
    body_h = sh * cell_px

    img = Image.new("RGB", (page_w_px, page_h_px), (255, 255, 255))
    draw = ImageDraw.Draw(img)

    if header_text:
        draw.text((margin_l, 12), header_text, fill=(15, 81, 50))

    grid_rgb = np.where(sub_grid[:, :, None] > 0, np.uint8(17), np.uint8(255))
    grid_rgb = np.repeat(grid_rgb, 3, axis=2)
    cell_img = Image.fromarray(grid_rgb, mode="RGB").resize((body_w, body_h), Image.Resampling.NEAREST)
    img.paste(cell_img, (margin_l, margin_t))

    if cell_px >= 4:
        for c in range(sw + 1):
            x = margin_l + c * cell_px
            draw.line([(x, margin_t), (x, margin_t + body_h)], fill=(216, 220, 218), width=1)
        for r in range(sh + 1):
            y = margin_t + r * cell_px
            draw.line([(margin_l, y), (margin_l + body_w, y)], fill=(216, 220, 218), width=1)

    se = max(2, int(step_ends))
    sp = max(2, int(step_picks))
    major_e = se * 10
    major_p = sp * 10

    # Vertical end bold group lines + ruler labels
    e_label_stride = se if cell_px >= 5 else (se * 5 if cell_px >= 2 else major_e)
    for c in range(sw):
        gx = end_start_x + c
        end_num = (total_w - gx) if end_origin == "right" else (gx + 1)
        x_line = margin_l + c * cell_px
        x_mid = margin_l + int((c + 0.5) * cell_px)
        if end_num % se == 0:
            is_maj = (end_num % major_e == 0) or (end_num % 100 == 0)
            col = (15, 81, 50) if is_maj else (130, 148, 138)
            bx = margin_l + (c + 1) * cell_px
            draw.line([(bx, margin_t), (bx, margin_t + body_h)], fill=col, width=2 if is_maj else 1)
        if c == 0 or end_num == 1 or (end_num % e_label_stride == 0):
            draw.line([(x_mid, margin_t - 5), (x_mid, margin_t)], fill=(15, 81, 50), width=1)
            draw.text((max(margin_l, x_mid - 8), margin_t - 20), str(end_num), fill=(15, 81, 50))

    # Horizontal pick bold group lines + ruler labels
    p_label_stride = sp if cell_px >= 5 else (sp * 5 if cell_px >= 2 else major_p)
    for r in range(sh):
        gy = pick_start_y + r
        pick_num = (total_h - gy) if pick_origin == "bottom" else (gy + 1)
        y_mid = margin_t + int((r + 0.5) * cell_px)
        if pick_num % sp == 0:
            is_maj = (pick_num % major_p == 0) or (pick_num % 100 == 0)
            col = (15, 81, 50) if is_maj else (130, 148, 138)
            by = margin_t + (r if pick_origin == "bottom" else r + 1) * cell_px
            draw.line([(margin_l, by), (margin_l + body_w, by)], fill=col, width=2 if is_maj else 1)
        if r == 0 or r == sh - 1 or pick_num == 1 or (pick_num % p_label_stride == 0):
            draw.line([(margin_l - 5, y_mid), (margin_l, y_mid)], fill=(15, 81, 50), width=1)
            draw.text((6, max(margin_t, y_mid - 6)), str(pick_num), fill=(15, 81, 50))

    draw.rectangle([margin_l, margin_t, margin_l + body_w, margin_t + body_h], outline=(15, 81, 50), width=2)
    return img


def render_numbered_graph_export(
    grid: np.ndarray,
    fmt: str = "png",
    end_origin: str = "left",
    pick_origin: str = "bottom",
    grid_step: int = 8,
    step_ends: Optional[int] = None,
    step_picks: Optional[int] = None,
    title: str = "DotLine 1-Px CAD Graph",
) -> bytes:
    """Render single-sheet numbered Jacquard CAD graph as PNG or PDF (D2)."""
    h, w = grid.shape
    se = int(step_ends or grid_step or 8)
    sp = int(step_picks or grid_step or 8)
    max_dim = max(w, h)
    cell_px = 10 if max_dim <= 350 else (6 if max_dim <= 700 else (4 if max_dim <= 1200 else 2))
    margin_l, margin_t, margin_r, margin_b = 72, 56, 24, 24
    page = _draw_point_paper_page(
        grid,
        end_start_x=0,
        pick_start_y=0,
        total_w=w,
        total_h=h,
        end_origin=end_origin,
        pick_origin=pick_origin,
        step_ends=se,
        step_picks=sp,
        page_w_px=margin_l + w * cell_px + margin_r,
        page_h_px=margin_t + h * cell_px + margin_b,
        header_text=f"{title} — Ends 1-{w}, Picks 1-{h}",
    )
    buf = io.BytesIO()
    if fmt == "pdf":
        page.save(buf, format="PDF", resolution=150.0)
    else:
        page.save(buf, format="PNG")
    return buf.getvalue()


def render_tiled_point_paper_sheets(
    grid: np.ndarray,
    fmt: str = "pdf",
    paper_size: str = "A4",
    cells_per_page: int = 80,
    end_origin: str = "left",
    pick_origin: str = "bottom",
    step_ends: int = 8,
    step_picks: int = 8,
    title: str = "Saree CAD Point Paper",
) -> bytes:
    """Tile a CAD graph across multi-page A4/A3 sheets with 'Ends a-b, Picks c-d' labels (D2)."""
    h, w = grid.shape
    tile_cells = max(16, min(512, int(cells_per_page)))
    if paper_size.upper() == "A3":
        pw, ph = 1754, 2480
    else:
        pw, ph = 1240, 1754

    x_ranges = [(x0, min(w, x0 + tile_cells)) for x0 in range(0, w, tile_cells)]
    y_ranges = [(y0, min(h, y0 + tile_cells)) for y0 in range(0, h, tile_cells)]
    if pick_origin == "bottom":
        y_ranges = list(reversed(y_ranges))
    if end_origin == "right":
        x_ranges = list(reversed(x_ranges))

    pages: List[Image.Image] = []
    total_pages = max(1, len(x_ranges) * len(y_ranges))
    page_idx = 0
    for y0, y1 in y_ranges:
        for x0, x1 in x_ranges:
            page_idx += 1
            sub = grid[y0:y1, x0:x1]
            e_nums = [(w - x0) if end_origin == "right" else (x0 + 1), (w - (x1 - 1)) if end_origin == "right" else x1]
            p_nums = [(h - (y1 - 1)) if pick_origin == "bottom" else (y0 + 1), (h - y0) if pick_origin == "bottom" else y1]
            e_lo, e_hi = min(e_nums), max(e_nums)
            p_lo, p_hi = min(p_nums), max(p_nums)
            header = f"{title} | Ends {e_lo}-{e_hi}, Picks {p_lo}-{p_hi} | {paper_size.upper()} Page {page_idx}/{total_pages}"
            pages.append(
                _draw_point_paper_page(
                    sub,
                    end_start_x=x0,
                    pick_start_y=y0,
                    total_w=w,
                    total_h=h,
                    end_origin=end_origin,
                    pick_origin=pick_origin,
                    step_ends=step_ends,
                    step_picks=step_picks,
                    page_w_px=pw,
                    page_h_px=ph,
                    header_text=header,
                )
            )

    buf = io.BytesIO()
    if fmt == "pdf":
        pages[0].save(buf, format="PDF", save_all=True, append_images=pages[1:], resolution=150.0)
        return buf.getvalue()

    if len(pages) == 1:
        pages[0].save(buf, format="PNG")
        return buf.getvalue()

    # For PNG tiled export with multiple pages, package cleanly into a ZIP of per-page PNGs
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for idx, im in enumerate(pages, start=1):
            pbuf = io.BytesIO()
            im.save(pbuf, format="PNG")
            zf.writestr(f"page_{idx:03d}.png", pbuf.getvalue())
    return buf.getvalue()


def export_section_crop(
    project: OnePxProject,
    end_start: int,
    end_end: int,
    pick_start: int,
    pick_end: int,
    section_name: str = "Crop",
    format_id: str = "bmp_1bit",
    verify: bool = True,
) -> Tuple[bytes, str, str, Dict[str, Any]]:
    """Crop-only (never resize) exact rectangle [end_start..end_end, pick_start..pick_end] (D3)."""
    h, w = project.grid.shape
    e_lo = max(1, min(w, int(min(end_start, end_end))))
    e_hi = max(e_lo, min(w, int(max(end_start, end_end))))
    p_lo = max(1, min(h, int(min(pick_start, pick_end))))
    p_hi = max(p_lo, min(h, int(max(pick_start, pick_end))))

    if project.calibration.end_origin == "right":
        x0, x1 = w - e_hi, w - e_lo + 1
    else:
        x0, x1 = e_lo - 1, e_hi

    if project.calibration.pick_origin == "bottom":
        y0, y1 = h - p_hi, h - p_lo + 1
    else:
        y0, y1 = p_lo - 1, p_hi

    crop_grid = project.grid[y0:y1, x0:x1].copy()
    ch, cw = crop_grid.shape
    raw, ext, mime = _encode_grid_raster(crop_grid, format_id, project.calibration.epi)
    check = verify_exported_binary_image(raw, cw, ch, max_colors=2) if verify else {"verified": True}
    if verify and not check["verified"]:
        raise ValueError(check["error"] or "Section crop verification failed.")

    fname = build_export_filename(
        project,
        ext,
        cw,
        ch,
        naming_style="cad",
        section_label=section_name,
        end_range=(e_lo, e_hi),
        pick_range=(p_lo, p_hi),
    )
    return raw, fname, mime, check


def export_all_sections_zip(
    project: OnePxProject,
    format_id: str = "bmp_1bit",
) -> Tuple[bytes, List[Dict[str, Any]]]:
    """Export every defined end/pick section band as crop-only files in one ZIP (D3)."""
    buf = io.BytesIO()
    manifest: List[Dict[str, Any]] = []
    h, w = project.grid.shape
    end_bands = project.calibration.end_bands or [{"name": "Full", "start": 1, "end": w}]
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for b in end_bands:
            s_e, e_e = int(b.get("start", 1)), int(b.get("end", w))
            raw, fname, _, check = export_section_crop(
                project,
                end_start=s_e,
                end_end=e_e,
                pick_start=1,
                pick_end=h,
                section_name=str(b.get("name", "Section")),
                format_id=format_id,
                verify=True,
            )
            zf.writestr(fname, raw)
            manifest.append({"filename": fname, "verified": check["verified"]})
    return buf.getvalue(), manifest


def export_error_report(project: OnePxProject, fmt: str = "csv") -> bytes:
    """Export CSV or PDF report listing every open & fixed issue (type, End, Pick, status) (D4)."""
    rep = validate_onepx_grid(project.grid, project.calibration, project.pipeline)
    rows: List[Dict[str, Any]] = []
    for entry in project.fix_log:
        rows.append(
            {
                "type": entry.get("code", ""),
                "category": entry.get("category", ""),
                "end": entry.get("end", 0),
                "pick": entry.get("pick", 0),
                "status": entry.get("status", "fixed"),
                "description": entry.get("message", ""),
            }
        )
    for it in rep.issues:
        rows.append(
            {
                "type": it.code,
                "category": it.category,
                "end": it.end,
                "pick": it.pick,
                "status": "open",
                "description": it.message,
            }
        )

    if fmt == "csv":
        sbuf = io.StringIO()
        writer = csv.writer(sbuf)
        writer.writerow(["Issue Type", "Category", "End", "Pick", "Status", "Description"])
        for r in rows:
            writer.writerow([r["type"], r["category"], r["end"], r["pick"], r["status"], r["description"]])
        return sbuf.getvalue().encode("utf-8")

    # Printable multi-page PDF report
    page_w, page_h = 1240, 1754
    lines_per_page = 52
    chunks = [rows[i : i + lines_per_page] for i in range(0, max(1, len(rows)), lines_per_page)]
    pages: List[Image.Image] = []
    for pidx, chunk in enumerate(chunks, start=1):
        im = Image.new("RGB", (page_w, page_h), (255, 255, 255))
        dr = ImageDraw.Draw(im)
        dr.text(
            (48, 36),
            f"DotLine 1-Px CAD Error Report — {project.name} ({project.ends}e x {project.picks}p) — Page {pidx}/{len(chunks)}",
            fill=(15, 81, 50),
        )
        dr.text(
            (48, 62),
            f"Status: {rep.status.upper()} | Open Errors: {rep.error_count} | Open Warnings: {rep.warning_count} | Fixed Logged: {len(project.fix_log)}",
            fill=(40, 48, 44),
        )
        dr.line([(48, 86), (page_w - 48, 86)], fill=(15, 81, 50), width=2)
        y = 100
        dr.text((48, y), "TYPE", fill=(15, 81, 50))
        dr.text((280, y), "END", fill=(15, 81, 50))
        dr.text((360, y), "PICK", fill=(15, 81, 50))
        dr.text((440, y), "STATUS", fill=(15, 81, 50))
        dr.text((540, y), "DESCRIPTION", fill=(15, 81, 50))
        y += 26
        if not chunk:
            dr.text((48, y), "No open or logged errors — CAD graph is loom-ready.", fill=(15, 81, 50))
        for r in chunk:
            st_col = (15, 81, 50) if r["status"] == "fixed" else (180, 35, 45)
            dr.text((48, y), str(r["type"])[:26], fill=(30, 35, 32))
            dr.text((280, y), str(r["end"]), fill=(30, 35, 32))
            dr.text((360, y), str(r["pick"]), fill=(30, 35, 32))
            dr.text((440, y), str(r["status"]).upper(), fill=st_col)
            dr.text((540, y), str(r["description"])[:72], fill=(60, 68, 64))
            y += 26
        pages.append(im)

    pbuf = io.BytesIO()
    pages[0].save(pbuf, format="PDF", save_all=True, append_images=pages[1:], resolution=150.0)
    return pbuf.getvalue()


def export_all_bundle_zip(
    project: OnePxProject,
    paper_size: str = "A4",
    cells_per_page: int = 80,
) -> Tuple[bytes, Dict[str, Any]]:
    """Download All (ZIP): BMP 1-bit + BMP 8-bit + PNG 1-bit + point-paper PDF + report CSV/PDF + .dotline1px (D6)."""
    grid = _prepare_export_grid(project)
    h, w = grid.shape
    dpi_val = project.calibration.epi
    verifications: List[Dict[str, Any]] = []

    raw_bmp1, ext_b1, _ = _encode_grid_raster(grid, "bmp_1bit", dpi_val)
    verifications.append({"file": "bmp_1bit", **verify_exported_binary_image(raw_bmp1, w, h, 2)})

    raw_bmp8, _, _ = _encode_grid_raster(grid, "bmp_8bit", dpi_val)
    verifications.append({"file": "bmp_8bit", **verify_exported_binary_image(raw_bmp8, w, h, 2)})

    raw_png1, _, _ = _encode_grid_raster(grid, "png_1bit", dpi_val)
    verifications.append({"file": "png_1bit", **verify_exported_binary_image(raw_png1, w, h, 2)})

    raw_pdf = render_tiled_point_paper_sheets(
        grid,
        fmt="pdf",
        paper_size=paper_size,
        cells_per_page=cells_per_page or 160,
        end_origin=project.calibration.end_origin,
        pick_origin=project.calibration.pick_origin,
        step_ends=project.calibration.group_step_ends,
        step_picks=project.calibration.group_step_picks,
        title=project.name,
    )
    raw_csv = export_error_report(project, fmt="csv")
    raw_rep_pdf = export_error_report(project, fmt="pdf")
    raw_proj = serialize_onepx_project(project)
    raw_weaver_pdf = render_weaver_punch_graph_sheet(grid, project.calibration, title=project.name, fmt="pdf")
    raw_cards_pdf = render_punched_card_plates(grid, project.calibration, fmt="pdf", title=project.name)
    raw_punch_csv = export_piano_punch_script_csv(grid, project.calibration)
    raw_rle_txt = export_weaver_rle_txt(grid, project.calibration)
    raw_4panel_pdf = render_four_panel_cad_sheet(
        grid,
        project.calibration,
        weave_id="damask_twill_3_1",
        scale_factor=1,
        cad_fill_mode=project.pipeline.cad_fill_mode,
        title=project.name,
        fmt="pdf",
    )

    stem = _safe_slug(project.name)
    epi = int(round(project.calibration.epi))
    ppi = int(round(project.calibration.ppi))
    lw_tag = f"{int(getattr(project.pipeline, 'line_width', 1))}px"

    zbuf = io.BytesIO()
    with zipfile.ZipFile(zbuf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(f"{stem}_{w}ex{h}p_{epi}x{ppi}_{lw_tag}_1bit.bmp", raw_bmp1)
        zf.writestr(f"{stem}_{w}ex{h}p_{epi}x{ppi}_{lw_tag}_8bit.bmp", raw_bmp8)
        zf.writestr(f"{stem}_{w}ex{h}p_{epi}x{ppi}_{lw_tag}.png", raw_png1)
        zf.writestr(f"{stem}_{w}ex{h}p_point_paper.pdf", raw_pdf)
        zf.writestr(f"{stem}_{w}ex{h}p_weaver_graph.pdf", raw_weaver_pdf)
        zf.writestr(f"{stem}_{w}ex{h}p_punched_cards.pdf", raw_cards_pdf)
        zf.writestr(f"{stem}_{w}ex{h}p_cad_4panel.pdf", raw_4panel_pdf)
        zf.writestr(f"{stem}_{w}ex{h}p_piano_punch_script.csv", raw_punch_csv)
        zf.writestr(f"{stem}_{w}ex{h}p_weaver_rle.txt", raw_rle_txt)
        zf.writestr(f"{stem}_{w}ex{h}p_error_report.csv", raw_csv)
        zf.writestr(f"{stem}_{w}ex{h}p_error_report.pdf", raw_rep_pdf)
        zf.writestr(f"{stem}.dotline1px", raw_proj)

    all_ok = all(v.get("verified", False) for v in verifications)
    err_msg = "; ".join(v["error"] for v in verifications if v.get("error"))
    return zbuf.getvalue(), {"all_verified": all_ok, "checks": verifications, "error": err_msg or None}


def serialize_onepx_project(project: OnePxProject) -> bytes:
    """Save complete project (.dotline1px): original art + settings + edited grid + sections + 250-step history (D5, E5)."""
    payload: Dict[str, Any] = {
        "format": "dotline_1px_v2",
        "name": project.name,
        "ends": project.ends,
        "picks": project.picks,
        "original_width": project.original_width,
        "original_height": project.original_height,
        "auto_detected_mode": project.auto_detected_mode,
        "calibration": project.calibration.to_dict(),
        "pipeline": project.pipeline.to_dict(),
        "guides": project.guides.to_dict(),
        "grid_rle": _rle_encode(project.grid.ravel()),
        "original_filename": project.original_filename,
        "original_ext": project.original_ext,
        "original_b64": base64.b64encode(project.original_bytes).decode("ascii") if project.original_bytes else None,
        "vector_paths": project.vector_paths,
        "fix_log": project.fix_log,
        "history": project.export_history(),
    }
    return json.dumps(payload, separators=(",", ":")).encode("utf-8")


def load_onepx_project(raw_bytes: bytes) -> OnePxProject:
    """Restore a `.dotline1px` or legacy `.onepx.dotline` project file losslessly (D5, E5)."""
    payload = json.loads(raw_bytes.decode("utf-8"))
    if payload.get("format") not in ("dotline_onepx_v1", "dotline_1px_v2"):
        raise ValueError("Unrecognized 1-Px project format.")
    ends = int(payload["ends"])
    picks = int(payload["picks"])
    grid = _rle_decode(payload["grid_rle"], (picks, ends))
    cal = OnePxCalibration.from_dict(payload.get("calibration", {}))
    pipe = PipelineConfig.from_dict(payload.get("pipeline", {}))
    guides = GuideSpec.from_dict(payload.get("guides", {}))
    orig_b64 = payload.get("original_b64")
    orig_bytes = base64.b64decode(orig_b64) if orig_b64 else None
    paths = [[(float(p[0]), float(p[1])) for p in path] for path in payload.get("vector_paths", [])]
    proj = OnePxProject(
        name=str(payload.get("name", "1Px_Design")),
        grid=grid,
        calibration=cal,
        pipeline=pipe,
        guides=guides,
        original_bytes=orig_bytes,
        original_filename=str(payload.get("original_filename", "")),
        original_ext=str(payload.get("original_ext", "")),
        original_width=payload.get("original_width"),
        original_height=payload.get("original_height"),
        auto_detected_mode=payload.get("auto_detected_mode"),
        vector_paths=paths,
        fix_log=payload.get("fix_log") or [],
    )
    proj.restore_history(payload.get("history"))
    return proj
