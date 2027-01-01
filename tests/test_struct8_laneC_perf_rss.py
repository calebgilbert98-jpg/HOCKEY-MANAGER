"""Structural pass8 laneC permanent guards (REGRESSION_GUARDS.md).

Repeat classes: advance perf fixed by calibration/RNG drift (must be
value/RNG-stream identical -- paired fixture + larger held-out
multivariate fingerprint in qa_struct8_laneC/REPORT.md), RSS plateau
claimed from an incomplete run, perf cache returning a stale verdict.
Fast CI forms: daily_news helper coalescing equivalence (exact Player
fast path + duck-typed/raising fallbacks), potential_bands
_is_sanitized verdict-cache equivalence incl. mutation/type/list
identity, roster/salary identity-dedupe equivalence, waiver-sweep
id-precheck equivalence (duplicate same-id, subclass, id-less
element), season-year int fast path, RSS arm resumability contract.
"""
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _mk_player(pos=None, base=70):
    from game_classes import Player, PlayerPosition
    p = Player.__new__(Player)
    p.id = 424242
    p.primary_position = pos if pos is not None else PlayerPosition.CENTER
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


def test_daily_ovr_exact_player_and_duck_paths():
    import daily_news as dn
    from game_classes import Player
    # Fast-path premise: Player carries no ``overall`` attribute.
    assert not hasattr(Player, "overall")
    p = _mk_player()
    assert dn._ovr(p) == float(p.overall_rating())
    # Instance shadowing ``overall`` takes the original read.
    p.overall = 88.5
    assert dn._ovr(p) == 88.5
    p.overall = float("nan")
    assert dn._ovr(p) == 0.0  # non-finite, no rating fallback
    del p.overall
    # Duck-typed player-likes keep the original two-step read.
    assert dn._ovr(SimpleNamespace(overall=77)) == 77.0
    assert dn._ovr(SimpleNamespace(overall=None,
                                   overall_rating=lambda: 66)) == 66.0
    assert dn._ovr(SimpleNamespace()) == 0.0
    class Raising:
        @property
        def overall(self):
            raise RuntimeError("boom")
        def overall_rating(self):
            return 71
    assert dn._ovr(Raising()) == 71.0


def test_daily_helper_coalescing_equivalence():
    import daily_news as dn
    from game_classes import PlayerPosition
    assert dn._tname(SimpleNamespace(team_name="  Bruins ")) == "Bruins"
    assert dn._tname(SimpleNamespace(team_name="   ")) == "Unknown Team"
    assert dn._tname(SimpleNamespace()) == "Unknown Team"
    assert dn._tname(None) == "Unknown Team"
    assert dn._pot(SimpleNamespace(potential_grade=" b+ ")) == "B+"
    # Original quirk preserved: str(None) -> "NONE", not "".
    assert dn._pot(SimpleNamespace(potential_grade=None)) == "NONE"
    assert dn._pot(SimpleNamespace()) == ""
    assert dn._pos(SimpleNamespace(
        primary_position=PlayerPosition.CENTER)) == \
        PlayerPosition.CENTER.value
    assert dn._pos(SimpleNamespace(primary_position=None)) == ""
    # Original quirk preserved: no .value -> str(pp) fallback.
    assert dn._pos(SimpleNamespace(primary_position="C")) == "C"
    assert dn._pos(SimpleNamespace()) == ""
    c = SimpleNamespace(years_remaining=3)
    assert dn._contract_years_left(SimpleNamespace(contract=c)) == 3
    c2 = SimpleNamespace(years_remaining=None, contract_years_left=2)
    assert dn._contract_years_left(SimpleNamespace(contract=c2)) == 2
    assert dn._contract_years_left(
        SimpleNamespace(contract=None, contract_years_left=5)) == 5
    assert dn._contract_years_left(SimpleNamespace()) == 99
    st = SimpleNamespace(goals=3, assists=4, games_played=10)
    p = SimpleNamespace(stats=st)
    assert (dn._g(p), dn._a(p), dn._gp(p), dn._pts(p)) == (3, 4, 10, 7)
    p2 = SimpleNamespace(stats=None, goals=1, assists=2, games_played=3)
    assert (dn._g(p2), dn._a(p2), dn._gp(p2)) == (1, 2, 3)
    assert dn._g(SimpleNamespace()) == 0
    assert dn._unavailable(SimpleNamespace(is_injured=True)) is True
    assert dn._unavailable(SimpleNamespace(
        is_injured=False, games_remaining_injured=0,
        ir_status="LTIR", suspension_games_remaining=0)) is True
    assert dn._unavailable(SimpleNamespace(
        is_injured=False, games_remaining_injured=0,
        ir_status="None", suspension_games_remaining=0)) is False
    assert dn._unavailable(SimpleNamespace()) is False


