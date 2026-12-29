import pathlib
ROOT=pathlib.Path(__file__).resolve().parents[1]
def r(p): return (ROOT/p).read_text()
def test_one_source():
 assert "def archetype_label" in r("native_ui/screens/fog_display.py")
 assert "get_archetype" in r("native_ui/screens/fog_display.py")
def test_roster_column():
 s=r("native_ui/screens/roster.py"); assert '"archetype", "ARCHETYPE"' in s and "archetype_label(p)" in s
def test_lines_chip_overview():
 s=r("native_ui/screens/lines.py"); assert "archetype-chip" in s and s.count("archetype_label")>=3
def test_picker_column():
 s=r("native_ui/widgets/player_table.py"); assert '"archetype", "ARCHETYPE"' in s
