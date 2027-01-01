"""The watched engine labels shots high/medium/low. The save tiers and the
rebound model need a number and used to fall back to 0.4 for every shot."""
import os
import sys
from types import SimpleNamespace as NS

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import impact_system
import possession_model
import simulation


@pytest.mark.parametrize("word,number", [
    ("high", 0.85), ("medium", 0.45), ("low", 0.15), (0.3, 0.3)])
def test_save_models_receive_the_shots_real_danger(monkeypatch, word, number):
    seen = []
    monkeypatch.setattr(impact_system, "build_context", lambda *a: None)

    def classify(goalie, shooter, quality, distance, ctx):
        seen.append(quality)
        return 1
    monkeypatch.setattr(impact_system, "classify_save_impact", classify)

    def after_shot(result, quality, **kwargs):
        seen.append(quality)
        return "retain"
    monkeypatch.setattr(possession_model, "after_shot", after_shot)
    sim = NS(_live_heat=0.0, _log_event=lambda *a: None,
             _emit_pbp=lambda *a, **k: None,
             _get_player_team=lambda p: None,
             _pp_retain_shift=lambda t: 0.0,
             _apply_shot_outcome=lambda *a, **k: None)
    man = NS(full_name="X", team_name="T")
    simulation.GameSim._handle_save(sim, man, man, "wrist", word)
    assert seen == [number, number]
