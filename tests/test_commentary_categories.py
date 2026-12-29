"""Item 8 event-grain commentary: table coverage + wiring.

Categories/priority/delay/variants for every event type any
generator emits; spatial, GameSim and bulk all enrich from the one
table; reports carry counts + priority highlights; the watch feed
and PresentationSync consume priority/delay.  Lines are original:
no duplicate template strings anywhere in the table.
"""
import json
import os
import random
import re
import string
from types import SimpleNamespace as NS

import commentary_micro_events as cme

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _rich_ev(etype, **kw):
    ev = {"type": etype, "t": 100.0, "period": 2, "clock": 900.0,
          "home_score": 2, "away_score": 1,
          "home_team": "Home Club", "away_team": "Away Club",
          "team": "Home Club", "attacking_team": "Home Club",
          "scoring_team": "Home Club", "defending_team": "Away Club",
          "player": NS(id=1, full_name="Pat Player"),
          "passer": NS(id=2, full_name="Paul Passer"),
          "receiver": NS(id=3, full_name="Rob Receiver"),
          "shooter": NS(id=4, full_name="Sam Shooter"),
          "scorer": NS(id=4, full_name="Sam Shooter"),
          "goalie": NS(id=5, full_name="Gus Goalie"),
          "blocker": NS(id=6, full_name="Ben Blocker"),
          "interceptor": NS(id=7, full_name="Ian Interceptor"),
          "winner_player": NS(id=8, full_name="Wes Winner"),
          "winner": NS(id=8, full_name="Wes Winner"),
          "hitting_player": NS(id=9, full_name="Hal Hitter"),
          "target_player": NS(id=10, full_name="Tom Target"),
          "victim": NS(id=10, full_name="Tom Target"),
          "assists": [NS(id=11, full_name="Al Assist")],
          "infraction": "tripping", "minutes": 2, "kind": "controlled",
          "line": 2, "round": 1, "coach": "Coach Carter",
          "pairs": [("A One", "B Two")], "error": "boom",
          "completed": True,
          "passer_pos": (60.0, 42.5), "receiver_pos": (80.0, 42.5)}
    ev.update(kw)
    return ev


# ---------------------------------------------------------------- table
def test_table_coverage_clean():
    rep = cme.coverage_report()
    assert rep["problems"] == [], rep["problems"]
    assert rep["types"] >= 52
    assert rep["subtypes"] >= 100
    assert rep["variants"] >= 300


def test_every_engine_event_type_is_categorized():
    """Scan the three generators' emit sites: no type may fall
    outside the table (the misc fallback must never mask a gap)."""
    found = set()
    for fname in os.listdir(ROOT):
        if not fname.endswith(".py"):
            continue
        src = open(os.path.join(ROOT, fname)).read()
        found |= set(re.findall(r'_emit(?:_pbp)?\("([a-z_]+)"', src))
        found |= set(re.findall(r'_emit\("[a-z_]+" if [^ ]+ else '
                                r'"([a-z_]+)"', src))
    src = open(os.path.join(ROOT, "bulk_event_model.py")).read()
    found |= set(re.findall(r'"type": "([a-z_]+)"', src))
    missing = found - set(cme.CATEGORIES)
    assert not missing, f"uncategorized engine types: {missing}"
    assert {"goal", "pass", "penalty", "zone_entry", "faceoff",
            "shootout_goal", "milestone", "fight"} <= found


def test_priority_and_delay_ordering():
    def row(t):
        return cme.classify_event(_rich_ev(t))
    assert row("goal")["priority"] == 100
    assert row("goal")["priority"] > row("penalty")["priority"] \
        > row("pass")["priority"] > row("line_change")["priority"] \
        > row("skate")["priority"] == 0
    assert row("goal")["delay_s"] > row("save")["delay_s"] \
        > row("pass")["delay_s"] > 0
    for t in ("goal", "fight", "milestone", "period_end", "injury",
              "penalty_shot", "game_end"):
        assert row(t)["big"], t
    for t in ("pass", "line_change", "zone_entry", "faceoff",
              "chip_out", "regroup"):
        assert not row(t)["big"], t