def _sanitized_band():
    import potential_bands as pb
    return {"v": pb.BAND_VERSION, "low": 60.0, "high": 80.0,
            "center": 70.0, "mu": 0.5, "sigma": 0.24, "trend": 0.0,
            "score_ema": 0.0, "pub_mu": 0.5, "pub_trend": 0.0,
            "pub_score_ema": 0.0, "years": 1, "pub_years": 1,
            "reasons": [], "pub_reasons": [], "history": [],
            "seeded_age": 20, "seeded_from": "B", "last_key": ""}


def test_is_sanitized_verdict_cache_equivalence():
    import potential_bands as pb
    band = _sanitized_band()
    assert pb._is_sanitized(band) is True
    assert pb._is_sanitized(band) is True  # cache hit, same verdict
    # Scalar mutation must miss and recompute.
    band["mu"] = 0.123456  # not round(,4)-clean
    assert pb._is_sanitized(band) is False
    band["mu"] = 0.5
    assert pb._is_sanitized(band) is True
    # Type mutation (int -> float years) must not hit the cache.
    band["years"] = 1.0
    assert pb._is_sanitized(band) is False
    band["years"] = 1
    # Replacing a list field with a non-list must miss.
    band["reasons"] = "nope"
    assert pb._is_sanitized(band) is False
    band["reasons"] = []
    assert pb._is_sanitized(band) is True
    # Mutating list contents does not change the verdict.
    band["history"].append({"x": 1})
    assert pb._is_sanitized(band) is True
    # Non-dict / missing keys / dict subclass take the slow path.
    assert pb._is_sanitized(None) is False
    assert pb._is_sanitized({}) is False
    class BandDict(dict):
        pass
    assert pb._is_sanitized(BandDict(_sanitized_band())) is True
    # Cache is bounded.
    assert len(pb._SANITIZED_CACHE) <= pb._SANITIZED_CACHE_MAX


def test_effective_ceiling_no_copy_equivalence():
    import potential_bands as pb
    band = _sanitized_band()
    p = SimpleNamespace(potential_band=band)
    assert pb.effective_ceiling(p) == \
        band["low"] + band["mu"] * (band["high"] - band["low"])
    assert pb.effective_ceiling(SimpleNamespace(potential_band=None)) \
        is None
    assert pb.effective_ceiling(SimpleNamespace()) is None


def test_identity_dedupe_equivalence():
    import roster_limits as rl
    import salary_cap_system as sc
    a, b, c = object(), object(), object()
    assert rl._unique_players([a, b, a, c, b]) == [a, b, c]
    assert rl._unique_players([]) == []
    assert rl._unique_players(None) == []
    team = SimpleNamespace(roster=[a, b, a], ahl_roster=[b, c, c])
    roster, ahl = sc._unique_roster_players(team)
    assert roster == [a, b] and ahl == [c]
    team2 = SimpleNamespace(roster=None, ahl_roster=None)
    assert sc._unique_roster_players(team2) == ([], [])


