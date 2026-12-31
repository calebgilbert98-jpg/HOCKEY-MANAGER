# PyInstaller spec for PuckDynastySetup.exe -- the launcher bootstrap.
#
# Same entry script as the game (puck_dynasty_native.py); the exe
# name contains "Setup", so entry routing opens the launcher in
# Install state. This spec deliberately excludes the entire game
# engine/UI closure: the bootstrap only needs Qt Widgets + the
# launcher modules + updater + bundled changelog/logo/version.
# It downloads the verified update.zip payload from GitHub
# Releases, installs per-user, and hands over to the installed
# PuckDynasty.exe --launcher. Inno Setup is no longer the visible
# face (Caleb 2026-12-30: wizard looked cheap/old-fashioned).
#
# Size honesty: Qt dominates. Expect roughly 35-55 MB onefile --
# comparable to the old Inno Setup (57.8 MB at v0.26.80), NOT a
# tiny stub. The payload download follows, so first-install bytes
# exceed the Inno route; the trade is a modern launcher face and
# always-latest installs. See puck-launcher-v2-report.md.

import os as _os

block_cipher = None
_spec_dir = _os.path.dirname(_os.path.abspath(SPEC))

a = Analysis(
    ['puck_dynasty_native.py'],
    pathex=[_spec_dir],
    binaries=[],
    datas=[
        ('PUCK DYNASTY LOGO.png', '.'),
        ('puck_dynasty_icon.ico', '.'),
        ('VERSION', '.'),
        ('CHANGELOG.md', '.'),
    ],
    hiddenimports=[
        'PySide6', 'PySide6.QtWidgets', 'PySide6.QtCore',
        'PySide6.QtGui',
        'native_ui', 'native_ui.launcher_app',
        'native_ui.launcher_core', 'native_ui.launcher_content',
        'native_ui.updater', 'native_ui.app_icon',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        # Whole game closure: engine, screens, Tk legacy, web.
        'native_ui.main_window', 'native_ui.screens',
        'native_ui.widgets', 'native_ui.dialogs',
        'native_ui.update_dialog', 'game_manager', 'crash_report',
        'flask', 'werkzeug', 'jinja2', 'tkinter', 'customtkinter',
        'PIL', 'numpy', 'pandas',
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name='PuckDynastySetup',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon='puck_dynasty_icon.ico',
    version='packaging/version_info.txt',
)
