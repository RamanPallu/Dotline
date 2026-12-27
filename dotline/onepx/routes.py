"""Self-contained Flask Blueprint routes for 1-Px Line Studio (/api/onepx/*)."""

from __future__ import annotations

import base64
import io
import threading
from pathlib import Path
from typing import Dict

import cv2
import numpy as np
from flask import Blueprint, Response, jsonify, request
from PIL import Image

from dotline.engine.converter import decode_image_bytes
from dotline.onepx.calibration import (
    build_repeat_tile_block,
    check_calibration_rules,
    find_broken_seam_joins,
    render_woven_aspect_image,
)
from dotline.onepx.dot2line import convert_dotted_bytes_to_1px
from dotline.onepx.editing import apply_manual_tool_action, cad_flood_fill_test
from dotline.onepx.exporter import (
    export_all_sections_zip,
    export_onepx_file,
    export_section_crop,
    load_onepx_project,
    verify_exported_binary_image,
)
from dotline.onepx.hooks import analyze_hook_optimization, apply_hook_tie_optimization, build_harness_tie_csv
from dotline.onepx.jobs import OnePxJobManager
from dotline.onepx.punch_prep import (
    WEAVE_PRESETS,
    analyze_punch_card_metrics,
    guide_to_punching_graph,
    improve_for_graph_and_punch,
)
from dotline.onepx.tile_store import load_dlraw_uncompressed, slice_uncompressed_tile
from dotline.onepx.models import (
    CUSTOM_NUMBERING_PRESETS,
    NUMBERING_PRESETS,
    ONEPX_PRESETS,
    GuideSpec,
    OnePxCalibration,
    OnePxProject,
    PipelineConfig,
)
from dotline.onepx.pipeline import (
    compute_missed_lines_mask,
    recover_brush_region,
    run_onepx_pipeline,
)
from dotline.onepx.svg_io import get_svg_natural_size, rasterize_svg_to_grid
from dotline.onepx.validator import (
    apply_suggested_fix,
    auto_fix_onepx_grid,
    preview_autofix_summary,
    preview_suggested_fix,
    render_closed_region_preview,
    validate_local_patch,
    validate_onepx_grid,
)


class _OnePxStore:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.projects: Dict[str, OnePxProject] = {}

    def put(self, proj: OnePxProject) -> None:
        with self._lock:
            self.projects[proj.project_id] = proj
            if len(self.projects) > 12:
                oldest = next(iter(self.projects))
                if oldest != proj.project_id:
                    self.projects.pop(oldest, None)

    def get(self, project_id: str) -> OnePxProject:
        with self._lock:
            if project_id not in self.projects:
                raise KeyError(f"1-Px project '{project_id}' not found.")
            return self.projects[project_id]


_store = _OnePxStore()
_jobs = OnePxJobManager(max_workers=2)

onepx_bp = Blueprint("onepx", __name__, url_prefix="/api/onepx")


def _encode_grid_response(proj: OnePxProject, include_report: bool = True, include_original: bool = False) -> Dict:
    report = validate_onepx_grid(proj.grid, proj.calibration, proj.pipeline) if include_report else None
    if report is not None:
        proj.last_report = report
    payload = {
        "project": proj.to_meta_dict(),
        "grid_b64": base64.b64encode(proj.grid.tobytes()).decode("ascii"),
        "calibration_check": check_calibration_rules(proj.calibration),
    }
    if report is not None:
        payload["validation"] = report.to_dict()
        hk = analyze_hook_optimization(proj.grid, proj.calibration)
        payload["hooks_summary"] = {k: v for k, v in hk.items() if k not in ("col_hook_map", "col_flags")}
        payload["punch_summary"] = analyze_punch_card_metrics(proj.grid, proj.calibration)
    if include_original and proj.original_bytes:
        payload["original_b64"] = _original_to_png_b64(proj.original_bytes, proj.original_ext)
    return payload


def _original_to_png_b64(raw_bytes: bytes, ext: str) -> str:
    """Return exact-resolution PNG data URL of original art (no resizing/EXIF rotation)."""
    if ext.lower() == ".svg":
        w, h = get_svg_natural_size(raw_bytes)
        g, _ = rasterize_svg_to_grid(raw_bytes, ends=w, picks=h, aspect_correction=False)
        rgb = np.where(g[:, :, None] > 0, np.uint8(25), np.uint8(255))
        rgb = np.repeat(rgb, 3, axis=2)
    else:
        rgb, _, _ = decode_image_bytes(raw_bytes)
    buf = io.BytesIO()
    Image.fromarray(rgb, mode="RGB").save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


@onepx_bp.route("/presets", methods=["GET"])
def get_presets():
    return jsonify({
        "presets": ONEPX_PRESETS,
        "numbering_presets": NUMBERING_PRESETS + list(CUSTOM_NUMBERING_PRESETS.values()),
    })


