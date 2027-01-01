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
# Weight diet (Caleb 2026-12-30: "optimize the launcher if
# possible make it less heavy"). Measured on Linux with the same
# PySide6 6.12.0 / PyInstaller 6.22.3 pins (Windows DLL sizes
# differ; see puck-launcher-optimize-report.md):
#   baseline onefile            61.2 MB
#   + this diet                 55.5 MB (measured, Linux;
#   Windows should drop more: opengl32sw.dll alone is ~20 MB
#   raw there and has no Linux equivalent in this build)
# The floor is Qt itself: Qt6Core+Gui+Widgets libs and their
# PySide6 bindings are ~42 MB raw before compression, plus
# Python and ICU. Under ~20 MB is not realistic in PySide6;
# that would need a native bootstrapper (assessed in report).
#
# Diet levers, all code-only so the patch rides a snapshot push:
# - post-Analysis binary filter: drop Qt translations (7 MB raw,
#   launcher is English-only), unused plugin families, unused
#   Qt module libs/bindings (Network/Svg/OpenGL/DBus/Qml/Quick),
#   and opengl32sw.dll (the ~20 MB Windows software-GL fallback;
#   the launcher is QPainter/raster, ANGLE stays for the game).
# - logo shipped at display size: generated 512px PNG (~0.37 MB)
#   instead of the 1024px master (1.33 MB); hero shows it at
#   248px, so 512 is still 2x retina. Generated at build time
#   with Pillow (already a CI dep) -- no binary file in the repo.
# - .ico not duplicated into datas (icon= already embeds it in
#   the exe resources; runtime icon falls back to the logo PNG).
# - optimize=2 bytecode. (strip=True breaks onefile archives;
#   measured: exe refuses to load. Do not re-enable.)
# - UPX explicitly OFF: it was True before but CI never installs
#   UPX, so it was a silent no-op. Keeping it off is deliberate:
#   UPX-packed unsigned exes draw AV/SmartScreen false positives,
#   and trust beats the extra ~30% until we code-sign.

import os as _os
import tempfile as _tempfile

block_cipher = None
_spec_dir = _os.path.dirname(_os.path.abspath(SPEC))

# --- PD-29 BUILD stamp begin -------------------------------------------
# Provenance: a release bundle must name the exact commit it was built
# from. CI sets $GITHUB_SHA automatically (no workflow edit needed);
# $PD_BUILD_COMMIT overrides for local release builds. The stamp is
# written into the repo BUILD file before Analysis collects it as
# datas, so the full zip, the installer payload and the launcher all
# carry it (update payloads re-stamp the same SHA in
# packaging/make_update_manifest.py). Fail loud, never silently ship
# the "dev" placeholder from CI: a malformed SHA, or a GitHub Actions
# run with no SHA at all, aborts the build. A plain local build with
# no env keeps the placeholder and is visibly a dev build.
import re as _re
_build_sha = (_os.environ.get("PD_BUILD_COMMIT")
              or _os.environ.get("GITHUB_SHA") or "").strip().lower()
if _build_sha:
    if not _re.fullmatch(r"[0-9a-f]{7,64}", _build_sha):
        raise RuntimeError(
            "PD-29: PD_BUILD_COMMIT/GITHUB_SHA is not a commit SHA: "
            f"{_build_sha!r} -- refusing to stamp a bogus BUILD")
    with open(_os.path.join(_spec_dir, "BUILD"), "w") as _f:
        _f.write(_build_sha + "\n")
    print(f"### PD-29 BUILD stamp: {_build_sha}")
elif _os.environ.get("GITHUB_ACTIONS") == "true":
    raise RuntimeError(
        "PD-29: GitHub Actions build with no GITHUB_SHA -- refusing "
        "to ship a release bundle stamped 'dev'")
# --- PD-29 BUILD stamp end ---------------------------------------------


def _launcher_logo():
    """512px logo for the bundle; falls back to the master PNG."""
    src = _os.path.join(_spec_dir, 'PUCK DYNASTY LOGO.png')
    try:
        from PIL import Image
        out = _os.path.join(_tempfile.mkdtemp(prefix='pd-logo-'),
                            'puck_dynasty_logo.png')
        with Image.open(src) as im:
            im.resize((512, 512), Image.LANCZOS).save(
                out, 'PNG', optimize=True)
        return out
    except Exception:
        return src