def test_all_templates_render_with_known_placeholders():
    allowed = {"P", "R", "I", "S", "G", "B", "A", "T", "HT", "AT",
               "W", "V", "H", "inf", "min", "period", "HS", "AS",
               "kind", "text", "coach", "line", "round", "pairs",
               "repl", "err"}
    fmt = string.Formatter()
    for subtype, pool in cme._TEMPLATES.items():
        for tpl in pool:
            fields = {f for _l, f, _s, _c in fmt.parse(tpl) if f}
            assert fields <= allowed, (subtype, tpl, fields)
            assert "EHM" not in tpl
    for pool in cme._INFLIGHT_TEMPLATES.values():
        for tpl in pool:
            fields = {f for _l, f, _s, _c in fmt.parse(tpl) if f}
            assert fields <= allowed, tpl


def test_every_type_enriches_to_a_named_line():
    for etype in cme.CATEGORIES:
        if etype == "skate":
            continue
        ev = cme.enrich_event(_rich_ev(etype))
        assert ev["commentary"], etype
        assert "{" not in ev["commentary"], (etype, ev["commentary"])
        assert ev["commentary_category"] == \
            cme.CATEGORIES[etype][0], etype
        assert 0 < ev["commentary_priority"] <= 100, etype
        assert ev["commentary_delay_s"] > 0, etype
    skate = cme.enrich_event({"type": "skate", "t": 1})
    assert "commentary" not in skate


def test_deterministic_and_varied():
    ev = _rich_ev("pass")
    assert cme.enrich_event(dict(ev))["commentary"] == \
        cme.enrich_event(dict(ev))["commentary"]
    texts = set()
    for i in range(80):
        e = _rich_ev("pass", t=float(i * 37),
                     passer=NS(id=i, full_name=f"P{i}"),
                     receiver=NS(id=100 + i, full_name=f"R{i}"))
        texts.add(cme.enrich_event(e)["commentary"].split()[0])
    assert len(texts) >= 3  # variant pool actually rotates


def test_pass_subtype_geometry_and_outcomes():
    def sub(**kw):
        return cme.classify_event(_rich_ev("pass", **kw))["subtype"]
    assert sub(passer_pos=(60, 42), receiver_pos=(80, 42)) == \
        "tape_to_tape"
    assert sub(passer_pos=(30, 42), receiver_pos=(120, 42)) == \
        "stretch_pass"
    assert sub(passer_pos=(100, 10), receiver_pos=(105, 70)) == \
        "cross_ice_feed"
    assert sub(passer_pos=(150, 20), receiver_pos=(172, 42)) == \
        "seam_pass"
    assert sub(passer_pos=(100, 42), receiver_pos=(70, 42)) == \
        "drop_pass"
    assert sub(passer_pos=(60, 8), receiver_pos=(80, 10)) == \
        "board_feed"
    assert sub(completed=False, interceptor=None) == \
        "off_target"
    assert sub(completed=False,
               interceptor=NS(id=7, full_name="Ian")) == "intercepted"
    # In-flight spatial pass: attempt language, no asserted outcome.
    ev = cme.enrich_event(_rich_ev(
        "pass", completed=None, passer_pos=(30, 42),
        receiver_pos=(120, 42)))
    assert ev["subtype"] == "stretch_pass"
    assert "toward" in ev["commentary"] or "looking" in \
        ev["commentary"] or "aimed" in ev["commentary"]


def test_goal_strength_and_save_quality_subtypes():
    def gsub(**kw):
        return cme.classify_event(_rich_ev("goal", **kw))["subtype"]
    assert gsub(strength="pp") == "pp_goal"
    assert gsub(strength="sh") == "sh_goal"
    assert gsub(empty_net=True) == "empty_netter"
    assert gsub(period=4, strength="ev") == "ot_goal"
    def ssub(q):
        return cme.classify_event(
            _rich_ev("save", quality=q))["subtype"]
    assert ssub(0.16) == "robbery"
    assert ssub(0.10) == "desperation_stop"
    assert ssub(0.02) == "routine_stop"