@onepx_bp.route("/numbering-presets", methods=["GET", "POST"])
def numbering_presets():
    if request.method == "POST":
        data = request.get_json(force=True)
        name = str(data.get("name", "Custom Preset")).strip() or "Custom Preset"
        pid = str(data.get("id") or f"custom_{len(CUSTOM_NUMBERING_PRESETS) + 1}")
        entry = {
            "id": pid,
            "name": name,
            "total_hooks": int(data.get("total_hooks", 1344)),
            "group_step_ends": int(data.get("group_step_ends", 8)),
            "group_step_picks": int(data.get("group_step_picks", 8)),
            "epi": float(data.get("epi", 192.0)),
            "ppi": float(data.get("ppi", 60.0)),
            "end_origin": str(data.get("end_origin", "left")),
            "pick_origin": str(data.get("pick_origin", "bottom")),
            "hook_start": int(data.get("hook_start", 1)),
            "selvedge_offset": int(data.get("selvedge_offset", 0)),
        }
        CUSTOM_NUMBERING_PRESETS[pid] = entry
        return jsonify({"saved": entry, "numbering_presets": NUMBERING_PRESETS + list(CUSTOM_NUMBERING_PRESETS.values())})
    return jsonify({"numbering_presets": NUMBERING_PRESETS + list(CUSTOM_NUMBERING_PRESETS.values())})


@onepx_bp.route("/new", methods=["POST"])
def create_blank():
    data = request.get_json(silent=True) or {}
    cal = OnePxCalibration.from_dict(data.get("calibration", {}))
    pipe = PipelineConfig.from_dict(data.get("pipeline", {}))
    guides = GuideSpec.from_dict(data.get("guides", {}))
    proj = OnePxProject(
        name=str(data.get("name", "Blank_1Px_Grid")),
        calibration=cal,
        pipeline=pipe,
        guides=guides,
    )
    _store.put(proj)
    return jsonify(_encode_grid_response(proj))


@onepx_bp.route("/from-grid", methods=["POST"])
def create_from_grid():
    """Import an extracted Single-Line / Punch Card binary grid directly into Size-Locked 1-Px Studio."""
    data = request.get_json(force=True)
    w = max(8, int(data["width"]))
    h = max(8, int(data["height"]))
    raw = base64.b64decode(data["grid_b64"])
    arr = np.frombuffer(raw, dtype=np.uint8)
    if arr.size != w * h:
        return jsonify({"error": f"Grid buffer size mismatch ({arr.size} != {w * h})."}), 400
    bin_grid = np.where(arr.reshape((h, w)) > 0, np.uint8(1), np.uint8(0))
    cal = OnePxCalibration.from_dict(data.get("calibration", {}))
    cal.target_ends = w
    cal.target_picks = h
    cal.size_locked = True
    if "mirror_mode" in data:
        cal.mirror_mode = str(data["mirror_mode"])
    pipe = PipelineConfig.from_dict(data.get("pipeline", {}))

    buf = io.BytesIO()
    mono = np.where(bin_grid > 0, np.uint8(18), np.uint8(255))
    rgb = np.repeat(mono[:, :, None], 3, axis=2)
    Image.fromarray(rgb, mode="RGB").save(buf, format="PNG")
    orig_png = buf.getvalue()

    proj = OnePxProject(
        name=str(data.get("name", "SingleLine_CAD")),
        grid=bin_grid,
        calibration=cal,
        pipeline=pipe,
        original_bytes=orig_png,
        original_filename=f"{str(data.get('name', 'SingleLine_CAD'))}.png",
        original_ext=".png",
        original_width=w,
        original_height=h,
        auto_detected_mode="centerline",
    )
    _store.put(proj)
    return jsonify(_encode_grid_response(proj, include_report=True, include_original=True))


def _parse_upload_request() -> tuple[str, bytes | None, dict, dict, bool]:
    """Parse multipart or JSON design upload payload cleanly."""
    filename = "design.png"
    raw_bytes: bytes | None = None
    cal_data: dict = {}
    pipe_data: dict = {}
    dot2line_flag = False

    if "file" in request.files:
        import json

        f = request.files["file"]
        filename = f.filename or "upload.png"
        raw_bytes = f.read()
        if request.form.get("calibration"):
            cal_data = json.loads(request.form["calibration"])
        if request.form.get("pipeline"):
            pipe_data = json.loads(request.form["pipeline"])
        dot2line_flag = str(request.form.get("dot2line", "")).lower() in ("1", "true", "yes")
    else:
        data = request.get_json(silent=True) or {}
        if "sample_id" in data:
            from dotline.samples import get_sample_bytes

            meta, raw_bytes = get_sample_bytes(data["sample_id"])
            filename = f"{meta['id']}.png"
        elif "data_b64" in data:
            b64 = data["data_b64"]
            if "," in b64:
                b64 = b64.split(",", 1)[1]
            raw_bytes = base64.b64decode(b64)
            filename = str(data.get("filename", "upload.png"))
        cal_data = data.get("calibration", {})
        pipe_data = data.get("pipeline", {})
        dot2line_flag = bool(data.get("dot2line", False))

    return filename, raw_bytes, cal_data, pipe_data, dot2line_flag


