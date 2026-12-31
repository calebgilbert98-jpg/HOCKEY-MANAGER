"""Generate packaging/whats_new.txt from the bundled CHANGELOG.

The installer shows this as its "What's new" page (InfoBeforeFile).
Generated in CI before ISCC -- make_wizard_images.py calls this, so
no workflow change is needed -- and also committed so a local ISCC
run works without the generation step. Content is the real
changelog entry for the VERSION being built, never hand-written
marketing copy.
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def main():
    from native_ui import launcher_content as lc
    from native_ui import updater
    version = updater.current_version(ROOT)
    entries = lc.load_patch_notes(ROOT)
    text = lc.whats_new_text(entries, version)
    out = os.path.join(ROOT, "packaging", "whats_new.txt")
    with open(out, "w", encoding="utf-8", newline="\r\n") as fh:
        fh.write(text)
    print(f"whats_new.txt written for {version} "
          f"({len(text)} chars, {len(entries)} changelog entries)")
    return out


if __name__ == "__main__":
    main()
