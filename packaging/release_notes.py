"""Write dist/release_notes.md: this version's player notes.

The text is the newest block of packaging/whats_new.txt, which is written
by hand for each release. The updater shows it before an update.
"""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def notes(text, version):
    """The bullet lines under ``version``, or an error if it has none."""
    blocks = text.replace("\r\n", "\n").split("What's new in Puck Dynasty ")
    for block in blocks[1:]:
        lines = block.split("\n")
        if lines[0].strip() != version:
            continue
        body = [ln.rstrip() for ln in lines if ln.startswith("- ")]
        if body:
            return "\n".join(body) + "\n"
    raise SystemExit(f"packaging/whats_new.txt has no notes for {version}")


def main():
    with open(os.path.join(ROOT, "VERSION"), encoding="utf-8") as fh:
        version = fh.read().strip()
    with open(os.path.join(ROOT, "packaging", "whats_new.txt"),
              encoding="utf-8") as fh:
        text = notes(fh.read(), version)
    os.makedirs(os.path.join(ROOT, "dist"), exist_ok=True)
    with open(os.path.join(ROOT, "dist", "release_notes.md"), "w",
              encoding="utf-8") as fh:
        fh.write(text)


if __name__ == "__main__":
    main()