def _create_dot2line_project(filename: str, raw_bytes: bytes, cal_data: dict, pipe_data: dict):
    """Run strict 1-on/1-off dotted-to-1px converter and load result at locked WxH."""
    res = convert_dotted_bytes_to_1px(raw_bytes)
    if not res.get("ok"):
        return (
            jsonify(
                {
                    "error": res.get("warning", "Not a valid 1-on/1-off dotted image."),
                    "warning": res.get("warning", ""),
                    "dot2line_report": res.get("report"),
                }
            ),
            422,
        )

    w = int(res["width"])
    h = int(res["height"])
    cal = OnePxCalibration.from_dict(cal_data)
    cal.target_ends = w
    cal.target_picks = h
    cal.size_locked = True
    cal.aspect_correction = False

    pipe = PipelineConfig.from_dict(pipe_data)
    pipe.line_mode = "centerline"
    pipe.auto_line_mode = False
    pipe.line_width = 1
    pipe.connectivity = 8

    ext = Path(filename).suffix.lower() or ".bmp"
    stem = Path(filename).stem or "Dotted_1Px"
    proj = OnePxProject(
        name=stem,
        grid=res["grid"],
        calibration=cal,
        pipeline=pipe,
        original_bytes=raw_bytes,
        original_filename=filename,
        original_ext=ext,
        original_width=w,
        original_height=h,
        auto_detected_mode="centerline",
        vector_paths=[],
    )
    _store.put(proj)
    payload = _encode_grid_response(proj, include_report=True, include_original=True)
    payload["dot2line_report"] = res["report"]
    return jsonify(payload)


@onepx_bp.route("/dot2line", methods=["POST"])
def dot2line_upload():
    """Convert an uploaded 1-on/1-off dotted BMP/PNG/JPG into a strict 1-px OnePxProject at locked WxH."""
    filename, raw_bytes, cal_data, pipe_data, _ = _parse_upload_request()
    if not raw_bytes:
        return jsonify({"error": "No dotted image file received."}), 400
    try:
        return _create_dot2line_project(filename, raw_bytes, cal_data, pipe_data)
    except ValueError as err:
        return jsonify({"error": str(err)}), 400


@onepx_bp.route("/project/<project_id>/dot2line", methods=["POST"])
def dot2line_reconvert_project(project_id: str):
    """Re-convert the active project's original image using strict 1-on/1-off dotted reconstruction."""
    proj = _store.get(project_id)
    if not proj.original_bytes:
        return jsonify({"error": "No original dotted artwork loaded on this project."}), 400
    res = convert_dotted_bytes_to_1px(proj.original_bytes)
    if not res.get("ok"):
        return (
            jsonify(
                {
                    "error": res.get("warning", "Not a valid 1-on/1-off dotted image."),
                    "warning": res.get("warning", ""),
                    "dot2line_report": res.get("report"),
                }
            ),
            422,
        )
    proj.push_undo()
    proj.calibration.target_ends = int(res["width"])
    proj.calibration.target_picks = int(res["height"])
    proj.calibration.size_locked = True
    proj.pipeline.line_mode = "centerline"
    proj.pipeline.line_width = 1
    proj.pipeline.connectivity = 8
    proj.grid = res["grid"]
    payload = _encode_grid_response(proj, include_report=True, include_original=False)
    payload["dot2line_report"] = res["report"]
    return jsonify(payload)


