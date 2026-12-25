"""Jacquard Hook Optimizer & Harness Tie Analyzer (powered by native C dl_core)."""

from __future__ import annotations

import csv
import io
import math
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from dotline.native import native_analyze_hooks, native_available
from dotline.onepx.calibration import apply_mirror_symmetry, check_calibration_rules
from dotline.onepx.models import OnePxCalibration

STANDARD_LOOM_HOOKS: Tuple[int, ...] = (400, 600, 800, 960, 1200, 1344, 1408, 1600, 2400, 2688, 3200, 4800, 5376, 6144)


def _python_analyze_hooks(grid: np.ndarray) -> Dict[str, Any]:
    """Exact Python fallback for warp-column hook analysis if native C library is unavailable."""
    src = (np.asarray(grid) > 0).astype(np.uint8)
    h, w = src.shape
    col_sums = src.sum(axis=0)
    dead_cols = int(np.count_nonzero(col_sums == 0))
    active_cols = w - dead_cols

    seen: Dict[bytes, int] = {}
    col_map = np.zeros(w, dtype=np.int32)
    col_flags = np.zeros(w, dtype=np.uint8)
    unique_active = 0
    dup_savings = 0
    for x in range(w):
        if col_sums[x] == 0:
            col_flags[x] |= 1
            col_map[x] = 0
            continue
        key = src[:, x].tobytes()
        if key in seen:
            col_map[x] = seen[key]
            dup_savings += 1
            col_flags[x] |= 4
        else:
            unique_active += 1
            seen[key] = unique_active
            col_map[x] = unique_active

    half = w // 2
    mirror_pairs = 0
    for x in range(half):
        rx = w - 1 - x
        if np.array_equal(src[:, x], src[:, rx]):
            mirror_pairs += 1
            col_flags[x] |= 2
            col_flags[rx] |= 2

    sym_ratio = (mirror_pairs / half) if half > 0 else 0.0
    fold_hooks = min(unique_active, (w + 1) // 2) if (sym_ratio >= 0.90 and active_cols > 0) else unique_active

    # Quick run-length max warp & weft float scan
    max_warp = 0
    for x in range(w):
        cur = 0
        for v in src[:, x]:
            cur = cur + 1 if v else 0
            if cur > max_warp:
                max_warp = cur
    max_weft = 0
    for y in range(h):
        cur = 0
        for v in src[y, :]:
            cur = cur + 1 if v else 0
            if cur > max_weft:
                max_weft = cur

    return {
        "total_ends": w,
        "active_columns": active_cols,
        "dead_columns": dead_cols,
        "unique_lift_columns": unique_active,
        "duplicate_savings": dup_savings,
        "mirror_pairs": mirror_pairs,
        "symmetry_ratio": round(float(sym_ratio), 4),
        "max_warp_float": int(max_warp),
        "max_weft_float": int(max_weft),
        "mirror_fold_hooks_needed": int(fold_hooks),
        "col_hook_map": col_map,
        "col_flags": col_flags,
    }


def analyze_hook_optimization(grid: np.ndarray, calibration: OnePxCalibration) -> Dict[str, Any]:
    """Compute complete Jacquard hook efficiency, mirror/duplicate savings, cast-out counts & recommendations."""
    raw = native_analyze_hooks(grid) if native_available() else None
    if raw is None:
        raw = _python_analyze_hooks(grid)

    w = int(raw["total_ends"])
    machine_hooks = int(calibration.total_hooks)
    unique_needed = int(raw["unique_lift_columns"])
    active_cols = int(raw["active_columns"])
    dead_cols = int(raw["dead_columns"])
    dup_savings = int(raw["duplicate_savings"])
    fold_hooks = int(raw["mirror_fold_hooks_needed"])

    rec_machine = next((h for h in STANDARD_LOOM_HOOKS if h >= max(1, unique_needed)), STANDARD_LOOM_HOOKS[-1])
    rec_full = next((h for h in STANDARD_LOOM_HOOKS if h >= max(1, w)), STANDARD_LOOM_HOOKS[-1])
    cal_rules = check_calibration_rules(calibration)

    harness_tie_mode = "Pointed / Mirror Tie" if raw["symmetry_ratio"] >= 0.90 else (
        "Grouped Shared-Lift Tie" if dup_savings > 0 else "Straight Single-End Tie"
    )
    eff_pct = round((unique_needed / max(1, machine_hooks)) * 100.0, 1)
    can_fit_half_loom = (raw["symmetry_ratio"] >= 0.90) and ((w + 1) // 2 <= machine_hooks)

    recommendations: List[str] = []
    if dead_cols > 0:
        recommendations.append(
            f"{dead_cols} ground-only (dead) columns carry zero lift — cast them out to save {dead_cols} hooks."
        )
    if dup_savings > 0:
        recommendations.append(
            f"{dup_savings} warp ends share identical lift patterns — tie them to shared hooks to reduce hooks from {active_cols} down to {unique_needed}."
        )
    if raw["symmetry_ratio"] >= 0.85:
        recommendations.append(
            f"Design is {raw['symmetry_ratio'] * 100:.1f}% left-right symmetric — a Pointed Harness Tie uses only ~{fold_hooks} hooks."
        )
    if w > machine_hooks and unique_needed <= machine_hooks:
        recommendations.append(
            f"Design width ({w} ends) exceeds {machine_hooks} hooks, but via shared/cast-out hook mapping it fits inside {unique_needed} hooks."
        )
    elif w <= machine_hooks and not cal_rules.get("divides_evenly", True):
        sug = cal_rules.get("nearest_valid_ends") or []
        if sug:
            recommendations.append(
                f"{w} ends leave unused hooks on a {machine_hooks}-hook loom. Nearest exact repeat widths: {', '.join(map(str, sug))} ends."
            )
    if raw["max_warp_float"] > 8 or raw["max_weft_float"] > 8:
        recommendations.append(
            f"Long thread float detected (Warp {raw['max_warp_float']} / Weft {raw['max_weft_float']} picks) — consider binding or multi-pick satin."
        )
    if not recommendations:
        recommendations.append("Clean straight-tie hook balance with zero wasted hooks.")

    return {
        "native_engine": native_available(),
        "total_ends": w,
        "machine_hooks": machine_hooks,
        "active_columns": active_cols,
        "dead_columns": dead_cols,
        "unique_hooks_needed": unique_needed,
        "duplicate_tie_savings": dup_savings,
        "mirror_pairs": int(raw["mirror_pairs"]),
        "symmetry_ratio": float(raw["symmetry_ratio"]),
        "mirror_fold_hooks_needed": fold_hooks,
        "recommended_machine_hooks": rec_machine,
        "recommended_full_loom_hooks": rec_full,
        "harness_efficiency_pct": eff_pct,
        "harness_tie_mode": harness_tie_mode,
        "can_fit_half_loom": can_fit_half_loom,
        "max_warp_float": int(raw["max_warp_float"]),
        "max_weft_float": int(raw["max_weft_float"]),
        "recommendations": recommendations,
        "col_hook_map": raw["col_hook_map"].tolist(),
        "col_flags": raw["col_flags"].tolist(),
    }


def build_harness_tie_csv(grid: np.ndarray, calibration: OnePxCalibration) -> bytes:
    """Generate actionable Harness Tie / Cast-Out Draft CSV mapping End -> Assigned Hook #."""
    rep = analyze_hook_optimization(grid, calibration)
    col_map = rep["col_hook_map"]
    col_flags = rep["col_flags"]
    hval_offset = int(calibration.hook_start) - 1 + int(calibration.selvedge_offset)

    sbuf = io.StringIO()
    wr = csv.writer(sbuf)
    wr.writerow(["End", "Assigned_Hook", "Raw_Tie_Class", "Symmetry_Mirror"])
    for idx, (hk, flg) in enumerate(zip(col_map, col_flags)):
        end_num = idx + 1
        if hk == 0:
            cls = "Dead / Cast-Out Ground"
            assigned = 0
        elif flg & 4:
            cls = "Shared-Lift Duplicate"
            assigned = int(hk) + hval_offset
        else:
            cls = "Unique Master Hook"
            assigned = int(hk) + hval_offset
        sym = "Mirror-Pair" if (flg & 2) else "Unique"
        wr.writerow([end_num, assigned, cls, sym])
    return sbuf.getvalue().encode("utf-8")


def apply_hook_tie_optimization(
    grid: np.ndarray,
    calibration: OnePxCalibration,
    mode: str = "trim_dead_margins",
) -> Tuple[np.ndarray, Dict[str, Any]]:
    """Apply an automated hook optimization action onto `grid` cleanly."""
    src = np.where(np.asarray(grid) > 0, np.uint8(1), np.uint8(0))
    before = analyze_hook_optimization(src, calibration)

    if mode == "mirror_symmetry":
        out = apply_mirror_symmetry(src, mirror_mode="h")
    elif mode == "trim_dead_margins":
        col_active = np.any(src > 0, axis=0)
        xs = np.nonzero(col_active)[0]
        if xs.size == 0:
            return src.copy(), {"changed": False, "before": before, "after": before}
        x0, x1 = int(xs[0]), int(xs[-1]) + 1
        out = src[:, x0:x1].copy()
    else:
        out = src.copy()

    out_cal = OnePxCalibration.from_dict({**calibration.to_dict(), "target_ends": int(out.shape[1]), "target_picks": int(out.shape[0])})
    after = analyze_hook_optimization(out, out_cal)
    return out, {
        "changed": not np.array_equal(src, out),
        "mode": mode,
        "ends_before": int(src.shape[1]),
        "ends_after": int(out.shape[1]),
        "before": {k: v for k, v in before.items() if k not in ("col_hook_map", "col_flags")},
        "after": {k: v for k, v in after.items() if k not in ("col_hook_map", "col_flags")},
    }
