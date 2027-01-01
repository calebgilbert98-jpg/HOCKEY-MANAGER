"""Check the packaged game before anything is released.

Reads the finished zip and both built programs the way the program itself
will: the archive's own list of modules is the only proof that a module can
be imported on a player's computer. A module named in the bytecode of
another, or lying loose in a folder, proves nothing.
"""
import ast
import os
import sys
import tempfile
import zipfile

GAME_SPEC = "puck_dynasty_native.spec"
SETUP_SPEC = "puck_dynasty_setup.spec"


def spec_list(path, name):
    """The plain strings in a spec's ``name = [...]`` or ``name=[...]``."""
    with open(path, encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            names, value = [getattr(t, "id", "") for t in node.targets], \
                node.value
        elif isinstance(node, ast.keyword):
            names, value = [node.arg], node.value
        else:
            continue
        if name in names:
            return [n.value for n in ast.walk(value)
                    if isinstance(n, ast.Constant)
                    and isinstance(n.value, str)]
    raise SystemExit(f"::error::{path} has no list called {name}")


def source_modules(package):
    """Modules of ``native_ui.screens`` and the like, from the source."""
    folder = package.replace(".", "/")
    return {f"{package}.{f[:-3]}" for f in os.listdir(folder)
            if f.endswith(".py") and f != "__init__.py"}


def expected_modules():
    """Everything the game imports of its own, as the spec lists it."""
    want = set(spec_list(GAME_SPEC, "_ENGINE_ALLOWLIST"))
    want |= {m for m in spec_list(GAME_SPEC, "hiddenimports")
             if m.startswith("native_ui")}
    return (want | source_modules("native_ui.screens")
            | source_modules("native_ui.widgets"))


def problems(game, setup):
    """What is wrong with the module lists of the two programs."""
    out = []
    missing = sorted(expected_modules() - game)
    if missing:
        out.append("missing from the game: " + ", ".join(missing))
    screens = source_modules("native_ui.screens")
    extra = sorted(m for m in game
                   if m.startswith("native_ui.screens.")
                   and m.count(".") == 2 and m not in screens)
    if extra:
        out.append("screens in the game that aren't in the source: "
                   + ", ".join(extra))
    missing = sorted(m for m in spec_list(SETUP_SPEC, "hiddenimports")
                     if not m.startswith("PySide6") and m not in setup)
    if missing:
        out.append("missing from the Setup program: " + ", ".join(missing))
    return out


def modules_in(program):
    from PyInstaller.archive.readers import pkg_archive_contents
    return set(pkg_archive_contents(program, recursive=True))


def main():
    version = os.environ["APP_VERSION"]
    with tempfile.TemporaryDirectory() as folder:
        name = f"dist/PuckDynasty-Native-v{version}-Windows.zip"
        with zipfile.ZipFile(name) as archive:
            archive.extractall(folder)
        game = os.path.join(folder, "PuckDynasty", "PuckDynasty.exe")
        if not os.path.isfile(game):
            bad = ["PuckDynasty.exe is not in the zip"]
        elif os.path.getsize(game) < 5 * 1024 * 1024:
            bad = [f"PuckDynasty.exe is only {os.path.getsize(game)} bytes"]
        elif not os.path.isdir(os.path.join(folder, "PuckDynasty",
                                            "_internal")):
            bad = ["the _internal folder is missing"]
        else:
            bad = problems(modules_in(game), modules_in(
                f"dist/Puck-Dynasty-Setup-v{version}.exe"))
    for line in bad:
        print(f"::error::Bundle check failed: {line}")
    if not bad:
        print(f"Bundle check passed ({len(expected_modules())} modules)")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