@onepx_bp.route("/import", methods=["POST"])
def import_design():
    filename, raw_bytes, cal_data, pipe_data, dot2line_flag = _parse_upload_request()

    if not raw_bytes:
        return jsonify({"error": "No design file received."}), 400

    if dot2line_flag:
        return _create_dot2line_project(filename, raw_bytes, cal_data, pipe_data)

    ext = Path(filename).suffix.lower() or ".png"
    stem = Path(filename).stem or "1Px_Design"

    if ext == ".dlraw":
        proj = load_dlraw_uncompressed(raw_bytes)
        _store.put(proj)
        return jsonify(_encode_grid_response(proj, include_original=True))

    if filename.lower().endswith(".onepx.dotline") or ext in (".dotline", ".dotline1px"):
        try:
            proj = load_onepx_project(raw_bytes)
            _store.put(proj)
            return jsonify(_encode_grid_response(proj, include_original=True))
        except Exception:
            if ext in (".dotline", ".dotline1px"):
                pass

    cal = OnePxCalibration.from_dict(cal_data)
    pipe = PipelineConfig.from_dict(pipe_data)

    # S1: Output WxH MUST equal the uploaded image's exact pixel WxH by default!
    if ext == ".svg":
        src_w, src_h = get_svg_natural_size(raw_bytes)
    else:
        rgb, _, _ = decode_image_bytes(raw_bytes)
        src_h, src_w = rgb.shape[:2]

    if "target_ends" not in cal_data:
        cal.target_ends = src_w
    if "target_picks" not in cal_data:
        cal.target_picks = src_h
    if "size_locked" not in cal_data:
        cal.size_locked = True
    if cal.size_locked:
        cal.target_ends = src_w
        cal.target_picks = src_h
    cal.aspect_correction = bool(cal_data.get("aspect_correction", False))

    if "line_mode" not in pipe_data and "auto_line_mode" not in pipe_data:
        pipe.auto_line_mode = True

    res = run_onepx_pipeline(
        raw_bytes=raw_bytes,
        calibration=cal,
        config=pipe,
        file_ext=ext,
        auto_fit_height=False,
    )
    if pipe.auto_line_mode:
        pipe.line_mode = res.get("auto_detected_mode", pipe.line_mode)
        pipe.auto_line_mode = False

    proj = OnePxProject(
        name=stem,
        grid=res["grid"],
        calibration=cal,
        pipeline=pipe,
        original_bytes=raw_bytes,
        original_filename=filename,
        original_ext=ext,
        original_width=src_w,
        original_height=src_h,
        auto_detected_mode=res.get("auto_detected_mode", pipe.line_mode),
        vector_paths=res["vector_paths"],
    )
    _store.put(proj)
    return jsonify(_encode_grid_response(proj, include_original=True))


@onepx_bp.route("/project/<project_id>/preview", methods=["POST"])
def preview_pipeline(project_id: str):
    """Re-run pipeline from ORIGINAL art at locked WxH (or unlocked WxH) when Detail/mode changes (S1, T2)."""
    proj = _store.get(project_id)
    data = request.get_json(silent=True) or {}
    cal = OnePxCalibration.from_dict(data.get("calibration", proj.calibration.to_dict()))
    pipe = PipelineConfig.from_dict(data.get("pipeline", proj.pipeline.to_dict()))

    # Never alter WxH while size_locked is True (S1, T2)
    if cal.size_locked:
        cal.target_ends = proj.ends
        cal.target_picks = proj.picks

    if proj.original_bytes is None:
        proj.calibration = cal
        proj.pipeline = pipe
        return jsonify(_encode_grid_response(proj))

    res = run_onepx_pipeline(
        raw_bytes=proj.original_bytes,
        calibration=cal,
        config=pipe,
        file_ext=proj.original_ext,
        auto_fit_height=False,
        preview_max_dim=None,
    )
    proj.calibration = cal
    proj.pipeline = pipe
    proj.grid = res["grid"]
    proj.vector_paths = res["vector_paths"]
    return jsonify(_encode_grid_response(proj))


@onepx_bp.route("/project/<project_id>/apply", methods=["POST"])
def apply_pipeline_job(project_id: str):
    """Run full-resolution processing synchronously (small grids) or via background job (Q1)."""
    proj = _store.get(project_id)
    data = request.get_json(silent=True) or {}
    cal_payload = data.get("calibration", {})
    cal = OnePxCalibration.from_dict(cal_payload if cal_payload else proj.calibration.to_dict())
    pipe = PipelineConfig.from_dict(data.get("pipeline", proj.pipeline.to_dict()))
    guides = GuideSpec.from_dict(data.get("guides", proj.guides.to_dict()))
    auto_fit_h = bool(data.get("auto_fit_height", False))
    explicit_size_req = ("target_ends" in cal_payload or "target_picks" in cal_payload) and ("size_locked" not in cal_payload)
    if cal.size_locked and not explicit_size_req and proj.original_bytes is not None:
        cal.target_ends = proj.ends
        cal.target_picks = proj.picks
    async_mode = bool(data.get("async", (cal.target_ends * cal.target_picks) > 1_200_000))

    if proj.original_bytes is None:
        proj.calibration = cal
        proj.pipeline = pipe
        proj.guides = guides
        return jsonify({"mode": "sync", **_encode_grid_response(proj)})

    def _run_task(progress_cb):
        res = run_onepx_pipeline(
            raw_bytes=proj.original_bytes,
            calibration=cal,
            config=pipe,
            file_ext=proj.original_ext,
            auto_fit_height=auto_fit_h,
            progress_cb=progress_cb,
        )
        proj.push_undo()
        proj.calibration = cal
        proj.pipeline = pipe
        proj.guides = guides
        proj.grid = res["grid"]
        proj.vector_paths = res["vector_paths"]
        return _encode_grid_response(proj)

    if async_mode:
        job_id = _jobs.submit(_run_task)
        return jsonify({"mode": "async", "job_id": job_id})

    result = _run_task(lambda *_: None)
    return jsonify({"mode": "sync", **result})


