"""Dotline CAD Flask Server — bridges the desktop UI and Python CV/CAD engines."""

from __future__ import annotations

import base64
import io
import os
import threading
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Any, List, Optional

import cv2
import numpy as np
from flask import Flask, Response, jsonify, request, send_from_directory

from dotline import __version__
from dotline.ai import default_registry
from dotline.core.loom import LoomSpec
from dotline.core.presets import DEFAULT_LOOM_PALETTE, LOOM_PRESETS, PALETTE_PRESETS
from dotline.core.project import DotlineProject
from dotline.engine import (
    analyze_floats,
    bind_long_floats,
    build_loom_project_from_image,
    build_punch_card_project,
    clean_outlines_grid,
    convert_outline_to_silhouette_cuts,
    decode_image_bytes,
    extract_drawing_preview,
    extract_single_line_punch_card,
    extract_submotifs,
    fit_shape_from_stroke,
    generate_dense_jaal,
    rasterize_shape,
    render_cloth_preview,
    resize_grid,
)
from dotline.formats import (
    default_format_registry,
    parse_dotline_project,
    parse_ep_card,
    parse_wif,
)
from dotline.onepx import onepx_bp
from dotline.samples import SAMPLES_CATALOG, get_sample_bytes


UI_DIR = Path(__file__).resolve().parent.parent / "ui"


@dataclass
class UploadBuffer:
    upload_id: str
    filename: str
    raw_bytes: bytes
    rgb: np.ndarray
    width: int
    height: int
    detected_source_kind: str
    original_b64: str


@dataclass
class ProjectSession:
    project: DotlineProject
    undo_stack: List[DotlineProject] = field(default_factory=list)
    redo_stack: List[DotlineProject] = field(default_factory=list)
    pending_jaal_grid: Optional[np.ndarray] = None

    def push_undo(self) -> None:
        self.undo_stack.append(self.project.copy())
        if len(self.undo_stack) > 30:
            self.undo_stack.pop(0)
        self.redo_stack.clear()


