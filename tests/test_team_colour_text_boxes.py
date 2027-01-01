"""Caleb 2026-12-29: team-colour fill behind text boxes looks awful.
Neutral surface behind text; club colour = thin accent/outline only.
Source guard so the wash/solid fills cannot creep back."""
import pathlib
ROOT = pathlib.Path(__file__).resolve().parents[1]

def _read(p): return (ROOT / p).read_text()

def _fills(source, *names):
    """Backgrounds painted with a club colour, however it is spaced."""
    import re
    return re.findall(r"background(?:-color)?\s*:\s*\{\s*(?:%s)\[['\"]primary['\"]\]"
                      % "|".join(names), source)

def test_identity_band_neutral():
    s = _read("native_ui/screens/base.py")
    assert "stop:0 {c['deep']}" not in s
    assert "background: {TOKENS['panel']}" in s

def test_roster_band_neutral():
    s = _read("native_ui/screens/roster.py")
    band = s[s.index("class _IdentityBand"):s.index("class RosterScreen")]
    assert 'c.get("deep")' not in band
    assert 'tc.get("soft")' not in s

def test_lines_header_neutral():
    s = _read("native_ui/screens/lines.py")
    assert not _fills(s, "tc", "c")

def test_hub_hero_neutral():
    s = _read("native_ui/main_window.py")
    assert '"#hub-hero { background: %s; border-radius: 12px; }"' not in s
    assert "border-left: 4px solid" in s

def test_team_chip_outline():
    s = _read("native_ui/team_colors.py")
    assert not _fills(s, "tc", "c")

def test_chip_text_readable_for_every_club():
    """Dark-primary clubs (VAN navy in watch rail film 2026-12-30)
    must not render near-invisible abbr text on the dark chip."""
    import re, sys
    sys.path.insert(0, str(ROOT))
    from native_ui.team_colors import _ABBR, chip_text, _rgb
    for name in _ABBR:
        m = re.search(r"color:(#[0-9a-f]{6})", chip_text(name))
        assert m, name
        r, g, b = _rgb(m.group(1))
        assert 0.299 * r + 0.587 * g + 0.114 * b >= 150, (name, m.group(1))