@onepx_bp.route("/jobs/<job_id>", methods=["GET"])
def get_job_status(job_id: str):
    st = _jobs.get(job_id)
    return jsonify(st.to_dict())


@onepx_bp.route("/project/<project_id>/edit", methods=["POST"])
def edit_project(project_id: str):
    proj = _store.get(project_id)
    data = request.get_json(force=True)
    if data.get("push_undo", True):
        proj.push_undo()

    dirty_bbox = data.get("dirty_bbox")
    if "grid_b64" in data:
        raw = base64.b64decode(data["grid_b64"])
        ends = int(data.get("ends", proj.ends))
        picks = int(data.get("picks", proj.picks))
        arr = np.frombuffer(raw, dtype=np.uint8)
        if arr.size != ends * picks:
            return jsonify({"error": "Grid buffer size mismatch."}), 400
        proj.grid = np.where(arr.reshape((picks, ends)) > 0, np.uint8(1), np.uint8(0))
    elif "action" in data:
        action = data["action"]
        tool = action.get("tool", "pencil")
        if tool == "recover" and proj.original_bytes is not None:
            pts = [(int(p[0]), int(p[1])) for p in action.get("points", [])]
            proj.grid = recover_brush_region(
                proj.original_bytes,
                proj.grid,
                pts,
                calibration=proj.calibration,
                config=proj.pipeline,
                brush_radius=int(action.get("radius", 10)),
                file_ext=proj.original_ext,
            )
            if pts:
                xs, ys = [p[0] for p in pts], [p[1] for p in pts]
                dirty_bbox = [min(xs), min(ys), max(xs), max(ys)]
        else:
            proj.grid = apply_manual_tool_action(
                proj.grid,
                action,
                connectivity=proj.pipeline.connectivity,
                mirror_mode=proj.calibration.mirror_mode,
            )

    if "name" in data:
        proj.name = str(data["name"])
    if "guides" in data:
        proj.guides = GuideSpec.from_dict(data["guides"])
    if "calibration" in data:
        proj.calibration = OnePxCalibration.from_dict(data["calibration"])
    if "pipeline" in data:
        proj.pipeline = PipelineConfig.from_dict(data["pipeline"])

    do_validate = bool(data.get("validate", True))
    is_huge = (proj.ends * proj.picks) > 2_000_000
    if do_validate and is_huge and dirty_bbox and len(dirty_bbox) == 4:
        local_val = validate_local_patch(
            proj.grid,
            int(dirty_bbox[0]), int(dirty_bbox[1]), int(dirty_bbox[2]), int(dirty_bbox[3]),
            proj.calibration, proj.pipeline,
        )
        resp = _encode_grid_response(proj, include_report=False)
        resp["local_validation"] = local_val
        if proj.last_report is not None:
            resp["validation"] = proj.last_report.to_dict()
        return jsonify(resp)

    return jsonify(_encode_grid_response(proj, include_report=do_validate))


@onepx_bp.route("/project/<project_id>/flip-for-loom", methods=["POST"])
def flip_for_loom_endpoint(project_id: str):
    """Explicit vertical image flip for loom orientation (N3 - separate from Pick numbering)."""
    proj = _store.get(project_id)
    proj.push_undo()
    proj.grid = np.flipud(proj.grid).copy()
    return jsonify(_encode_grid_response(proj))


@onepx_bp.route("/project/<project_id>/missed-lines", methods=["POST"])
def missed_lines_endpoint(project_id: str):
    """Return binary mask (1 = missed original stroke with no 1-px line nearby) for BLUE overlay (2.L3)."""
    proj = _store.get(project_id)
    if proj.original_bytes is None:
        empty = np.zeros((proj.picks, proj.ends), dtype=np.uint8)
        return jsonify({"missed_b64": base64.b64encode(empty.tobytes()).decode("ascii"), "missed_count": 0, "width": proj.ends, "height": proj.picks})
    missed = compute_missed_lines_mask(
        proj.original_bytes,
        proj.grid,
        proj.calibration,
        proj.pipeline,
        file_ext=proj.original_ext,
    )
    return jsonify({
        "missed_b64": base64.b64encode(missed.tobytes()).decode("ascii"),
        "missed_count": int(np.count_nonzero(missed)),
        "width": int(missed.shape[1]),
        "height": int(missed.shape[0]),
    })