def test_ledger_counts_highlights_persistence():
    led = cme.MicroEventLedger()
    for ev in (_rich_ev("goal", t=3000.0, period=3),
               _rich_ev("pass", t=10.0),
               _rich_ev("penalty", t=20.0),
               _rich_ev("game_start", t=0.0),
               {"type": "skate", "t": 5.0}):
        led.record(cme.enrich_event(dict(ev)))
    summ = led.summary()
    assert summ["total_lines"] == 4  # skate silent
    assert summ["by_category"]["scoring"] == 1
    texts = [h["text"] for h in summ["highlights"]]
    assert any("Sam Shooter" in t for t in texts)  # late goal kept
    assert not any("Puck drop" in t or "underway" in t
                   for t in texts)  # ceremony excluded
    rt = cme.MicroEventLedger.from_dict(
        json.loads(json.dumps(led.to_dict()))).summary()
    assert rt["total_lines"] == 4
    assert rt["by_category"] == summ["by_category"]
    assert [h["text"] for h in rt["highlights"]] == texts


def test_feed_summary_goals_never_crowded_out():
    events = [_rich_ev("penalty", t=float(i * 60), minutes=5)
              for i in range(30)]
    events.append(_rich_ev("goal", t=3500.0, period=3))
    events.append(_rich_ev("game_end", t=3600.0, period=3))
    feed = cme.feed_summary(events)
    types = [h["type"] for h in feed["highlights"]]
    assert "goal" in types and "game_end" in types
    ts = [h["t"] for h in feed["highlights"]]
    assert ts == sorted(ts)
    assert feed["total_lines"] == 32


# -------------------------------------------------------------- spatial
class _P:
    def __init__(self, i, pos, ovr=78):
        self.id = i; self.primary_position = pos
        self.full_name = f"P{i}"; self.overall = ovr
        self.skating = ovr; self.shooting = ovr; self.defense = ovr
        self.puck_control = ovr; self.faceoffs = ovr
        self.goaltending = ovr; self.jersey_number = i % 90 + 1


class _T:
    def __init__(self, name, base):
        self.team_name = name; self.roster = []; self.lineup = {}
        i = base
        for ln in range(1, 5):
            for role in ("LW", "C", "RW"):
                p = _P(i, role, 84 - ln * 2); i += 1
                self.roster.append(p); self.lineup[f"F{ln}_{role}"] = p
        for ln in range(1, 4):
            for role, key in (("LD", f"D{ln}_L"), ("RD", f"D{ln}_R")):
                p = _P(i, role, 82 - ln * 2); i += 1
                self.roster.append(p); self.lineup[key] = p
        g = _P(i, "G", 85); self.roster.append(g); self.lineup["G1"] = g


def test_spatial_game_fully_enriched():
    from spatial_hockey_engine import SpatialHockeySim
    sim = SpatialHockeySim(_T("Home", 0), _T("Away", 100), seed=7,
                           record_stats=False)
    sim.run_game()
    evs = [e for e in sim.event_log if e["type"] != "skate"]
    assert evs and all(e.get("commentary") for e in evs)
    assert all(e["type"] in cme.CATEGORIES for e in evs)
    assert all("{" not in e["commentary"] for e in evs)
    led = sim.micro_event_ledger.summary()
    assert led["total_lines"] == len(evs)
    goal_texts = [e["commentary"] for e in evs if e["type"] == "goal"]
    hl_texts = [h["text"] for h in led["highlights"]]
    for gt in goal_texts:
        assert gt in hl_texts
    # Subtype variety is real, not one label per family.
    pass_subs = {e["subtype"] for e in evs if e["type"] == "pass"}
    assert len(pass_subs) >= 4, pass_subs
    shot_subs = {e["subtype"] for e in evs if e["type"] == "shot"}
    assert len(shot_subs) >= 3, shot_subs


