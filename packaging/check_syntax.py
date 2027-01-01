"""Stop the build on syntax this interpreter can't compile.

Release builds run on Python 3.11. A module with newer syntax (quotes or
backslashes inside an f-string, say) is marked invalid by PyInstaller and
left out of the package without an error, so the game breaks on the player's
computer instead. This prints the file and line.
"""
import ast
import glob
import sys

PATTERNS = ("native_ui/**/*.py", "multiplayer/**/*.py", "*.py")


def main():
    files = [path for pattern in PATTERNS
             for path in glob.glob(pattern, recursive=True)]
    bad = []
    for path in files:
        with open(path, encoding="utf-8") as fh:
            source = fh.read()
        try:
            compile(source, path, "exec", ast.PyCF_ONLY_AST, True)
        except SyntaxError as error:
            bad.append(f"{path}:{error.lineno}: {error.msg}")
    for line in bad:
        print(f"::error::{line}")
    print(f"{len(files)} files checked, {len(bad)} bad")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