@onepx_bp.route("/project/<project_id>/suggest-fix", methods=["POST"])
def suggest_fix_endpoint(project_id: str):
    """Preview (or accept & apply) a targeted 1-click suggested fix with before/after comparison (E2)."""
    proj = _store.get(project_id)
    data = request.get_json(force=True)
    issue = data.get("issue") or {}
    apply_now = bool(data.get("apply", False))
    if not apply_now:
        return jsonify(preview_suggested_fix(proj.grid, issue, proj.calibration, proj.pipeline))

    proj.push_undo()
    new_grid, summary = apply_suggested_fix(proj.grid, issue, proj.calibration, proj.pipeline)
    proj.grid = new_grid
    proj.fix_log.append({
        "code": issue.get("code", summary.get("code", "")),
        "category": issue.get("category", ""),
        "end": issue.get("end", 0),
        "pick": issue.get("pick", 0),
        "status": "fixed",
        "message": summary.get("description", issue.get("message", "")),
    })
    resp = _encode_grid_response(proj)
    resp["fix_summary"] = summary
    return jsonify(resp)


@onepx_bp.route("/project/<project_id>/autofix-preview", methods=["POST"])
def autofix_preview_endpoint(project_id: str):
    proj = _store.get(project_id)
    data = request.get_json(silent=True) or {}
    return jsonify(preview_autofix_summary(proj.grid, proj.calibration, proj.pipeline, target_code=data.get("code")))


@onepx_bp.route("/project/<project_id>/undo", methods=["POST"])
def undo_project(project_id: str):
    proj = _store.get(project_id)
    proj.undo()
    return jsonify(_encode_grid_response(proj))


@onepx_bp.route("/project/<project_id>/redo", methods=["POST"])
def redo_project(project_id: str):
    proj = _store.get(project_id)
    proj.redo()
    return jsonify(_encode_grid_response(proj))


@onepx_bp.route("/project/<project_id>/validate", methods=["POST"])
def validate_endpoint(project_id: str):
    proj = _store.get(project_id)
    data = request.get_json(silent=True) or {}
    if "calibration" in data:
        proj.calibration = OnePxCalibration.from_dict(data["calibration"])
    if "pipeline" in data:
        proj.pipeline = PipelineConfig.from_dict(data["pipeline"])
    report = validate_onepx_grid(proj.grid, proj.calibration, proj.pipeline)
    proj.last_report = report
    return jsonify({"validation": report.to_dict(), "calibration_check": check_calibration_rules(proj.calibration)})


@onepx_bp.route("/project/<project_id>/autofix", methods=["POST"])
def autofix_endpoint(project_id: str):
    proj = _store.get(project_id)
    data = request.get_json(silent=True) or {}
    target_code = data.get("code")
    rep_before = validate_onepx_grid(proj.grid, proj.calibration, proj.pipeline)
    proj.push_undo()
    proj.grid = auto_fix_onepx_grid(proj.grid, proj.calibration, proj.pipeline, target_code=target_code)
    resp = _encode_grid_response(proj)
    remaining_ids = {(i["code"], i["end"], i["pick"]) for i in resp.get("validation", {}).get("issues", [])}
    for it in rep_before.issues:
        if target_code is None or it.code == target_code:
            if (it.code, it.end, it.pick) not in remaining_ids:
                proj.fix_log.append({
                    "code": it.code,
                    "category": it.category,
                    "end": it.end,
                    "pick": it.pick,
                    "status": "fixed",
                    "message": it.message,
                })
    return jsonify(resp)


@onepx_bp.route("/project/<project_id>/flood-test", methods=["POST"])
def flood_test_endpoint(project_id: str):
    proj = _store.get(project_id)
    data = request.get_json(force=True)
    mode = str(data.get("cad_fill_mode", proj.pipeline.cad_fill_mode))
    res = cad_flood_fill_test(proj.grid, int(data["end"]), int(data["pick"]), cad_fill_mode=mode)
    return jsonify(
        {
            "filled_pixels": res["filled_pixels"],
            "leaked_to_border": res["leaked_to_border"],
            "cad_fill_mode": res["cad_fill_mode"],
            "mask_b64": base64.b64encode(res["mask"].tobytes()).decode("ascii"),
        }
    )


@onepx_bp.route("/project/<project_id>/region-preview", methods=["POST"])
def region_preview_endpoint(project_id: str):
    proj = _store.get(project_id)
    data = request.get_json(silent=True) or {}
    mode = str(data.get("cad_fill_mode", proj.pipeline.cad_fill_mode))
    rgb = render_closed_region_preview(proj.grid, cad_fill_mode=mode)
    buf = io.BytesIO()
    Image.fromarray(rgb, mode="RGB").save(buf, format="PNG")
    return jsonify({"preview_b64": "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")})


