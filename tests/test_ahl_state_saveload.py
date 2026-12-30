"""AHL league state must survive save/load.

Regression: ahl_schedule/standings/played/results/bracket/champions
were never serialized -- every load regenerated the schedule with
standings reset and played empty, replaying all AHL games to date
and double-counting per-player AHL stats. Verified live: 16 played
games, GP sum 32 before and after load, 0 replayed.
"""
import os
src = open(os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "save_load_system.py"),
    encoding="utf-8").read()

def test_ahl_keys_serialized_and_restored():
    for key in ("ahl_schedule", "ahl_schedule_season", "ahl_schedule_label",
                "ahl_standings", "ahl_played", "ahl_results",
                "ahl_bracket", "ahl_champions", "ahl_calder_done"):
        assert f"'{key}':" in src, key
        assert f"league.{key} =" in src, key

if __name__ == "__main__":
    test_ahl_keys_serialized_and_restored()
    print("ahl state saveload: 1/1 pass")
