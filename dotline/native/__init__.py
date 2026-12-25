"""Python ctypes bindings for DotLine Native C11 CAD Core Engine (`dl_core`)."""

from __future__ import annotations

import ctypes
from typing import Any, Dict, Optional, Tuple

import numpy as np

from dotline.native.build_native import compile_native_core

_LIB: Optional[ctypes.CDLL] = None
_LOAD_ATTEMPTED = False


def get_native_lib() -> Optional[ctypes.CDLL]:
    """Load (compiling if needed) the native `dl_core` shared library cleanly."""
    global _LIB, _LOAD_ATTEMPTED
    if _LIB is not None:
        return _LIB
    if _LOAD_ATTEMPTED:
        return None
    _LOAD_ATTEMPTED = True

    lib_path = compile_native_core(force=False)
    if lib_path is None or not lib_path.exists():
        return None
    try:
        lib = ctypes.CDLL(str(lib_path))
        u8_ptr = ctypes.POINTER(ctypes.c_uint8)
        i32_ptr = ctypes.POINTER(ctypes.c_int32)
        f64_ptr = ctypes.POINTER(ctypes.c_double)

        lib.dl_version.argtypes = []
        lib.dl_version.restype = ctypes.c_int

        lib.dl_zhang_suen_thin.argtypes = [u8_ptr, u8_ptr, ctypes.c_int, ctypes.c_int, ctypes.c_int]
        lib.dl_zhang_suen_thin.restype = ctypes.c_int

        lib.dl_enforce_strict_1px.argtypes = [u8_ptr, ctypes.c_int, ctypes.c_int, ctypes.c_int]
        lib.dl_enforce_strict_1px.restype = ctypes.c_int

        lib.dl_symmetric_thick_n.argtypes = [u8_ptr, u8_ptr, ctypes.c_int, ctypes.c_int, ctypes.c_int]
        lib.dl_symmetric_thick_n.restype = ctypes.c_int

        lib.dl_analyze_hooks.argtypes = [u8_ptr, ctypes.c_int, ctypes.c_int, i32_ptr, u8_ptr, f64_ptr]
        lib.dl_analyze_hooks.restype = ctypes.c_int

        lib.dl_pack_1bit.argtypes = [u8_ptr, u8_ptr, ctypes.c_int, ctypes.c_int]
        lib.dl_pack_1bit.restype = ctypes.c_int

        lib.dl_unpack_1bit.argtypes = [u8_ptr, u8_ptr, ctypes.c_int, ctypes.c_int]
        lib.dl_unpack_1bit.restype = ctypes.c_int

        if lib.dl_version() == 1:
            _LIB = lib
            return _LIB
    except Exception:
        return None
    return None


def native_available() -> bool:
    return get_native_lib() is not None


def native_zhang_suen_thin(mask: np.ndarray, max_iters: int = 120) -> Optional[np.ndarray]:
    lib = get_native_lib()
    if lib is None:
        return None
    src = np.ascontiguousarray(mask > 0, dtype=np.uint8)
    h, w = src.shape
    dst = np.empty((h, w), dtype=np.uint8)
    rc = lib.dl_zhang_suen_thin(
        src.ctypes.data_as(ctypes.POINTER(ctypes.c_uint8)),
        dst.ctypes.data_as(ctypes.POINTER(ctypes.c_uint8)),
        int(w),
        int(h),
        int(max_iters),
    )
    if rc != 0:
        return None
    return dst > 0


def native_enforce_strict_1px(mask: np.ndarray, connectivity: int = 8) -> Optional[np.ndarray]:
    lib = get_native_lib()
    if lib is None:
        return None
    buf = np.ascontiguousarray(np.where(mask > 0, np.uint8(1), np.uint8(0)))
    h, w = buf.shape
    rc = lib.dl_enforce_strict_1px(
        buf.ctypes.data_as(ctypes.POINTER(ctypes.c_uint8)),
        int(w),
        int(h),
        int(connectivity),
    )
    if rc != 0:
        return None
    return buf > 0