@onepx_bp.route("/project/<project_id>/repeat-preview", methods=["POST"])
def repeat_preview_endpoint(project_id: str):
    proj = _store.get(project_id)
    data = request.get_json(silent=True) or {}
    repeat_type = str(data.get("repeat_type", proj.calibration.repeat_type))
    cols = max(1, min(5, int(data.get("cols", 3))))
    rows = max(1, min(5, int(data.get("rows", 3))))
    tiled = build_repeat_tile_block(proj.grid, repeat_type=repeat_type, cols=cols, rows=rows)
    broken = find_broken_seam_joins(proj.grid, repeat_type=repeat_type)
    return jsonify(
        {
            "width": int(tiled.shape[1]),
            "height": int(tiled.shape[0]),
            "grid_b64": base64.b64encode(tiled.tobytes()).decode("ascii"),
            "broken_joins": broken,
        }
    )


@onepx_bp.route("/project/<project_id>/tile", methods=["GET"])
def raw_tile_endpoint(project_id: str):
    """Serve raw uncompressed binary tile `[x0:x0+tw, y0:y0+th]` without base64/JSON overhead."""
    proj = _store.get(project_id)
    x0 = int(request.args.get("x0", 0))
    y0 = int(request.args.get("y0", 0))
    tw = int(request.args.get("w", min(1024, proj.ends)))
    th = int(request.args.get("h", min(1024, proj.picks)))
    stride = int(request.args.get("stride", 1))
    raw_bytes, out_w, out_h = slice_uncompressed_tile(proj.grid, x0=x0, y0=y0, tw=tw, th=th, stride_step=stride)
    return Response(
        raw_bytes,
        mimetype="application/octet-stream",
        headers={
            "X-Tile-Width": str(out_w),
            "X-Tile-Height": str(out_h),
            "X-Tile-Stride": str(max(1, stride)),
        },
    )


@onepx_bp.route("/project/<project_id>/optimize-hooks", methods=["POST"])
def optimize_hooks_endpoint(project_id: str):
    """Analyze or apply Jacquard hook optimization (cast-out dead ends, mirror fold, shared-lift tie CSV)."""
    proj = _store.get(project_id)
    data = request.get_json(silent=True) or {}
    action_mode = data.get("mode")
    if action_mode in ("trim_dead_margins", "mirror_symmetry"):
        proj.push_undo()
        new_grid, opt_info = apply_hook_tie_optimization(proj.grid, proj.calibration, mode=str(action_mode))
        proj.grid = new_grid
        proj.calibration.target_ends = int(new_grid.shape[1])
        proj.calibration.target_picks = int(new_grid.shape[0])
        resp = _encode_grid_response(proj)
        resp["hook_optimization"] = opt_info
        return jsonify(resp)

    summary = analyze_hook_optimization(proj.grid, proj.calibration)
    return jsonify({
        "hooks_summary": {k: v for k, v in summary.items() if k not in ("col_hook_map", "col_flags")},
        "tie_csv_b64": base64.b64encode(build_harness_tie_csv(proj.grid, proj.calibration)).decode("ascii"),
    })


@onepx_bp.route("/project/<project_id>/improve-punch", methods=["POST"])
def improve_punch_endpoint(project_id: str):
    """Auto-improve pattern for graph printing & mechanical/electronic Jacquard card punching."""
    proj = _store.get(project_id)
    data = request.get_json(silent=True) or {}
    auto_bind = bool(data.get("auto_bind_long_floats", False))
    max_float_len = max(2, int(data.get("max_float_len", 8)))
    bind_weave = str(data.get("bind_weave", "satin_8"))
    apply_changes = bool(data.get("apply", True))

    improved, stats = improve_for_graph_and_punch(
        proj.grid,
        proj.calibration,
        proj.pipeline,
        auto_bind_long_floats=auto_bind,
        max_float_len=max_float_len,
        bind_weave=bind_weave,
    )
    if apply_changes:
        proj.push_undo()
        proj.grid = improved
        proj.fix_log.append({
            "type": "improve_graph_and_punch",
            "added": stats["added_pixels"],
            "removed": stats["removed_pixels"],
            "jaggies_smoothed": stats["jaggies_smoothed"],
            "floats_bound": stats["floats_bound"],
        })
        resp = _encode_grid_response(proj)
        resp["punch_improvement"] = stats
        return jsonify(resp)

    return jsonify({"punch_improvement": stats, "punch_summary": stats["after_card"]})