class WorkspaceStore:
    """Thread-safe in-memory store for active uploads and projects."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.uploads: Dict[str, UploadBuffer] = {}
        self.sessions: Dict[str, ProjectSession] = {}

    def put_upload(self, buf: UploadBuffer) -> None:
        with self._lock:
            self.uploads[buf.upload_id] = buf
            if len(self.uploads) > 12:
                oldest = next(iter(self.uploads))
                if oldest != buf.upload_id:
                    self.uploads.pop(oldest, None)

    def get_upload(self, upload_id: str) -> UploadBuffer:
        with self._lock:
            if upload_id not in self.uploads:
                raise KeyError("Upload expired or not found. Please re-upload the file.")
            return self.uploads[upload_id]

    def put_session(self, project: DotlineProject) -> ProjectSession:
        with self._lock:
            sess = ProjectSession(project=project)
            self.sessions[project.project_id] = sess
            if len(self.sessions) > 12:
                oldest = next(iter(self.sessions))
                if oldest != project.project_id:
                    self.sessions.pop(oldest, None)
            return sess

    def get_session(self, project_id: str) -> ProjectSession:
        with self._lock:
            if project_id not in self.sessions:
                raise KeyError("Active project not found.")
            return self.sessions[project_id]


def _detect_source_kind(raw_bytes: bytes, rgb: np.ndarray, indexed_grid: Optional[np.ndarray]) -> str:
    if indexed_grid is not None:
        return "cad_grid"
    h, w = rgb.shape[:2]
    small = cv2.resize(rgb, (min(w, 256), min(h, 256)), interpolation=cv2.INTER_NEAREST)
    uniq = len(np.unique(small.reshape(-1, 3), axis=0))
    if uniq <= 16:
        return "cad_grid"
    # Check if mostly white/grey paper sketch vs textured colorful saree photo
    hsv = cv2.cvtColor(small, cv2.COLOR_RGB2HSV)
    high_val_low_sat = np.mean((hsv[:, :, 1] < 40) & (hsv[:, :, 2] > 175))
    if high_val_low_sat > 0.72:
        return "sketch"
    return "saree_photo"


def create_app() -> Flask:
    app = Flask(__name__, static_folder=str(UI_DIR), static_url_path="/static")
    app.config["MAX_CONTENT_LENGTH"] = 64 * 1024 * 1024  # 64 MB upload ceiling
    app.register_blueprint(onepx_bp)
    store = WorkspaceStore()

    @app.errorhandler(KeyError)
    def handle_key_error(err: KeyError):
        return jsonify({"error": str(err)}), 404

    @app.errorhandler(ValueError)
    def handle_value_error(err: ValueError):
        return jsonify({"error": str(err)}), 400

    @app.route("/")
    def index():
        return send_from_directory(str(UI_DIR), "index.html")

    @app.route("/api/health")
    def health():
        from dotline.native import native_available
        return jsonify(
            {
                "status": "ok",
                "version": __version__,
                "native_c_engine": native_available(),
                "presets": LOOM_PRESETS,
                "palettes": PALETTE_PRESETS,
                "default_palette": DEFAULT_LOOM_PALETTE,
                "extractors": default_registry.list_extractors(),
                "formats": default_format_registry.list_formats(),
            }
        )

    @app.route("/api/samples")
    def list_samples():
        items = []
        for item in SAMPLES_CATALOG:
            raw = item["generator"]()
            thumb_b64 = "data:image/png;base64," + base64.b64encode(raw).decode("ascii")
            items.append(
                {
                    "id": item["id"],
                    "name": item["name"],
                    "subtitle": item["subtitle"],
                    "source_kind": item["source_kind"],
                    "style": item["style"],
                    "preset_id": item["preset_id"],
                    "thumb_b64": thumb_b64,
                }
            )
        return jsonify({"samples": items})

    @app.route("/api/new-blank", methods=["POST"])
    def new_blank():
        data = request.get_json(silent=True) or {}
        width = max(16, min(2048, int(data.get("width", 200))))
        height = max(16, min(2048, int(data.get("height", 200))))
        loom = LoomSpec.from_dict(data.get("loom", {}))
        loom.cloth_width_in = round(width / loom.epi, 3)
        grid = np.zeros((height, width), dtype=np.uint8)
        proj = DotlineProject(
            name=str(data.get("name", "Blank Loom Canvas")),
            grid=grid,
            palette=list(DEFAULT_LOOM_PALETTE),
            loom=loom,
            source_kind="cad_grid",
        )
        store.put_session(proj)
        return jsonify({"mode": "studio", "project": proj.to_api_dict()})

    @app.route("/api/upload", methods=["POST"])
    def upload():
        filename = "design.png"
        raw_bytes: bytes | None = None
        preset_override = None

        if "file" in request.files:
            f = request.files["file"]
            filename = f.filename or "uploaded_design.png"
            raw_bytes = f.read()
        else:
            data = request.get_json(silent=True) or {}
            if "sample_id" in data:
                meta, raw_bytes = get_sample_bytes(data["sample_id"])
                filename = f"{meta['id']}.png"
                preset_override = meta.get("preset_id")
            elif "image_b64" in data:
                b64 = data["image_b64"]
                if "," in b64:
                    b64 = b64.split(",", 1)[1]
                raw_bytes = base64.b64decode(b64)
                filename = data.get("filename", "upload.png")

        if not raw_bytes:
            return jsonify({"error": "No image or design file received."}), 400

        ext = Path(filename).suffix.lower()
        stem = Path(filename).stem or "Dotline Design"

        # Direct CAD design-specific format loading
        if ext == ".dotline":
            proj = parse_dotline_project(raw_bytes)
            store.put_session(proj)
            return jsonify({"mode": "studio", "project": proj.to_api_dict()})
        if ext == ".wif":
            proj = parse_wif(raw_bytes, name=stem)
            store.put_session(proj)
            return jsonify({"mode": "studio", "project": proj.to_api_dict()})
        if ext == ".ep":
            proj = parse_ep_card(raw_bytes, name=stem)
            store.put_session(proj)
            return jsonify({"mode": "studio", "project": proj.to_api_dict()})

        rgb, indexed_grid, _ = decode_image_bytes(raw_bytes)
        h, w = rgb.shape[:2]
        detected = _detect_source_kind(raw_bytes, rgb, indexed_grid)
        orig_b64 = "data:image/png;base64," + base64.b64encode(
            cv2.imencode(".png", cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR))[1].tobytes()
        ).decode("ascii")

        upload_id = uuid.uuid4().hex[:12]
        buf = UploadBuffer(
            upload_id=upload_id,
            filename=filename,
            raw_bytes=raw_bytes,
            rgb=rgb,
            width=w,
            height=h,
            detected_source_kind=detected,
            original_b64=orig_b64,
        )
        store.put_upload(buf)

        # Compute initial drawing preview cleanly
        preview = extract_drawing_preview(
            rgb,
            source_kind=detected if detected != "cad_grid" else "sketch",
            detail=0.55,
            cleanliness=0.55,
        )

        return jsonify(
            {
                "mode": "setup",
                "upload_id": upload_id,
                "filename": filename,
                "name": stem,
                "width": w,
                "height": h,
                "detected_source_kind": detected,
                "suggested_preset_id": preset_override or "kanjivaram_body",
                "original_b64": orig_b64,
                "drawing_b64": preview["drawing_b64"],
                "brocade_b64": preview["brocade_b64"],
                "diagnostics": preview["diagnostics"],
            }
        )

    @app.route("/api/extract-preview", methods=["POST"])
    def extract_preview():
        data = request.get_json(force=True)
        buf = store.get_upload(data["upload_id"])
        source_kind = data.get("source_kind", buf.detected_source_kind)
        detail = float(data.get("detail", 0.55))
        cleanliness = float(data.get("cleanliness", 0.55))
        invert = bool(data.get("invert", False))
        auto_polish = bool(data.get("auto_polish", False))
        extractor_id = data.get("extractor_id", "classical_silk")

        loom = LoomSpec.from_dict(data.get("loom", {}))
        proportion_mode = data.get("proportion_mode", "weave_as_seen")
        keep_exact = bool(data.get("keep_exact_cad_dims", source_kind == "cad_grid"))

        if source_kind == "cad_grid" and keep_exact:
            tw, th = buf.width, buf.height
        else:
            tw, th = loom.target_grid_size(
                buf.width,
                buf.height,
                proportion_mode=proportion_mode,
                target_width_px=data.get("target_width_px"),
                target_height_px=data.get("target_height_px"),
            )
        cloth = loom.calculate_cloth(tw, th)

        if source_kind == "cad_grid":
            return jsonify(
                {
                    "drawing_b64": buf.original_b64,
                    "brocade_b64": buf.original_b64,
                    "cloth": cloth.to_dict(),
                    "diagnostics": {"source_kind": "cad_grid"},
                }
            )

        res = extract_drawing_preview(
            buf.rgb,
            source_kind=source_kind,
            detail=detail,
            cleanliness=cleanliness,
            invert=invert,
            auto_polish=auto_polish,
            extractor_id=extractor_id,
        )
        return jsonify(
            {
                "drawing_b64": res["drawing_b64"],
                "brocade_b64": res["brocade_b64"],
                "cloth": cloth.to_dict(),
                "diagnostics": res["diagnostics"],
            }
        )

    @app.route("/api/convert", methods=["POST"])
    def convert_to_loom():
        data = request.get_json(force=True)
        buf = store.get_upload(data["upload_id"])
        loom = LoomSpec.from_dict(data.get("loom", {}))
        name = str(data.get("name") or Path(buf.filename).stem or "Dotline Design")

        project = build_loom_project_from_image(
            raw_bytes=buf.raw_bytes,
            name=name,
            loom=loom,
            source_kind=data.get("source_kind", buf.detected_source_kind),
            style=data.get("style", "brocade_solid"),
            num_colors=int(data.get("num_colors", 2)),
            detail=float(data.get("detail", 0.55)),
            cleanliness=float(data.get("cleanliness", 0.55)),
            invert=bool(data.get("invert", False)),
            auto_polish=bool(data.get("auto_polish", False)),
            proportion_mode=data.get("proportion_mode", "weave_as_seen"),
            resize_method=data.get("resize_method", "weave_ready"),
            keep_exact_cad_dims=bool(data.get("keep_exact_cad_dims", False)),
            extractor_id=data.get("extractor_id", "classical_silk"),
        )
        store.put_session(project)
        return jsonify({"project": project.to_api_dict()})

    def _resolve_punch_card_params(data: Dict[str, Any]):
        if "upload_id" in data and data["upload_id"]:
            buf = store.get_upload(data["upload_id"])
            src_rgb = buf.rgb
            src_w, src_h = buf.width, buf.height
            default_name = Path(buf.filename).stem
        elif "project_id" in data and data["project_id"]:
            sess = store.get_session(data["project_id"])
            src_rgb = sess.project.to_rgb_array()
            src_w, src_h = sess.project.width, sess.project.height
            default_name = sess.project.name
        else:
            raise ValueError("Provide upload_id or project_id.")

        loom = LoomSpec.from_dict(data.get("loom", {}))
        fit_hooks = data.get("fit_hooks")
        match_cloth = bool(data.get("match_cloth_shape", False))

        if fit_hooks and int(fit_hooks) > 0:
            tw = max(16, min(4096, int(fit_hooks)))
        elif data.get("target_width"):
            tw = max(16, min(4096, int(data["target_width"])))
        else:
            tw = src_w

        if data.get("target_height"):
            th = max(16, min(4096, int(data["target_height"])))
        elif match_cloth:
            th = max(16, min(4096, int(round(tw * (src_h / max(1, src_w)) * (loom.ppi / loom.epi)))))
        else:
            th = max(16, min(4096, int(round(tw * (src_h / max(1, src_w))))))

        return src_rgb, default_name, loom, tw, th

    @app.route("/api/punch-card/preview", methods=["POST"])
    def punch_card_preview():
        data = request.get_json(force=True)
        src_rgb, _, loom, tw, th = _resolve_punch_card_params(data)
        grid, diag = extract_single_line_punch_card(
            image_rgb=src_rgb,
            target_width=tw,
            target_height=th,
            dot_mode=str(data.get("dot_mode", "dotted_2")),
            clarity=float(data.get("clarity", 0.62)),
            cleanliness=float(data.get("cleanliness", 0.55)),
            reduce_hatching=bool(data.get("reduce_hatching", False)),
            invert=bool(data.get("invert", False)),
            auto_shape_fit=bool(data.get("auto_shape_fit", True)),
            max_gap_px=int(data.get("max_gap_px", 8)),
            shape_fit_strength=float(data.get("shape_fit_strength", 0.65)),
            mirror_axis=str(data.get("mirror_axis", "none")),
            fill_closed_motifs=bool(data.get("fill_closed_motifs", False)),
            polish_dotted=bool(data.get("polish_dotted", False)),
            dot_smooth_strength=float(data.get("dot_smooth_strength", 0.45)),
            strip_l_corners=bool(data.get("strip_l_corners", True)),
            dot_connectivity=int(data.get("dot_connectivity", 8)),
        )
        cloth = loom.calculate_cloth(tw, th)
        return jsonify(
            {
                "width": tw,
                "height": th,
                "grid_b64": base64.b64encode(grid.tobytes()).decode("ascii"),
                "diagnostics": diag,
                "cloth": cloth.to_dict(),
            }
        )

    @app.route("/api/punch-card/convert", methods=["POST"])
    def punch_card_convert():
        data = request.get_json(force=True)
        src_rgb, default_name, loom, tw, th = _resolve_punch_card_params(data)
        project, diag = build_punch_card_project(
            image_rgb=src_rgb,
            name=str(data.get("name") or f"{default_name}_punchcard"),
            loom=loom,
            target_width=tw,
            target_height=th,
            dot_mode=str(data.get("dot_mode", "dotted_2")),
            clarity=float(data.get("clarity", 0.62)),
            cleanliness=float(data.get("cleanliness", 0.55)),
            reduce_hatching=bool(data.get("reduce_hatching", False)),
            invert=bool(data.get("invert", False)),
            ink_color=str(data.get("ink_color", "#111315")),
            auto_shape_fit=bool(data.get("auto_shape_fit", True)),
            max_gap_px=int(data.get("max_gap_px", 8)),
            shape_fit_strength=float(data.get("shape_fit_strength", 0.65)),
            mirror_axis=str(data.get("mirror_axis", "none")),
            fill_closed_motifs=bool(data.get("fill_closed_motifs", False)),
            polish_dotted=bool(data.get("polish_dotted", False)),
            dot_smooth_strength=float(data.get("dot_smooth_strength", 0.45)),
            strip_l_corners=bool(data.get("strip_l_corners", True)),
            dot_connectivity=int(data.get("dot_connectivity", 8)),
        )
        store.put_session(project)
        return jsonify({"project": project.to_api_dict(), "diagnostics": diag})

    @app.route("/api/project/<project_id>/sync", methods=["POST"])
    def sync_project(project_id: str):
        sess = store.get_session(project_id)
        data = request.get_json(force=True)
        push_history = bool(data.get("push_undo", True))
        if push_history:
            sess.push_undo()

        proj = sess.project
        if "grid_b64" in data:
            raw = base64.b64decode(data["grid_b64"])
            w = int(data.get("width", proj.width))
            h = int(data.get("height", proj.height))
            arr = np.frombuffer(raw, dtype=np.uint8)
            if arr.size != w * h:
                return jsonify({"error": f"Grid buffer size mismatch ({arr.size} != {w*h})."}), 400
            proj.grid = arr.reshape((h, w)).copy()

        if "palette" in data and isinstance(data["palette"], list):
            proj.palette = [str(c) for c in data["palette"][:256]]
        if "locked_indices" in data:
            proj.locked_indices = [int(i) for i in data["locked_indices"]]
        if "loom" in data:
            proj.loom = LoomSpec.from_dict(data["loom"])
        if "name" in data:
            proj.name = str(data["name"])

        return jsonify({"project": proj.to_api_dict(include_grid_b64=False)})

    @app.route("/api/project/<project_id>/undo", methods=["POST"])
    def undo_project(project_id: str):
        sess = store.get_session(project_id)
        if not sess.undo_stack:
            return jsonify({"project": sess.project.to_api_dict(), "can_undo": False, "can_redo": bool(sess.redo_stack)})
        sess.redo_stack.append(sess.project.copy())
        sess.project = sess.undo_stack.pop()
        return jsonify({"project": sess.project.to_api_dict(), "can_undo": bool(sess.undo_stack), "can_redo": True})

    @app.route("/api/project/<project_id>/redo", methods=["POST"])
    def redo_project(project_id: str):
        sess = store.get_session(project_id)
        if not sess.redo_stack:
            return jsonify({"project": sess.project.to_api_dict(), "can_undo": bool(sess.undo_stack), "can_redo": False})
        sess.undo_stack.append(sess.project.copy())
        sess.project = sess.redo_stack.pop()
        return jsonify({"project": sess.project.to_api_dict(), "can_undo": True, "can_redo": bool(sess.redo_stack)})

    @app.route("/api/project/<project_id>/snap-shape", methods=["POST"])
    def snap_shape(project_id: str):
        _ = store.get_session(project_id)
        data = request.get_json(force=True)
        pts = [(int(p[0]), int(p[1])) for p in data.get("points", [])]
        shift_lock = bool(data.get("shift_lock", False))
        spec = fit_shape_from_stroke(pts, shift_lock=shift_lock)
        pixels = rasterize_shape(spec)
        return jsonify({"spec": spec, "pixels": pixels})

    @app.route("/api/project/<project_id>/optimize/clean-lines", methods=["POST"])
    def optimize_clean_lines(project_id: str):
        sess = store.get_session(project_id)
        data = request.get_json(silent=True) or {}
        sess.push_undo()
        cleaned, info = clean_outlines_grid(
            sess.project.grid,
            palette=sess.project.palette,
            target_index=int(data.get("target_index", 1)),
            thin_to_1px=bool(data.get("thin_to_1px", True)),
            strip_faint=bool(data.get("strip_faint", True)),
            heal_gaps=bool(data.get("heal_gaps", False)),
            min_speck_size=int(data.get("min_speck_size", 2)),
            prune_spurs=int(data.get("prune_spurs", 2)),
        )
        sess.project.grid = cleaned
        return jsonify({"project": sess.project.to_api_dict(), "report": info})

    @app.route("/api/project/<project_id>/optimize/despeckle", methods=["POST"])
    def optimize_despeckle(project_id: str):
        sess = store.get_session(project_id)
        data = request.get_json(silent=True) or {}
        sess.push_undo()
        cleaned, info = clean_outlines_grid(
            sess.project.grid,
            palette=sess.project.palette,
            thin_to_1px=False,
            strip_faint=False,
            heal_gaps=False,
            min_speck_size=int(data.get("min_speck_size", 4)),
        )
        sess.project.grid = cleaned
        return jsonify({"project": sess.project.to_api_dict(), "report": info})

    @app.route("/api/project/<project_id>/optimize/silhouette-cuts", methods=["POST"])
    def optimize_silhouette_cuts(project_id: str):
        sess = store.get_session(project_id)
        data = request.get_json(silent=True) or {}
        sess.push_undo()
        fill_idx = max(1, int(data.get("fill_index", 1)))
        cut_width = max(1, min(3, int(data.get("cut_width", 1))))
        sess.project.grid = convert_outline_to_silhouette_cuts(
            sess.project.grid > 0,
            fill_val=fill_idx,
            cut_width=cut_width,
        )
        return jsonify({"project": sess.project.to_api_dict()})

    @app.route("/api/project/<project_id>/optimize/resize", methods=["POST"])
    def optimize_resize(project_id: str):
        sess = store.get_session(project_id)
        data = request.get_json(force=True)
        sess.push_undo()
        proj = sess.project
        if "loom" in data:
            proj.loom = LoomSpec.from_dict(data["loom"])
        new_w = max(8, min(4096, int(data.get("width", proj.width))))
        new_h = max(8, min(4096, int(data.get("height", proj.height))))
        method = str(data.get("method", "weave_ready"))
        proj.grid = resize_grid(proj.grid, new_w, new_h, method=method)
        proj.loom.cloth_width_in = round(new_w / proj.loom.epi, 3)
        return jsonify({"project": proj.to_api_dict()})

    @app.route("/api/project/<project_id>/optimize/analyze-floats", methods=["POST"])
    def opt_analyze_floats(project_id: str):
        sess = store.get_session(project_id)
        data = request.get_json(silent=True) or {}
        max_float = max(2, int(data.get("max_float", 10)))
        res = analyze_floats(sess.project.grid, max_float=max_float)
        mask_b64 = base64.b64encode(res["risk_mask"].astype(np.uint8).tobytes()).decode("ascii")
        return jsonify(
            {
                "max_weft_float": res["max_weft_float"],
                "max_warp_float": res["max_warp_float"],
                "limit": res["limit"],
                "risk_pixels": res["risk_pixels"],
                "risk_pct": res["risk_pct"],
                "risk_mask_b64": mask_b64,
            }
        )

    @app.route("/api/project/<project_id>/optimize/bind-floats", methods=["POST"])
    def opt_bind_floats(project_id: str):
        sess = store.get_session(project_id)
        data = request.get_json(silent=True) or {}
        sess.push_undo()
        bound, info = bind_long_floats(
            sess.project.grid,
            max_float=max(3, int(data.get("max_float", 10))),
            weave_type=str(data.get("weave_type", "satin_8")),
            margin=max(1, int(data.get("margin", 2))),
            bind_ground=bool(data.get("bind_ground", False)),
        )
        sess.project.grid = bound
        return jsonify({"project": sess.project.to_api_dict(), "report": info})

    @app.route("/api/project/<project_id>/optimize/merge-color", methods=["POST"])
    def opt_merge_color(project_id: str):
        sess = store.get_session(project_id)
        data = request.get_json(force=True)
        src_idx = int(data["from_index"])
        dst_idx = int(data["to_index"])
        if src_idx != dst_idx:
            sess.push_undo()
            sess.project.grid[sess.project.grid == src_idx] = np.uint8(dst_idx)
        return jsonify({"project": sess.project.to_api_dict()})

    @app.route("/api/project/<project_id>/optimize/transform", methods=["POST"])
    def opt_transform(project_id: str):
        sess = store.get_session(project_id)
        data = request.get_json(force=True)
        op = data["op"]
        sess.push_undo()
        g = sess.project.grid
        if op == "flip_h":
            g = np.fliplr(g)
        elif op == "flip_v":
            g = np.flipud(g)
        elif op == "rot90":
            g = np.rot90(g, -1)
        elif op == "rot270":
            g = np.rot90(g, 1)
        elif op == "mirror_h":
            g = np.concatenate([g, np.fliplr(g)], axis=1)
        elif op == "mirror_v":
            g = np.concatenate([g, np.flipud(g)], axis=0)
        elif op == "crop":
            x0 = max(0, int(data["x0"]))
            y0 = max(0, int(data["y0"]))
            x1 = min(g.shape[1], int(data["x1"]))
            y1 = min(g.shape[0], int(data["y1"]))
            if x1 > x0 and y1 > y0:
                g = g[y0:y1, x0:x1]
        elif op == "invert_fg":
            g = np.where(g == 0, np.uint8(1), np.uint8(0))
        sess.project.grid = np.ascontiguousarray(g, dtype=np.uint8)
        sess.project.loom.cloth_width_in = round(sess.project.width / sess.project.loom.epi, 3)
        return jsonify({"project": sess.project.to_api_dict()})

    @app.route("/api/project/<project_id>/jaal/motifs", methods=["POST"])
    def jaal_motifs(project_id: str):
        sess = store.get_session(project_id)
        data = request.get_json(silent=True) or {}
        motifs = extract_submotifs(
            sess.project.grid,
            palette=sess.project.palette,
            join_px=int(data.get("join_px", 0)),
            smallest_px=int(data.get("smallest_px", 12)),
        )
        return jsonify(
            {
                "motifs": [
                    {
                        "motif_id": m.motif_id,
                        "area": m.area,
                        "width": m.width,
                        "height": m.height,
                        "preview_b64": m.preview_b64,
                    }
                    for m in motifs
                ]
            }
        )

    @app.route("/api/project/<project_id>/jaal/preview", methods=["POST"])
    def jaal_preview(project_id: str):
        sess = store.get_session(project_id)
        data = request.get_json(silent=True) or {}
        res = generate_dense_jaal(
            sess.project.grid,
            palette=sess.project.palette,
            selected_indices=data.get("selected_indices"),
            min_gap_px=int(data.get("min_gap_px", 4)),
            target_fill_pct=float(data.get("target_fill_pct", 45.0)),
            rotation_mode=str(data.get("rotation_mode", "any")),
            allow_mirror=bool(data.get("allow_mirror", True)),
            tile_wrap=bool(data.get("tile_wrap", True)),
            join_px=int(data.get("join_px", 0)),
            smallest_px=int(data.get("smallest_px", 12)),
            seed=int(data.get("seed", 42)),
        )
        sess.pending_jaal_grid = res["grid"]
        return jsonify(
            {
                "grid_b64": base64.b64encode(res["grid"].tobytes()).decode("ascii"),
                "new_copies_mask_b64": base64.b64encode(res["new_copies_mask"].astype(np.uint8).tobytes()).decode("ascii"),
                "copies_placed": res["copies_placed"],
                "free_ground_before_pct": res["free_ground_before_pct"],
                "free_ground_after_pct": res["free_ground_after_pct"],
                "elapsed_ms": res["elapsed_ms"],
            }
        )

    @app.route("/api/project/<project_id>/jaal/apply", methods=["POST"])
    def jaal_apply(project_id: str):
        sess = store.get_session(project_id)
        if sess.pending_jaal_grid is not None:
            sess.push_undo()
            sess.project.grid = sess.pending_jaal_grid.copy()
            sess.pending_jaal_grid = None
        return jsonify({"project": sess.project.to_api_dict()})

    @app.route("/api/project/<project_id>/cloth-preview", methods=["POST"])
    def cloth_preview(project_id: str):
        sess = store.get_session(project_id)
        data = request.get_json(silent=True) or {}
        img = render_cloth_preview(
            sess.project,
            true_density=bool(data.get("true_density", True)),
            weave_texture=bool(data.get("weave_texture", True)),
            max_output_dim=1400,
        )
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return jsonify(
            {"preview_b64": "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")}
        )

    @app.route("/api/project/<project_id>/export", methods=["POST"])
    def export_file(project_id: str):
        sess = store.get_session(project_id)
        data = request.get_json(force=True)
        format_id = str(data.get("format_id", "bmp_8bit"))
        options = data.get("options", {})
        raw, filename, mime = default_format_registry.export(sess.project, format_id, **options)

        if data.get("as_json", True):
            return jsonify(
                {
                    "filename": filename,
                    "mime_type": mime,
                    "size_bytes": len(raw),
                    "data_b64": base64.b64encode(raw).decode("ascii"),
                }
            )
        return Response(
            raw,
            mimetype=mime,
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    return app
