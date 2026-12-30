# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for building standalone Windows Dotline.exe."""

from pathlib import Path
from PyInstaller.utils.hooks import collect_submodules

ROOT = Path(SPECPATH).resolve().parent
NATIVE_DLL = ROOT / "dotline" / "native" / "dl_core.dll"

hidden_imports = collect_submodules("dotline")

a = Analysis(
    [str(ROOT / "run_dotline.py")],
    pathex=[str(ROOT)],
    binaries=[(str(NATIVE_DLL), "dotline/native")] if NATIVE_DLL.exists() else [],
    datas=[
        (str(ROOT / "dotline" / "ui"), "dotline/ui"),
    ],
    hiddenimports=hidden_imports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="Dotline",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
