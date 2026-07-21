# -*- mode: python ; coding: utf-8 -*-
"""
PyInstaller spec file for SMS Campaign Manager.

Build on WINDOWS (PyInstaller cannot cross-compile a .exe from macOS/Linux):

    pyinstaller packaging\\SMSCampaignManager.spec

The result is a "onedir" build in dist\\SMSCampaignManager\\ — this is faster
to start and less likely to be flagged by antivirus software than a onefile
build. The Inno Setup script (installer.iss) packages this folder into a
proper Setup.exe.
"""

from pathlib import Path

block_cipher = None

# SPECPATH is provided by PyInstaller: the folder containing this .spec file.
# The project root is one level up (packaging/../).
project_root = Path(SPECPATH).parent

a = Analysis(
    [str(project_root / "main.py")],
    pathex=[str(project_root)],
    binaries=[],
    datas=[],
    hiddenimports=[
        "pandas",
        "openpyxl",
        "serial",
        "serial.tools.list_ports",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="SMSCampaignManager",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,  # GUI app — no black console window behind it
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    # icon=str(project_root / "packaging" / "app_icon.ico"),  # décommente si tu as une icône .ico
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name="SMSCampaignManager",
)
