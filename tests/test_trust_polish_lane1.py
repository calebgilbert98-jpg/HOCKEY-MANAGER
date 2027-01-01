"""Trust polish lane 1 guards: version drift, SmartScreen honesty,
update/rollback copy. Copy-only lane -- no sim behaviour here."""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from native_ui import launcher_content as lc  # noqa: E402
from native_ui import updater  # noqa: E402


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as fh:
        return fh.read()


VERSION = _read("VERSION").strip()


def test_version_agrees_everywhere_user_facing():
    assert _read("native_ui", "VERSION").strip() == VERSION
    for name in ("README.md", "KNOWN_ISSUES.md"):
        assert VERSION in _read(name), name
    assert f"FileVersion', '{VERSION}'" in _read(
        "packaging", "version_info.txt")
    assert f'AppVersion "{VERSION}"' in _read(
        "packaging", "installer.iss")
    assert f'#define AppVersion "{VERSION}"' in _read("packaging/installer.iss")
    assert f"What's new in Puck Dynasty {VERSION}" in _read(
        "packaging", "whats_new.txt")
    changelog = _read("CHANGELOG.md")
    heads = re.findall(r"^## \[([^\]]+)\]", changelog, re.M)
    released = [h for h in heads if h.lower() != "unreleased"]
    assert released and released[0] == VERSION


def test_no_stale_hardcoded_demo_or_example_version():
    app = _read("native_ui", "launcher_app.py")
    assert not re.search(r'"version":\s*"0\.26\.\d+"', app)
    assert "patch + 1" in app  # demo update derives from VERSION
    bug = _read(".github", "ISSUE_TEMPLATE", "bug_report.md")
    assert not re.search(r"e\.g\. 0\.26\.\d+", bug)


def test_smartscreen_guidance_honest_everywhere():
    assert "SHA-256" in lc.VERIFY_GUIDANCE
    for text in (lc.SMARTSCREEN_GUIDANCE + lc.VERIFY_GUIDANCE,
                 _read("README.md"),
                 _read("QUICKSTART.md"), _read("TESTER_PACKET.md")):
        low = " ".join(text.lower().split())
        assert "smartscreen" in low
        assert "not code-signed" in low or "unsigned" in low
        assert "more info" in low and "run anyway" in low
        assert "sha-256" in low
    # Never claim signing that does not exist.
    for name in ("README.md", "QUICKSTART.md"):
        assert "signed installer" not in _read(name).lower()


def test_launcher_shows_trust_card():
    app = _read("native_ui", "launcher_app.py")
    assert "SMARTSCREEN_GUIDANCE" in app
    assert "UPDATE_ROLLBACK_GUIDANCE" in app
    assert "VERIFY_GUIDANCE" in app


def test_update_rollback_copy_plain_and_true():
    s = lc.classify_update_state(
        "0.26.93", {"version": VERSION}, checked=True)
    assert s["state"] == "update_ready"
    detail = s["detail"].lower()
    assert "checked before anything is installed" in detail
    assert "backed up" in detail and "restored automatically" in detail
    guidance = lc.UPDATE_ROLLBACK_GUIDANCE
    assert "--rollback" in guidance
    assert "saved careers" in guidance
    for name in ("README.md", "QUICKSTART.md"):
        assert "--rollback" in _read(name), name


def test_dual_route_docs_not_claiming_source_zip_has_exe():
    for name in ("README.md", "QUICKSTART.md", "TESTER_PACKET.md"):
        text = _read(name)
        assert "no `.exe`" in text, name          # source zip truth
        assert "Puck-Dynasty-Setup-v<version>.exe" in text, name
        assert "Puck Dynasty.bat" in text, name
