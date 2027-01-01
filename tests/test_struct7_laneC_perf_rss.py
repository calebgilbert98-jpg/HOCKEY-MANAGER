"""Structural pass7 laneC permanent guards (REGRESSION_GUARDS.md).

Repeat classes: advance perf fixed by calibration/RNG drift (must be
value/RNG-stream identical -- paired fingerprint in
qa_struct7_laneC/REPORT.md), RSS plateau claimed from an incomplete
run. Fast CI forms: overall_rating itemgetter key equivalence +
cache invalidation, Player.__eq__ exact/subclass/non-player truth
table, belief_prior_mu memo == direct interp, perceived_overall ==
belief_overall_fail_closed, _pname coalescing, RSS arm resumability
contract (workspace Jan/Jul checkpoints, auto-resume, endpoint).
"""
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _mk_player(pos, base=70):
    from game_classes import Player
    p = Player.__new__(Player)
    p.id = 424242
    p.primary_position = pos
    for k in ("goaltending", "reflexes", "positioning", "rebound_control",
              "puck_handling", "glove_hand", "stick_side",
              "breakaway_skill", "confidence", "focus", "composure",
              "skating", "shooting", "shooting_accuracy",
              "shooting_power", "passing", "passing_accuracy",
              "passing_creativity", "deking", "stickhandling", "vision",
              "hockey_iq", "offensive_awareness", "defensive_awareness",
              "faceoffs", "faceoff_wins", "endurance", "determination",
              "off_the_puck", "one_timer", "loose_puck", "wristshot",
              "slapshot", "backhand", "screen_shots", "strength",
              "checking", "bodycheck", "shot_blocking", "pokecheck",
              "anticipation", "aggressiveness", "balance", "pressure_player"):
        setattr(p, k, base)
    return p


def test_overall_rating_key_equivalence_and_invalidation():
    from game_classes import PlayerPosition, _OVR_KEY_GETTERS
    for pos in PlayerPosition:
        p = _mk_player(pos)
        r1 = p.overall_rating()
        assert p.overall_rating() == r1  # memo hit, same value
        # Key tuple is exactly position + branch fields from __dict__.
        key = _OVR_KEY_GETTERS[pos](p.__dict__)
        assert key[0] is pos and len(key) >= 12
        # Any branch-input change must miss and recompute.
        p.skating = 99
        p.goaltending = 99
        p.shooting = 99
        changed = p.overall_rating()
        assert changed != r1, pos
        # ... and give what a player who never had a memo gives.
        fresh = _mk_player(pos)
        fresh.skating = fresh.goaltending = fresh.shooting = 99
        assert changed == fresh.overall_rating(), pos
    # Generic (non-enum) position still computes via generic key.
    p = _mk_player("C")
    assert isinstance(p.overall_rating(), int)
    assert p.overall_rating() == p.overall_rating()


def test_player_eq_truth_table():
    from game_classes import Player

    class SubPlayer(Player):
        pass

    a = Player.__new__(Player); a.id = 5
    b = Player.__new__(Player); b.id = 5
    c = Player.__new__(Player); c.id = 6
    sub = SubPlayer.__new__(SubPlayer); sub.id = 5
    assert a == a and a == b and a != c
    assert a == sub and sub == a  # subclass: isinstance fallback
    assert (a == 5) is False and (a == None) is False  # noqa: E711
    assert (a == SimpleNamespace(id=5)) is False


def test_belief_prior_mu_memo_identical():
    import scouting_profiles as sp
    for age in (15, 16, 18.5, 21, 25, 30, 34, 36, 40, 45):
        for fa in (False, True):
            want = sp._interp_mu(
                sp._BELIEF_MU_FREE_AGENT if fa else sp._BELIEF_MU_ON_CLUB,
                float(age))
            got = sp.belief_prior_mu(SimpleNamespace(
                age=age, team_name="Free Agent" if fa else "Boston Bruins"))
            assert got == want, (age, fa, got, want)
    # Junk age coalesces exactly as before.
    assert sp.belief_prior_mu(SimpleNamespace(age="x", team_name="")) == \
        sp._interp_mu(sp._BELIEF_MU_ON_CLUB, 27.0)


def test_perceived_overall_matches_belief_fail_closed():
    import roster_limits as rl
    import scouting_profiles as sp
    p = SimpleNamespace(id=7, age=27, team_name="Boston Bruins",
                        full_name="Stub Player",
                        overall_rating=lambda: 80)
    assert rl.perceived_overall(p, team=None) == \
        float(sp.belief_overall_fail_closed(p, team=None))
    # Second call (cached import path) identical too.
    assert rl.perceived_overall(p, team=None) == \
        float(sp.belief_overall_fail_closed(p, team=None))


def test_pname_coalescing():
    import daily_news as dn
    assert dn._pname(SimpleNamespace(first_name="A", last_name="B")) == "A B"
    assert dn._pname(SimpleNamespace(first_name=None, last_name="B")) == "B"
    assert dn._pname(None) == "Unknown Player"
    assert dn._pname(SimpleNamespace()) == "Unknown Player"


def test_rss_arm_resumability_contract():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    src = open(os.path.join(root, "qa_struct6_laneC",
                            "rss_slope6.py")).read()
    # Workspace checkpoints (survive VM restart), never /tmp.
    assert 'os.path.join(HERE, "checkpoints")' in src
    assert '"/tmp' not in src and "'/tmp" not in src  # docstring history ok
    # Auto-resume from latest checkpoint, else S1 save.
    assert 'sorted(glob.glob(os.path.join(CK, "ckpt_*.hm")))' in src
    assert "cks[-1] if cks" in src
    # Jan-1 + Jul-1 cadence, existing checkpoint never overwritten.
    assert "d.month in (1, 7)" in src
    assert "if not os.path.exists(path)" in src
    # Monthly census appended line-buffered; S6-10 endpoint fixed.
    assert 'open(ROWS, "a", buffering=1)' in src
    assert "date(2036, 7, 1)" in src
