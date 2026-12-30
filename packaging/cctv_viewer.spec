# -*- mode: python ; coding: utf-8 -*-
"""Especificación PyInstaller de CCTV Viewer (Qt WebEngine, Windows / Linux)."""
import sys
from pathlib import Path

ROOT = Path(SPECPATH).resolve().parent
ICON = ROOT / "packaging" / "assets" / "icon.ico"
ICON_PNG = ROOT / "packaging" / "assets" / "icon.png"

a = Analysis(
    [str(ROOT / "run_viewer.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=[],
    hiddenimports=[
        "PySide6.QtWebEngineWidgets",
        "PySide6.QtWebEngineCore",
        "PySide6.QtWebChannel",
        "PySide6.QtPositioning",
        "PySide6.QtPrintSupport",
        "cctv.viewer_app.main",
        "cctv.viewer_app.window",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe_kwargs = dict(
    name="CCTV-Viewer",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
)
if sys.platform == "win32":
    if ICON.exists():
        exe_kwargs["icon"] = str(ICON)
elif ICON_PNG.exists():
    exe_kwargs["icon"] = str(ICON_PNG)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    **exe_kwargs,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="CCTV-Viewer",
)
