"""Compile script & Python ctypes wrapper builder for DotLine Native C11 Engine (`dl_core`)."""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
from pathlib import Path
from typing import Optional

NATIVE_DIR = Path(__file__).resolve().parent
C_SOURCE = NATIVE_DIR / "dl_core.c"


def shared_lib_path() -> Path:
    sys_name = platform.system().lower()
    if sys_name == "darwin":
        return NATIVE_DIR / "dl_core.dylib"
    if sys_name == "windows":
        return NATIVE_DIR / "dl_core.dll"
    return NATIVE_DIR / "dl_core.so"


def compile_native_core(force: bool = False) -> Optional[Path]:
    """Compile `dl_core.c` via clang/gcc `-O3` if missing or stale. Returns library path or None."""
    out_lib = shared_lib_path()
    if not force and out_lib.exists() and out_lib.stat().st_mtime >= C_SOURCE.stat().st_mtime:
        return out_lib

    if platform.system().lower() == "windows":
        compiler = os.environ.get("CC") or shutil.which("cl")
        if compiler:
            cmd = [
                compiler,
                "/nologo",
                "/O2",
                "/LD",
                "/std:c11",
                str(C_SOURCE),
                f"/Fe:{out_lib}",
            ]
        else:
            compiler = shutil.which("clang") or shutil.which("gcc")
            if compiler is None:
                return out_lib if out_lib.exists() else None
            cmd = [
                compiler,
                "-O3",
                "-std=c11",
                "-Wall",
                "-Wextra",
                "-shared",
                str(C_SOURCE),
                "-o",
                str(out_lib),
            ]
    else:
        compiler = os.environ.get("CC") or shutil.which("clang") or shutil.which("gcc")
        if compiler is None:
            return out_lib if out_lib.exists() else None
        cmd = [
            compiler,
            "-O3",
            "-std=c11",
            "-Wall",
            "-Wextra",
            "-fPIC",
            "-shared",
            str(C_SOURCE),
            "-o",
            str(out_lib),
        ]
    try:
        subprocess.run(cmd, check=True, capture_output=True, text=True)
        return out_lib
    except Exception:
        return out_lib if out_lib.exists() else None


if __name__ == "__main__":
    p = compile_native_core(force=True)
    print(f"Built DotLine Native C Engine: {p}")