a = Analysis(
    ['puck_dynasty_native.py'],
    pathex=[_spec_dir],
    binaries=[],
    datas=[
        # app_icon.logo_path() finds assets/puck_dynasty_logo.png
        # when the 1024px master is absent (frozen bootstrap).
        (_launcher_logo(), 'assets'),
        ('VERSION', '.'),
        ('BUILD', '.'),
        ('CHANGELOG.md', '.'),
    ],
    hiddenimports=[
        'PySide6.QtWidgets', 'PySide6.QtCore', 'PySide6.QtGui',
        'native_ui', 'native_ui.launcher_app',
        'native_ui.launcher_core', 'native_ui.launcher_content',
        'native_ui.updater', 'native_ui.app_icon', 'user_paths',
        'crash_report',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        # Whole game closure: engine, screens, Tk legacy, web.
        'native_ui.main_window', 'native_ui.screens',
        'native_ui.widgets', 'native_ui.dialogs',
        'native_ui.update_dialog', 'game_manager',
        'flask', 'werkzeug', 'jinja2', 'tkinter', 'customtkinter',
        'PIL', 'numpy', 'pandas',
        # Qt modules the launcher never imports (urllib does the
        # networking; QPainter does the art).
        'PySide6.QtNetwork', 'PySide6.QtSvg', 'PySide6.QtSvgWidgets',
        'PySide6.QtOpenGL', 'PySide6.QtOpenGLWidgets',
        'PySide6.QtQml', 'PySide6.QtQuick', 'PySide6.QtQuickWidgets',
        'PySide6.QtSql', 'PySide6.QtDBus', 'PySide6.QtPrintSupport',
        'PySide6.QtTest', 'PySide6.QtDesigner', 'PySide6.QtHelp',
        'PySide6.QtConcurrent', 'PySide6.QtXml',
        'PySide6.QtMultimedia', 'PySide6.QtMultimediaWidgets',
        'PySide6.QtWebEngineCore', 'PySide6.QtWebEngineWidgets',
        'PySide6.QtCharts', 'PySide6.Qt3DCore',
        # Stdlib the bootstrap never reaches.
        'test', 'unittest', 'pydoc', 'lib2to3', 'ensurepip',
        'venv', 'idlelib', 'sqlite3', 'dbm', 'multiprocessing',
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
    optimize=2,
)

# ---- binary diet -------------------------------------------------
# PySide6's hook collects every plugin family and all Qt
# translations for the imported modules. The launcher needs:
# one platform plugin, ico/jpeg/webp image formats, and the
# Windows style. Everything else is dead weight in a bootstrap.
# Basename tokens (Windows qwindows.dll, Linux libqoffscreen.so).
_KEEP_PLUGINS = (
    'qwindows',            # Windows platform (the ship target)
    'qoffscreen',          # headless smoke/film
    'qxcb',                # Linux dev builds
    'qico', 'qjpeg', 'qwebp',
    'qmodernwindowsstyle',
)
_DROP_LIBS = (
    'opengl32sw',          # ~20 MB Windows software-GL fallback
    'qt6network', 'qt6svg', 'qt6opengl', 'qt6dbus',
    'qt6qml', 'qt6quick', 'qt6sql', 'qt6printsupport',
    'qt6designer', 'qt6help', 'qt6concurrent', 'qt6xml',
    'qt6multimedia', 'qt6webengine', 'qt6charts', 'qt63d',
    'qtnetwork', 'qtsvg', 'qtopengl', 'qtdbus', 'qtqml',
    'qtquick', 'qtsql', 'qtprintsupport', 'qtdesigner',
    'qthelp', 'qtconcurrent', 'qtxml', 'qtmultimedia',
)


def _keep_binary(dest):
    d = dest.replace('\\', '/').lower()
    if '/translations/' in d or d.endswith('.qm'):
        return False
    if '/plugins/' in d:
        return any(k in _os.path.basename(d) for k in _KEEP_PLUGINS)
    base = _os.path.basename(d)
    if any(base.startswith(lib) for lib in _DROP_LIBS):
        return False
    return True


_before = len(a.binaries) + len(a.datas)
a.binaries = [b for b in a.binaries if _keep_binary(b[0])]
a.datas = [d for d in a.datas if _keep_binary(d[0])]
print('### setup spec diet: dropped %d of %d collected files'
      % (_before - len(a.binaries) - len(a.datas), _before))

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
    strip=False,  # strip=True breaks the onefile PKG archive
    upx=False,  # deliberate: AV/SmartScreen trust over size
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon='puck_dynasty_icon.ico',
    version='packaging/version_info.txt',
)
