"""Caleb 2026-12-29: team-colour fill behind text boxes looks awful.
Neutral surface behind text; club colour = thin accent/outline only.
Source guard so the wash/solid fills cannot creep back."""
import pathlib
ROOT = pathlib.Path(__file__).resolve().parents[1]

def _read(p): return (ROOT / p).read_text()

def test_identity_band_neutral():
    s = _read("native_ui/screens/base.py")
    assert "stop:0 {c['deep']}" not in s
    assert "background: {TOKENS['panel']}" in s

def test_roster_band_neutral():
    s = _read("native_ui/screens/roster.py")
    assert 'c.get("deep")' not in s.split("class RosterScreen")[0].split("_IdentityBand")[1]
    assert 'tc.get("soft")' not in s

def test_lines_header_neutral():
    s = _read("native_ui/screens/lines.py")
    assert "background: {tc['primary']}" not in s
    assert "background:{tc['primary']}" not in s

def test_hub_hero_neutral():
    s = _read("native_ui/main_window.py")
    assert '"#hub-hero { background: %s; border-radius: 12px; }"' not in s
    assert "border-left: 4px solid" in s

def test_team_chip_outline():
    s = _read("native_ui/team_colors.py")
    assert "background:{c['primary']}" not in s