def native_symmetric_thick_n(skel: np.ndarray, line_width: int = 1) -> Optional[np.ndarray]:
    lib = get_native_lib()
    if lib is None:
        return None
    src = np.ascontiguousarray(np.where(skel > 0, np.uint8(1), np.uint8(0)))
    h, w = src.shape
    out = np.empty((h, w), dtype=np.uint8)
    rc = lib.dl_symmetric_thick_n(
        src.ctypes.data_as(ctypes.POINTER(ctypes.c_uint8)),
        out.ctypes.data_as(ctypes.POINTER(ctypes.c_uint8)),
        int(w),
        int(h),
        int(line_width),
    )
    if rc != 0:
        return None
    return out > 0


def native_analyze_hooks(grid: np.ndarray) -> Optional[Dict[str, Any]]:
    lib = get_native_lib()
    if lib is None:
        return None
    src = np.ascontiguousarray(np.where(grid > 0, np.uint8(1), np.uint8(0)))
    h, w = src.shape
    col_map = np.zeros(w, dtype=np.int32)
    col_flags = np.zeros(w, dtype=np.uint8)
    stats = np.zeros(10, dtype=np.float64)
    rc = lib.dl_analyze_hooks(
        src.ctypes.data_as(ctypes.POINTER(ctypes.c_uint8)),
        int(w),
        int(h),
        col_map.ctypes.data_as(ctypes.POINTER(ctypes.c_int32)),
        col_flags.ctypes.data_as(ctypes.POINTER(ctypes.c_uint8)),
        stats.ctypes.data_as(ctypes.POINTER(ctypes.c_double)),
    )
    if rc != 0:
        return None
    return {
        "total_ends": int(stats[0]),
        "active_columns": int(stats[1]),
        "dead_columns": int(stats[2]),
        "unique_lift_columns": int(stats[3]),
        "duplicate_savings": int(stats[4]),
        "mirror_pairs": int(stats[5]),
        "symmetry_ratio": round(float(stats[6]), 4),
        "max_warp_float": int(stats[7]),
        "max_weft_float": int(stats[8]),
        "mirror_fold_hooks_needed": int(stats[9]),
        "col_hook_map": col_map,
        "col_flags": col_flags,
    }


def native_pack_1bit(grid: np.ndarray) -> Tuple[bytes, int, int]:
    lib = get_native_lib()
    src = np.ascontiguousarray(np.where(grid > 0, np.uint8(1), np.uint8(0)))
    h, w = src.shape
    if lib is not None:
        row_bytes = (w + 7) >> 3
        packed = np.empty((h, row_bytes), dtype=np.uint8)
        rc = lib.dl_pack_1bit(
            src.ctypes.data_as(ctypes.POINTER(ctypes.c_uint8)),
            packed.ctypes.data_as(ctypes.POINTER(ctypes.c_uint8)),
            int(w),
            int(h),
        )
        if rc == 0:
            return packed.tobytes(), w, h
    return np.packbits(src, axis=1, bitorder="big").tobytes(), w, h


def native_unpack_1bit(raw: bytes, w: int, h: int) -> np.ndarray:
    lib = get_native_lib()
    row_bytes = (w + 7) >> 3
    arr = np.frombuffer(raw, dtype=np.uint8)
    if arr.size < row_bytes * h:
        raise ValueError("1-bit packed buffer size mismatch.")
    if lib is not None:
        out = np.empty((h, w), dtype=np.uint8)
        buf = np.ascontiguousarray(arr[: row_bytes * h])
        rc = lib.dl_unpack_1bit(
            buf.ctypes.data_as(ctypes.POINTER(ctypes.c_uint8)),
            out.ctypes.data_as(ctypes.POINTER(ctypes.c_uint8)),
            int(w),
            int(h),
        )
        if rc == 0:
            return out
    bits = np.unpackbits(arr[: row_bytes * h].reshape((h, row_bytes)), axis=1, bitorder="big")
    return bits[:, :w].astype(np.uint8)