# ------------------------------------------------------------- GameSim
def test_gamesim_emit_pbp_enriches_all_types():
    from simulation import GameSim
    sim = object.__new__(GameSim)
    heard = []
    sim.pbp_listeners = [heard.append]
    sim.clock = 900; sim._period_length = 1200; sim.period = 2
    sim.home_score = 1; sim.away_score = 1
    sim.home_team = NS(team_name="Home Club")
    sim.away_team = NS(team_name="Away Club")
    sim._pbp_buffering = False; sim._pbp_tick_buffer = []
    sim._emit_pbp("penalty", player=NS(id=1, full_name="Pat"),
                  team="Home Club", minutes=2, infraction="hooking")
    sim._emit_pbp("faceoff", winner_player=NS(id=2, full_name="Wes"),
                  team="Away Club")
    sim._emit_pbp("skate", positions={})
    assert [e["type"] for e in heard] == ["penalty", "faceoff",
                                          "skate"]
    assert "Pat" in heard[0]["commentary"]
    assert heard[0]["commentary_category"] == "discipline"
    assert "Wes" in heard[1]["commentary"]
    assert "commentary" not in heard[2]
    summ = cme.ledger_summary(sim.micro_event_ledger)
    assert summ["total_lines"] == 2
    assert summ["by_category"] == {"discipline": 1, "stoppage": 1}
    # Headless: ledger still accumulates, nothing delivered.
    sim.pbp_listeners = []
    sim._emit_pbp("goal", shooter=NS(id=3, full_name="Sam"),
                  scoring_team="Home Club", assists=[],
                  strength="pp", empty_net=False)
    summ = cme.ledger_summary(sim.micro_event_ledger)
    assert summ["total_lines"] == 3
    assert any("Sam" in h["text"] for h in summ["highlights"])


# ----------------------------------------------------------------- bulk
def _bulk_team(name, base):
    def player(pid, pos):
        return NS(id=pid, primary_position=NS(name=pos), morale=70,
                  full_name=f"{name}{pid}",
                  overall_rating=lambda: 75,
                  **{a: 75 for a in (
                      "shooting", "passing", "discipline", "checking",
                      "defensive_awareness", "faceoffs",
                      "injury_proneness")})
    roster = ([player(base + i, p) for i, p in enumerate(
        ["LEFT_WING", "CENTER", "RIGHT_WING"] * 4)]
        + [player(base + 20 + i, p) for i, p in enumerate(
            ["LEFT_DEFENSE", "RIGHT_DEFENSE"] * 3)]
        + [player(base + 30, "GOALIE")])
    return NS(team_name=name, roster=roster, lineup={})


def test_bulk_events_enriched_and_report_block():
    from bulk_event_model import simulate_bulk_game
    import tactical_report as tr
    home, away = _bulk_team("H", 0), _bulk_team("A", 100)
    out = simulate_bulk_game(home, away, 2.8, 2.4,
                             rng=random.Random(7))
    evs = out["events"]
    assert evs and all(e.get("commentary") for e in evs)
    assert all(e["type"] in cme.CATEGORIES for e in evs)
    assert out["commentary"]["total_lines"] == len(evs)
    goals = [e for e in evs if e["type"] == "goal"]
    hl = [h["text"] for h in out["commentary"]["highlights"]]
    for g in goals:
        assert g["commentary"] in hl
    # Canonical entry naming: zone_entry with controlled/dump kind.
    entries = [e for e in evs if e["type"] == "zone_entry"]
    assert entries and all(e["kind"] in ("controlled", "dump")
                           for e in entries)
    # Live bulk path: commentary summary rides the game_result dict.
    rep = tr.attach_to_result({
        "home_team": home, "away_team": away,
        "home_score": out["score"][0], "away_score": out["score"][1],
        "generator": "bulk", "commentary": out["commentary"],
        "matchup_rows": out.get("matchups") or [],
        "team_stats": {home.team_name: out["sides"][home.team_name].team_stats,
                       away.team_name: out["sides"][away.team_name].team_stats}})
    assert rep["commentary"]["available"]
    assert rep["commentary"]["total_lines"] == len(evs)
    assert rep["commentary"]["highlights"]