def test_roster_predicate_equivalence():
    import roster_limits as rl
    from game_classes import PlayerPosition
    assert rl.is_emergency_filler(
        SimpleNamespace(emergency_filler=True)) is True
    assert rl.is_emergency_filler(SimpleNamespace()) is False
    good = SimpleNamespace(
        contract=SimpleNamespace(years_remaining=2), is_injured=False,
        season_ineligible=False, ir_status="None")
    assert rl.has_active_contract(good) is True
    assert rl.is_available(good) is True
    assert rl.has_active_contract(SimpleNamespace()) is False
    assert rl.is_available(SimpleNamespace()) is False
    hurt = SimpleNamespace(
        contract=SimpleNamespace(years_remaining=2), is_injured=True,
        ir_status="None")
    assert rl.is_available(hurt) is False
    assert rl._pos_group(SimpleNamespace(
        primary_position=PlayerPosition.GOALIE)) == "G"
    assert rl._pos_group(SimpleNamespace(
        primary_position=PlayerPosition.DEFENSE)) == "D"
    assert rl._pos_group(SimpleNamespace(
        primary_position=PlayerPosition.CENTER)) == "F"
    # Plain-string positions (packs/imports) normalize like the
    # enum: a string "G" goalie must not default to forward, or he
    # becomes an emergency-skater fill (roster_limits _take_from).
    assert rl._pos_group(SimpleNamespace(primary_position="G")) == "G"
    assert rl._pos_group(
        SimpleNamespace(primary_position="GOALIE")) == "G"
    assert rl._pos_group(SimpleNamespace(primary_position="LD")) == "D"
    assert rl._pos_group(SimpleNamespace()) == "F"


def test_season_year_int_fast_path():
    import salary_cap_system as sc
    assert sc._season_year_or_current(2028) == 2028
    assert sc._season_year_or_current("2028") == 2028
    assert sc._season_year_or_current(2028.9) == 2028
    assert sc._season_year_or_current(True) == 1


def test_waiver_sweep_id_precheck_equivalence():
    """_execute_waiver_claim sweep: duplicate same-id objects and
    subclass elements are removed exactly as the eq scan did;
    id-less elements fall back to the original scan."""
    from game_classes import Player
    from game_manager import GameManager

    def mk(pid, team_name="Old Club"):
        p = Player.__new__(Player)
        p.id = pid
        p.team_name = team_name
        p.on_waivers = True
        p.first_name, p.last_name = "Wire", f"Man {pid}"
        return p

    class SubPlayer(Player):
        pass

    player = mk(7)
    dupe = mk(7)                      # same id, different object
    sub = SubPlayer.__new__(SubPlayer)
    sub.id = 7
    sub.team_name = "Old Club"
    sub.on_waivers = True
    other = mk(9)
    idless = SimpleNamespace(name="not a player")
    old = SimpleNamespace(
        team_name="Old Club", roster=[other, dupe], ahl_roster=[sub],
        prospects=[idless, player])
    claimant_roster = []
    claimant = SimpleNamespace(
        team_name="New Club", roster=claimant_roster, ahl_roster=[],
        prospects=[],
        add_player=lambda p: claimant_roster.append(p))
    bystander = SimpleNamespace(
        team_name="Far Club", roster=[mk(11)], ahl_roster=[],
        prospects=[])
    gm = GameManager.__new__(GameManager)
    gm.league = SimpleNamespace(
        teams=[old, claimant, bystander], free_agents=[dupe, mk(13)])
    gm.current_date = None
    news = []
    gm.add_news = lambda text, *a, **k: news.append(text)
    gm._execute_waiver_claim(player, claimant)
    assert player.team_name == "New Club" and not player.on_waivers
    assert news
    assert old.roster == [other]
    assert old.ahl_roster == []
    assert old.prospects == [idless]
    assert claimant_roster == [player]
    assert player.team_name == "New Club"
    assert len(bystander.roster) == 1
    assert [p.id for p in gm.league.free_agents] == [13]


def test_rss_arm_resumability_contract():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    src = open(os.path.join(
        root, "qa_struct6_laneC", "rss_slope6.py")).read()
    # Workspace checkpoints (survive VM restart), Jan/Jul cadence,
    # auto-resume from latest, 2036-07-01 endpoint (end of season 10).
    assert "checkpoints" in src and "ckpt_" in src
    assert "2036, 7, 1" in src
    assert "sorted(glob.glob" in src
    assert "rss_rows.jsonl" in src