@onepx_bp.route("/project/<project_id>/punch-graph", methods=["POST"])
def punch_graph_endpoint(project_id: str):
    """Convert Guide Graph -> Punching Graph using saree/damask weave & optional SSS scaling."""
    proj = _store.get(project_id)
    data = request.get_json(silent=True) or {}
    weave_id = str(data.get("weave_id", "damask_twill_3_1"))
    sss_scale = max(1, min(4, int(data.get("sss_scale", 1) or 1)))
    apply_canvas = bool(data.get("apply_to_canvas", False))

    punch_1x1, info_1x1 = guide_to_punching_graph(
        proj.grid,
        weave_id=weave_id,
        scale_ends=1,
        scale_picks=1,
        cad_fill_mode=proj.pipeline.cad_fill_mode,
    )
    if sss_scale > 1:
        _, info_scaled = guide_to_punching_graph(
            proj.grid,
            weave_id=weave_id,
            scale_ends=sss_scale,
            scale_picks=sss_scale,
            cad_fill_mode=proj.pipeline.cad_fill_mode,
        )
    else:
        info_scaled = info_1x1

    if apply_canvas:
        proj.push_undo()
        proj.grid = punch_1x1
        proj.fix_log.append({
            "type": "guide_to_punch_graph",
            "weave_id": weave_id,
            "closed_interior_pixels": info_1x1["closed_interior_pixels"],
            "boundary_cuts_fixed": info_1x1["boundary_cuts_fixed"],
        })
        resp = _encode_grid_response(proj)
        resp["punch_graph"] = info_scaled
        resp["weave_presets"] = WEAVE_PRESETS
        return jsonify(resp)

    return jsonify({"punch_graph": info_scaled, "weave_presets": WEAVE_PRESETS})


@onepx_bp.route("/project/<project_id>/woven-preview", methods=["POST"])
def woven_preview_endpoint(project_id: str):
    proj = _store.get(project_id)
    rgb = render_woven_aspect_image(proj.grid, epi=proj.calibration.epi, ppi=proj.calibration.ppi)
    buf = io.BytesIO()
    Image.fromarray(rgb, mode="RGB").save(buf, format="PNG")
    return jsonify({"preview_b64": "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")})


@onepx_bp.route("/project/<project_id>/export", methods=["POST"])
def export_endpoint(project_id: str):
    proj = _store.get(project_id)
    data = request.get_json(force=True)
    format_id = str(data.get("format_id", "bmp_1bit"))
    verify = bool(data.get("verify", True))
    naming_style = str(data.get("naming_style", "cad"))
    try:
        raw, filename, mime = export_onepx_file(
            proj,
            format_id=format_id,
            dpi=data.get("dpi"),
            tiff_compression=str(data.get("tiff_compression", "raw")),
            tile_cols=int(data.get("tile_cols", 1)),
            tile_rows=int(data.get("tile_rows", 1)),
            include_guides=bool(data.get("include_guides", False)),
            true_density_svg=bool(data.get("true_density_svg", False)),
            naming_style=naming_style,
            paper_size=str(data.get("paper_size", "A4")),
            cells_per_page=int(data.get("cells_per_page", 0) or 0),
            verify=verify,
            weave_id=str(data.get("weave_id", "damask_twill_3_1")),
            sss_scale=int(data.get("sss_scale", 1) or 1),
        )
    except ValueError as err:
        return jsonify({"error": str(err)}), 422

    verification = None
    if verify and format_id in ("bmp_1bit", "bmp_8bit", "png_1bit", "tiff"):
        verification = verify_exported_binary_image(
            raw,
            proj.ends * max(1, int(data.get("tile_cols", 1))),
            proj.picks * max(1, int(data.get("tile_rows", 1))),
            max_colors=2,
        )
        if not verification["verified"]:
            return jsonify({"error": verification["error"], "verification": verification}), 422

    if data.get("as_json", True):
        return jsonify(
            {
                "filename": filename,
                "mime_type": mime,
                "size_bytes": len(raw),
                "verification": verification,
                "data_b64": base64.b64encode(raw).decode("ascii"),
            }
        )
    return Response(raw, mimetype=mime, headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@onepx_bp.route("/project/<project_id>/export-section", methods=["POST"])
def export_section_endpoint(project_id: str):
    """Export crop-only section(s) with exact End/Pick ranges in filenames & D8 verification (D3)."""
    proj = _store.get(project_id)
    data = request.get_json(force=True)
    format_id = str(data.get("format_id", "bmp_1bit"))
    if bool(data.get("all_sections", False)):
        raw_zip, manifest = export_all_sections_zip(proj, format_id=format_id)
        fname = f"{proj.name.replace(' ', '_')}_{proj.ends}ex{proj.picks}p_sections.zip"
        return jsonify({
            "filename": fname,
            "mime_type": "application/zip",
            "size_bytes": len(raw_zip),
            "manifest": manifest,
            "data_b64": base64.b64encode(raw_zip).decode("ascii"),
        })

    try:
        raw, fname, mime, check = export_section_crop(
            proj,
            end_start=int(data.get("end_start", 1)),
            end_end=int(data.get("end_end", proj.ends)),
            pick_start=int(data.get("pick_start", 1)),
            pick_end=int(data.get("pick_end", proj.picks)),
            section_name=str(data.get("section_name", "Crop")),
            format_id=format_id,
            verify=True,
        )
    except ValueError as err:
        return jsonify({"error": str(err)}), 422

    return jsonify({
        "filename": fname,
        "mime_type": mime,
        "size_bytes": len(raw),
        "verification": check,
        "data_b64": base64.b64encode(raw).decode("ascii"),
    })