def test_report_commentary_unavailable_is_honest():
    import tactical_report as tr
    rep = tr.build_report("H", "A", 1, 0)
    assert rep["commentary"]["available"] is False
    assert rep["commentary"]["highlights"] == []
    # Stored pre-commentary report + result commentary -> injected.
    result = {"home_team": "H", "away_team": "A", "home_score": 1,
              "away_score": 0, "tactical_report": rep,
              "commentary": {"total_lines": 3,
                             "by_category": {"scoring": 1},
                             "by_type": {"goal": 1},
                             "highlights": [{"t": 5, "period": 1,
                                             "clock": 1195,
                                             "type": "goal",
                                             "text": "Goal line."}]}}
    out = tr.report_from_game_result(result)
    assert out["commentary"]["available"]
    assert out["commentary"]["highlights"][0]["text"] == "Goal line."


# ------------------------------------------------- sync + watch surface
def test_presentation_sync_uses_priority_and_delay():
    from visualizer_engine import PresentationSync
    # Enriched delay governs dwell (2.0s table delay, queue-shrunk).
    sync = PresentationSync()
    sync.set_events([
        {"t": 0.0, "type": "pass", "commentary_priority": 30,
         "commentary_delay_s": 2.0},
        {"t": 0.1, "type": "pass", "commentary_priority": 30,
         "commentary_delay_s": 0.3},
    ])
    released_at = []
    wall = 0.0
    for _ in range(200):
        wall += 0.05
        _pt, rel = sync.advance(0.05, speed=1.0, max_t=100.0)
        released_at += [wall] * len(rel)
        if len(released_at) == 2:
            break
    assert len(released_at) == 2
    assert released_at[1] - released_at[0] >= 1.0
    # Priority >= 85 flushes the routine queue (injury is a
    # highlight only via the table; legacy set has no injury).
    sync = PresentationSync()
    sync.set_events([
        {"t": 0.0, "type": "pass", "commentary_priority": 30,
         "commentary_delay_s": 2.0},
        {"t": 0.5, "type": "pass", "commentary_priority": 30,
         "commentary_delay_s": 0.3},
        {"t": 1.0, "type": "injury", "commentary_priority": 87,
         "commentary_delay_s": 1.0},
    ])
    _pt, rel = sync.advance(0.05, speed=1.0, max_t=100.0)
    assert [e["type"] for e in rel] == ["pass"]
    for _ in range(40):
        _pt, rel = sync.advance(0.05, speed=1.0, max_t=100.0)
        if rel:
            break
    assert [e["type"] for e in rel] == ["pass", "injury"]


def test_watch_event_text_enriched_and_fallback():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from native_ui.screens.watch import _event_text, _plain_no_clock
    goal = cme.enrich_event(_rich_ev("goal", strength="pp"))
    text, big = _event_text(goal)
    assert big and "Sam Shooter" in _plain_no_clock(text)
    assert "1–2" in text  # away-home score suffix preserved
    pen = cme.enrich_event(_rich_ev("penalty"))
    text, big = _event_text(pen)
    assert "Pat Player" in _plain_no_clock(text) and not big
    change = cme.enrich_event(_rich_ev("line_change", kind="F"))
    text, big = _event_text(change)
    assert "Home Club" in _plain_no_clock(text) and not big
    # Legacy unenriched fallback unchanged.
    save = {"type": "save", "period": 1, "clock": 900,
            "goalie": NS(full_name="Felix Bell")}
    assert _plain_no_clock(_event_text(save)[0]) == \
        "Save — Felix Bell."
