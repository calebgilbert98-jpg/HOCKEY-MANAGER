#!/usr/bin/env python3
# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Write one version number everywhere it is stored.

    python packaging/set_version.py 0.26.114     set it
    python packaging/set_version.py --check      list the files that differ
                                                 from VERSION (exit 1)

VERSION is the source; the other files repeat it because Windows, the old
installers and the README each read their own. Notes (CHANGELOG.md,
KNOWN_ISSUES.md, packaging/whats_new.txt) are written by hand.
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_V = r"\d+\.\d+\.\d+"

#: file -> [(pattern whose group 2 is the version, 'text' or 'tuple')]
PLACES = {
    "VERSION": [(rf"()({_V})()", "text")],
    "native_ui/VERSION": [(rf"()({_V})()", "text")],
    "README.md": [(rf"(\*\*Version:\*\* )({_V})()", "text")],
    "installer.nsi": [(rf'(!define APP_VERSION ")({_V})(")', "text")],
    "packaging/installer.iss": [
        (rf'(#define AppVersion ")({_V})(")', "text"),
        (rf"(/DAppVersion=)({_V})()", "text")],
}
for _name in ("packaging/version_info.txt",
              "packaging/setup_version_info.txt"):
    PLACES[_name] = [
        (rf"('(?:File|Product)Version', ')({_V})(')", "text"),
        (r"((?:filevers|prodvers)=\()(\d+, \d+, \d+, \d+)(\))", "tuple")]


def _as(version, kind):
    return version if kind == "text" else \
        ", ".join(version.split(".") + ["0"])


def differing(version, root=ROOT):
    """Files that don't carry ``version`` in every place they should."""
    bad = []
    for name, rules in PLACES.items():
        text = (root / name).read_text(encoding="utf-8")
        for pattern, kind in rules:
            found = [m.group(2) for m in re.finditer(pattern, text)]
            if not found or any(f != _as(version, kind) for f in found):
                bad.append(name)
                break
    return bad


def write(version, root=ROOT):
    for name, rules in PLACES.items():
        path = root / name
        with open(path, encoding="utf-8", newline="") as f:
            text = f.read()
        for pattern, kind in rules:
            text = re.sub(pattern, lambda m: m.group(1)
                          + _as(version, kind) + m.group(3), text)
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(text)


def main(argv):
    if argv == ["--check"]:
        version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    elif len(argv) == 1 and re.fullmatch(_V, argv[0]):
        version = argv[0]
        write(version)
    else:
        print(__doc__)
        return 2
    bad = differing(version)
    for name in bad:
        print(f"{name}: not {version}")
    if not bad:
        print(f"{len(PLACES)} files say {version}")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
