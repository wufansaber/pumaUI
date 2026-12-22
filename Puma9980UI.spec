# -*- mode: python ; coding: utf-8 -*-
import sys
from pathlib import Path
from shutil import copyfile

# Conda's pyexpat.pyd imports symbols by ordinal. A DLL with the same name
# found earlier on PATH may not provide the ordinals this Python expects.
expat_dll = Path(sys.base_prefix) / 'Library' / 'bin' / 'libexpat.dll'
if sys.platform == 'win32' and (Path(sys.base_prefix) / 'conda-meta').is_dir() and not expat_dll.is_file():
    raise FileNotFoundError(f'Missing Python runtime dependency: {expat_dll}')

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[(str(expat_dll), '.')] if expat_dll.is_file() else [],
    datas=[
        ('README.md', '.'),
        ('docs/OPERATOR_GUIDE.md', 'docs'),
        ('docs/SOURCE_ACCEPTANCE_CHECKLIST.md', 'docs'),
        ('docs/MANUAL_COVERAGE_MATRIX.md', 'docs'),
        ('docs/MANUAL_PAGE_AUDIT.md', 'docs'),
        ('docs/MANUAL_INTERACTION_ACCEPTANCE_2026-09-08.md', 'docs'),
        ('demo_data', 'demo_data'),
        # Keep the paths used by the camera and review modules relative to __file__.
        ('puma_ui/modules/image_display/assets', 'puma_ui/modules/image_display/assets'),
        ('puma_ui/modules/results_review/assets', 'puma_ui/modules/results_review/assets'),
    ],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
# Codex's document runtime adds Poppler's ICU 78 DLLs to PATH. Qt uses the
# Windows ICU shim, so bundling the Poppler copies breaks QtCore at startup.
a.binaries = type(a.binaries)(
    entry
    for entry in a.binaries
    if entry[0].replace('\\', '/').rsplit('/', 1)[-1].lower()
    not in {'icuuc.dll', 'icudt78.dll'}
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    name='Puma9980UI',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='Puma9980UI',
)

# Keep the editable machine defaults beside the executable, outside _internal.
copyfile(Path(SPECPATH) / 'config.xml', Path(coll.name) / 'config.xml')
