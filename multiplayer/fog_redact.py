# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""PD-25 PROTOTYPE: per-viewer fog redaction of MP snapshots.

Status: decision-prep prototype, DEFAULT OFF. Nothing here runs unless
the host is constructed with ``fog_redact=True`` or the environment
variable ``PUCK_MP_FOG_REDACT=1`` is set. Caleb/Chris have not decided
whether fog is a trusted-league display rule or a server-enforced
information boundary; this module exists so that decision can be made
against working code and measured costs, not speculation.

What it does (when enabled)
---------------------------
Given the serialized save-data dict the host would broadcast to every
client verbatim, produce the view for ONE viewer club:

* The viewer's own organization (roster/AHL/prospects) is untouched --
  own players are exact in the fog display contract.
* Every other player row anywhere in the graph (other clubs, free
  agents, draft/undrafted/re-entry pools, fantasy-draft pool, embedded
  copies) has its sealed fields replaced with the viewer's *belief*,
  materialized host-side with the same functions the UI displays
  (scouting_profiles.belief_overall / displayed_attribute /
  perceived_potential_grade, potential_bands public track):
    - true attributes -> displayed_attribute() belief values
    - true_potential_grade -> viewer's perceived grade
    - potential / peak_rating -> consensus/perceived grade cap
    - potential_band -> public (pub_*) track only, re-anchored on the
      displayed consensus grade; sealed mu/sigma/center/seeded_from
      (which names the true grade) are gone
    - potential_info (per-attribute ceilings) -> None
    - hidden_gem / generational_goalie -> False
    - development_arc -> "standard", pedigree_floor -> ""
    - scout_belief_grades -> only the viewer's own entry
    - mesh_form/mesh_streak -> 0, morale/happiness -> word-band centre
    - relationships/promise/last_chat -> blanked
    - contract no_trade_list / pending-extension terms -> blanked
  Rows are stamped ``_fog_redacted`` + ``_fog_belief_overall`` +
  ``_fog_belief_confidence`` so the client's belief reads return the
  materialized belief instead of fogging it a second time
  (scouting_profiles checks the stamp; unstamped players -- every
  single-player and flag-off game -- take the original path).
* Other clubs' private scouting containers (scout_synthesis,
  scout_shortlist, scout_watches) are blanked; the top-level
  scouting_reports (which serialize only the HOST club's reports) are
  kept only for the host club's own view; entry-draft boards and
  fantasy strategies keep only the viewer's entry.
* The save integrity fingerprint (which binds true attributes) is
  dropped, so client validation passes as legacy-with-warning. The
  view is
  stamped ``fog_redacted_for`` so a redacted fallback can never be
  mistaken for canonical truth (promotion must refuse/warn -- that
  policy is part of the pending decision, not implemented here).

Derived containers (v97 prep extension, still flag-off): rival-club
private containers (inbox, tactics/modules, line matchups,
club_finances, budgets, board confidence, season mandate/meeting,
dynamics/dressing-room, lc_auditions, analytics identity/games,
parity state), league derived scalars (decision_journal snap.ovr ->
viewer belief, trade_market ask/bids, preseason_predictions
strength, ai_gm_security, ufa_considerations rival offers,
revolutionary_state personalities/grudges/memory/pipeline) and
host-private top-level state (career_data, contract/trade
negotiations, inbox_messages, pending_sessions,
recently_viewed_players, training_programs, waiver_claims,
settings, rng seed/state) are scrubbed to restore-safe blanks or
belief values. INVENTORY in DERIVED_INVENTORY below classifies every
top/league/team container in the snapshot build path
(save_load_system.create_save_data/_serialize_league/_serialize_team)
as scrubbed / public-by-display / listed-residual.

Promotion: a redacted view is belief, not truth. promotion_guard()
refuses promotion from it unless the caller explicitly accepts
belief-sim (allow_belief_sim=True); redact_save_data() refuses to
derive a *different* viewer's view from an already-redacted view
(double-fog / wrong-club belief). See PD-25 report for the price.
"""
from __future__ import annotations

import copy
import os
import random
from types import SimpleNamespace
from typing import Any, Dict, Optional

ENV_FLAG = "PUCK_MP_FOG_REDACT"

#: Attribute fields the fog display contract shows as scout belief for
#: non-own players (player_profile Technical/Mental/Physical groups +
#: overall_rating inputs + tendencies/personality the sim reads).
#: Materializing belief for exactly these keeps the card identical
#: while removing the exact values a client could otherwise read.
ATTRIBUTE_FIELDS = (
    # technical
    "shooting", "shooting_accuracy", "shooting_power", "wristshot",
    "slapshot", "one_timer", "backhand", "deflections", "passing",
    "passing_accuracy", "passing_creativity", "puck_handling",
    "stickhandling", "deking", "offensive_positioning",
    "defensive_positioning", "faceoffs", "faceoff_wins", "first_pass",
    "breakout_passes", "puck_protection", "loose_puck", "pokecheck",
    # mental
    "vision", "hockey_iq", "anticipation", "decision_making",
    "offensive_awareness", "off_the_puck", "defensive_awareness",
    "consistency", "important_matches", "leadership", "creativity",
    "determination", "composure", "confidence", "focus",
    "pressure_player", "teamwork", "discipline", "flair",
    "work_ethic", "coachability", "adaptability",
    # physical
    "skating", "acceleration", "speed", "agility", "balance",
    "strength", "stamina", "endurance", "durability",
    "injury_proneness", "aggressiveness", "checking", "bodycheck",
    "shot_blocking", "forechecking", "screen_shots", "work_rate",
    "shoot_pass_tendency", "hitting_tendency", "shooting_tendency",
    "puck_control",
    # goalie
    "goaltending", "positioning", "reflexes", "glove_hand",
    "stick_side", "rebound_control", "breakaway_skill",
    # misc sim-read numerics with no public card value
    "team_chemistry", "line_chemistry",
    # hidden personality numerics (ambition/personality_blend are
    # public labels in the UI; these exact values are not shown)
    "loyalty", "selfishness", "base_controversy", "controversy",
)

#: Sealed scalar fields replaced outright (see module docstring).
_SEALED_RESETS = {
    "hidden_gem": False,
    "generational_goalie": False,
    "development_arc": "standard",
    "pedigree_floor": "",
    "mesh_form": 0.0,
    "mesh_streak": 0,
    "potential_info": None,
    "relationships": {},
    "promise_made": "",
    "promise_date": "",
    "fallout": None,
    "fallout_seen": None,
    "fallout_past": None,
    "last_chat": "",
    "playing_time_concern": 0,
    # derived-from-truth / private row state (v97 prep)
    "camp_ratings": [],
    "camp_avg": 0.0,
    "camp_standout": False,
    "personality_twist": "",
    "transfer_requested": False,
    "offseason_program": None,
    "scout_tier": None,
    "scout_tier_by": None,
    # v102 lane D adversarial pass: exact private row state that
    # rode the whole-__dict__ serialization unscrubbed.
    # position_familiarity is shown only on the owning club's
    # development screen; controversy/reputation histories are
    # trails of sealed numerics; season_goal/goalie_temperament
    # are own-card private state.
    "position_familiarity": {},
    "controversy_history": [],
    "reputation_history": [],
    "season_goal": None,
    "goalie_temperament": "",
}

#: Dynamic sealed keys a system may have stamped onto a player row
#: (whole __dict__ rides the save). fog_integrity.SEALED_KEYS names
#: the same truth for decision logs; true_potential_grade and
#: peak_rating are belief-replaced in _redact_row, the rest must
#: not ride a rival view at all. Deleted, not zeroed: absence is
#: the pre-stamp state every consumer already handles via getattr.
_SEALED_DELETE_KEYS = (
    "true_overall", "true_ovr", "sealed_overall", "overall_rating",
    "true_potential", "hidden_potential", "true_attributes",
    "sealed_attributes", "potential_cap", "true_ceiling",
    "ceiling_rating", "floor_rating", "_true_attr",
)

_TEAM_PRIVATE_KEYS = ("scout_synthesis", "scout_shortlist",
                      "scout_watches")


def enabled_from_env() -> bool:
    return os.environ.get(ENV_FLAG, "").strip().lower() in (
        "1", "true", "yes", "on")


_PLAIN_ATOMIC = (str, int, float, bool, type(None))


def _plain_copy(obj, _memo=None):
    """Deep copy of plain snapshot data, ~2x copy.deepcopy.

    The snapshot graph is dict/list/tuple + atomic scalars (signed
    data-only envelope); deepcopy's per-object dispatch/reduce
    probing was the largest single cost in redact_save_data
    (profiled lane D v97: deepcopy > _redact_row). Shared
    references stay shared (memo by id, like deepcopy) so the
    graph walk still redacts a shared row once. Anything non-plain
    falls back to copy.deepcopy with the same memo.
    """
    if _memo is None:
        _memo = {}
    t = type(obj)
    if t is dict:
        i = id(obj)
        hit = _memo.get(i)
        if hit is not None:
            return hit
        out = {}
        _memo[i] = out
        for k, v in obj.items():
            out[k] = _plain_copy(v, _memo)
        return out
    if t is list:
        i = id(obj)
        hit = _memo.get(i)
        if hit is not None:
            return hit
        out = []
        _memo[i] = out
        out.extend(_plain_copy(v, _memo) for v in obj)
        return out
    if t is tuple:
        return tuple(_plain_copy(v, _memo) for v in obj)
    if t in _PLAIN_ATOMIC:
        return obj
    return copy.deepcopy(obj, _memo)


class FogRedactError(ValueError):
    """Redaction could not be proven; caller must not send the view."""


def _is_player_row(node: Any) -> bool:
    if not (isinstance(node, dict)
            and "id" in node
            and "first_name" in node
            and "last_name" in node
            and "primary_position" in node):
        return False
    if "potential_grade" in node or "true_potential_grade" in node:
        return True
    # Adversarial (v102): a trimmed embedded copy carrying exact
    # attributes but no grade keys must not escape the walk.
    # Attribute-bearing identity rows are player rows; staff rows
    # carry role, not primary_position, so this cannot misfire on
    # them.
    attrs = sum(1 for k in ATTRIBUTE_FIELDS
                if isinstance(node.get(k), (int, float))
                and not isinstance(node.get(k), bool))
    return attrs >= 3 or "potential" in node \
        or "peak_rating" in node or "potential_band" in node


def _row_shim(row: Dict[str, Any]):
    """Duck-typed player for the belief functions, from a save row."""
    shim = SimpleNamespace()
    shim.__dict__.update(row)
    pos = row.get("primary_position")
    if isinstance(pos, str):
        try:
            from game_classes import PlayerPosition
            shim.primary_position = PlayerPosition[pos]
        except Exception:
            pass
    shim.full_name = "%s %s" % (row.get("first_name", ""),
                                row.get("last_name", ""))

    def _overall(_row=row, _shim=shim):
        from game_classes import Player
        return Player.overall_rating(_shim)
    shim.overall_rating = _overall
    return shim


def _team_shim(team_row: Optional[Dict[str, Any]]):
    if not isinstance(team_row, dict):
        return None
    staff = []
    for s in team_row.get("staff") or []:
        if not isinstance(s, dict):
            continue
        member = SimpleNamespace()
        member.__dict__.update(s)
        role = s.get("role")
        if isinstance(role, str):
            member.role = SimpleNamespace(name=role)
        staff.append(member)
    return SimpleNamespace(
        team_name=team_row.get("team_name", ""),
        staff=staff,
        roster=[], ahl_roster=[], prospects=[],
        scouting_reports={},
    )


def _morale_band_centre(v: Any) -> int:
    try:
        v = float(v)
    except (TypeError, ValueError):
        return 70
    for floor, centre in ((80, 90), (60, 70), (40, 50), (20, 30)):
        if v >= floor:
            return centre
    return 10


def _redact_row(row: Dict[str, Any], viewer_team, viewer_name: str):
    import potential_bands as pb
    import scouting_profiles as sp

    shim = _row_shim(row)
    consensus = str(row.get("potential_grade") or "").strip().upper()
    perceived = ""
    belief_ovr = None
    confidence = None
    try:
        perceived = sp.perceived_potential_grade(
            shim, team=viewer_team) or ""
    except Exception:
        perceived = ""
    try:
        belief_ovr = float(sp.belief_overall(shim, team=viewer_team))
        confidence = float(sp.belief_confidence(shim, team=viewer_team))
    except Exception:
        belief_ovr = float(sp.belief_prior_mu(shim))
        confidence = 0.55

    # Attribute belief, batched: fogged_value's formula (bias +
    # z*sigma*1.7, same scout eye/viewings) but ONE seeded Random
    # per player drawing in ATTRIBUTE_FIELDS order, instead of one
    # Random seeding per attribute. Exact-parity displayed_attribute
    # measured ~15ms/row (~3min/viewer on a 12k-player league --
    # snapshot_busy would freeze the host); batch draws are the same
    # distribution, seeded-stable per (scout, player), and the card
    # the client renders from materialized values is self-consistent.
    # Trade-off: redacted-league card noise differs from the noise
    # the same scout shows in a trusted league.
    try:
        jpa, sid = sp.team_scout(viewer_team)
        viewings = sp._report_viewings(shim, viewer_team)
        sigma, _k, bias_sd = sp._belief_params(jpa, viewings)
        bias = sp._bias_gauss(sid) * bias_sd * 0.7
    except Exception:
        sid, sigma, bias = "league-book", 5.5, 0.0
    rng = random.Random("belief-attr-batch-%s-%s"
                        % (sid, row.get("id")))
    for key in ATTRIBUTE_FIELDS:
        if key in row and isinstance(row[key], (int, float)) \
                and not isinstance(row[key], bool):
            believed = row[key] + bias + rng.gauss(0.0, 1.0) \
                * sigma * 1.7
            row[key] = max(1, min(97, int(round(believed))))

    grade_for_cap = perceived or consensus or "C"
    row["true_potential_grade"] = grade_for_cap
    cap = int(round(pb.grade_cap(grade_for_cap)))
    if row.get("potential") is not None:
        # Numeric potential -> grade cap. Dict-form potential is a
        # serialized PlayerPotential: per-attribute exact ceilings
        # (skating_potential etc., set by player_development_system
        # on real players). It rode verbatim before v102 -- the
        # single largest sealed leak in the prototype. Collapse
        # to the same cap int; restore treats int as the common
        # case.
        row["potential"] = cap
    for key in _SEALED_DELETE_KEYS:
        row.pop(key, None)
    if "peak_rating" in row:
        row["peak_rating"] = max(cap, int(round(belief_ovr)))

    band = row.get("potential_band")
    if isinstance(band, dict):
        centre = pb.grade_cap(consensus or grade_for_cap)
        half = pb.band_half_width(int(row.get("age") or 25),
                                  str(row.get("primary_position"))
                                  in ("GOALIE", "G"))
        pub_mu = band.get("pub_mu", 0.5)
        row["potential_band"] = {
            "v": band.get("v", 1),
            "low": centre - half, "high": centre + half,
            "center": centre, "mu": pub_mu,
            "sigma": 0.24, "years": band.get("pub_years", 0),
            "trend": band.get("pub_trend", 0.0),
            "score_ema": band.get("pub_score_ema", 0.0),
            "reasons": list(band.get("pub_reasons") or []),
            "history": [],
            "pub_mu": pub_mu,
            "pub_trend": band.get("pub_trend", 0.0),
            "pub_score_ema": band.get("pub_score_ema", 0.0),
            "pub_years": band.get("pub_years", 0),
            "pub_reasons": list(band.get("pub_reasons") or []),
            "seeded_age": band.get("seeded_age", row.get("age")),
            "seeded_from": consensus or grade_for_cap,
            "last_key": "",
        }

    beliefs = row.get("scout_belief_grades")
    if isinstance(beliefs, dict):
        row["scout_belief_grades"] = (
            {viewer_name: beliefs[viewer_name]}
            if viewer_name and viewer_name in beliefs else {})

    for key, value in _SEALED_RESETS.items():
        if key in row:
            row[key] = copy.deepcopy(value)
    if "intended_archetype" in row:
        row["intended_archetype"] = row.get("archetype", "")
    for key in ("morale", "happiness", "reputation"):
        if key in row and isinstance(row[key], (int, float)):
            row[key] = _morale_band_centre(row[key])

    contract = row.get("contract")
    if isinstance(contract, dict):
        if contract.get("no_trade_list"):
            contract["no_trade_list"] = []
        # One-transaction NTC waiver destination is a private
        # approval between player and owning club.
        if contract.get("ntc_waiver_for"):
            contract["ntc_waiver_for"] = ""
        for key in ("pending_extension_salary",
                    "pending_extension_years",
                    "pending_extension_base_salary"):
            if contract.get(key):
                contract[key] = 0

    if isinstance(row.get("draft_ranking"), (int, float)):
        # Media ranking is derived from true attributes; the fog
        # draft board sorts by it, so rank by viewer belief instead.
        row["draft_ranking"] = round(belief_ovr, 2)
    row["_fog_redacted"] = True
    row["_fog_belief_overall"] = round(belief_ovr, 2)
    row["_fog_belief_confidence"] = round(confidence, 4)


def redact_save_data(save_data: Dict[str, Any],
                     viewer_team_name: Optional[str]
                     ) -> Dict[str, Any]:
    """Return a deep-copied per-viewer view of ``save_data``.

    ``viewer_team_name=None`` is the spectator view: no organization
    is the viewer's own, so every player is belief-materialized.
    Raises FogRedactError on malformed input -- fail closed, never
    return the unredacted dict.
    """
    if not isinstance(save_data, dict):
        raise FogRedactError("save data is not a dict")
    league = save_data.get("league")
    if not isinstance(league, dict) \
            or not isinstance(league.get("teams"), list):
        raise FogRedactError("save data has no league.teams")

    if "fog_redacted_for" in save_data:
        # A redacted view holds ONE club's belief. Re-deriving
        # another viewer's view from it would double-fog and serve
        # the wrong club's belief as that club's own exact rows.
        # Fail closed: promotion from belief is promotion_guard()'s
        # explicit decision, never a silent re-redaction.
        if save_data.get("fog_redacted_for") == viewer_team_name:
            return _plain_copy(save_data)
        raise FogRedactError(
            "cannot derive viewer %r fog view from a view redacted "
            "for %r; the truth holder must serve it"
            % (viewer_team_name, save_data.get("fog_redacted_for")))
    # Fog-off leagues display truth by design; redacting them would
    # change the game the league chose. League rules ride the save.
    rules = save_data.get("league_rules")
    if isinstance(rules, dict) and rules.get("fog_of_war") is False:
        return _plain_copy(save_data)
    view = _plain_copy(save_data)
    teams = view["league"]["teams"]
    viewer_row = None
    own_ids = set()
    for team in teams:
        if not isinstance(team, dict):
            continue
        if viewer_team_name and \
                team.get("team_name") == viewer_team_name:
            viewer_row = team
            for bucket in ("roster", "ahl_roster", "prospects"):
                for row in team.get(bucket) or []:
                    if isinstance(row, dict) and "id" in row:
                        own_ids.add(row["id"])
    if viewer_team_name and viewer_row is None:
        raise FogRedactError(
            "viewer team %r not in league" % (viewer_team_name,))
    viewer_team = _team_shim(viewer_row)
    viewer_name = viewer_team_name or ""

    # Whole-graph walk: embedded player-row copies (fantasy pool,
    # draft_classes, retired snapshots, ...) redact too. Memoized so
    # a row shared by reference is processed once.
    seen = set()
    stack = [view]
    redacted = 0
    belief_by_id = {}
    while stack:
        node = stack.pop()
        if id(node) in seen:
            continue
        if isinstance(node, dict):
            seen.add(id(node))
            if _is_player_row(node) and node.get("id") not in own_ids:
                _redact_row(node, viewer_team, viewer_name)
                belief_by_id[node.get("id")] = \
                    node.get("_fog_belief_overall")
                redacted += 1
                continue  # row internals need no further walk
            stack.extend(node.values())
        elif isinstance(node, (list, tuple)):
            seen.add(id(node))
            stack.extend(node)

    for team in teams:
        if not isinstance(team, dict) \
                or team.get("team_name") == viewer_team_name:
            continue
        for key in _TEAM_PRIVATE_KEYS:
            if key in team:
                team[key] = {} if key != "scout_shortlist" else []

    # Top-level scouting_reports serialize only the host club's
    # reports (save_load_system._serialize_scouting_reports).
    if viewer_team_name != view.get("user_team"):
        if "scouting_reports" in view:
            view["scouting_reports"] = {}
    clubs = view.get("club_scouting_reports")
    if clubs:
        view["club_scouting_reports"] = {
            name: reports for name, reports in clubs.items()
            if name == viewer_team_name}
    # Scout region assignments are keyed by scout id across clubs.
    assignments = view.get("scout_region_assignments")
    if isinstance(assignments, dict) and viewer_row is not None:
        own_staff = {str(s.get("id")) for s in
                     viewer_row.get("staff") or []
                     if isinstance(s, dict)}
        view["scout_region_assignments"] = {
            k: v for k, v in assignments.items()
            if str(k) in own_staff}
    elif isinstance(assignments, dict):
        view["scout_region_assignments"] = {}

    session = view["league"].get("entry_draft_session")
    if isinstance(session, dict) \
            and isinstance(session.get("boards"), dict):
        session["boards"] = (
            {viewer_name: session["boards"][viewer_name]}
            if viewer_name in session["boards"] else {})
    fantasy = view["league"].get("fantasy_draft_session")
    if isinstance(fantasy, dict) \
            and isinstance(fantasy.get("strategies"), dict):
        fantasy["strategies"] = (
            {viewer_name: fantasy["strategies"][viewer_name]}
            if viewer_name in fantasy["strategies"] else {})

    _scrub_derived(view, viewer_name, own_ids, belief_by_id)
    view["fog_redacted_for"] = viewer_name or None
    view["fog_redacted_rows"] = redacted
    # Drop the integrity fingerprint: the original binds true
    # attributes (shipping it fails client validation and is a
    # guessing oracle), and re-stamping over ~12k rows costs
    # seconds per viewer for tamper-evidence the signed envelope
    # already provides on the wire. The client fallback file is a
    # local PDSS envelope either way; validate_save_data treats a
    # missing block as legacy-with-warning.
    view.pop("integrity", None)
    return view


# ---------------------------------------------------------------------------
# Derived-container inventory + scrub (v97 prep, flag still default OFF)
# ---------------------------------------------------------------------------
#: Classification of every container in the MP snapshot build path
#: (save_load_system.create_save_data -> _serialize_league ->
#: _serialize_team/_serialize_player/_serialize_staff; net_host strips
#: mp tokens + rng before encode). "scrubbed" = blanked/belief-valued
#: for non-viewer clubs below; "public" = shown to every club in the
#: UI / league record by design; "residual" = listed, not scrubbed,
#: with the reason -- these are the remaining decision price.
DERIVED_INVENTORY = {
    # player rows (whole __dict__ rides; see ATTRIBUTE_FIELDS/_SEALED_RESETS)
    "player_row.attributes+potential+band": "scrubbed: belief-materialized",
    "player_row.camp_ratings/camp_avg/draft_ranking": "scrubbed: blank/belief",
    "player_row.potential dict-form (PlayerPotential ceilings)": "scrubbed: collapsed to perceived-grade cap int (v102; rode verbatim before)",
    "player_row dynamic sealed keys (true_overall/ceiling_rating/...)": "scrubbed: deleted if present (v102)",
    "player_row.position_familiarity/controversy+reputation history/season_goal": "scrubbed: blank (v102)",
    "player_row.contract.ntc_waiver_for": "scrubbed: blank (v102)",
    "embedded gradeless attribute row": "scrubbed: _is_player_row widened to attribute-bearing rows (v102)",
    "player_row.loyalty/selfishness/controversy/puck_control": "scrubbed: belief noise",
    "player_row.ambition/personality_blend/traits/clutch_tags": "public: UI labels",
    "player_row.stats/season_history/recent_game_grades": "public: performance record",
    "player_row.condition/game_energy/squad_status": "public: fitness/usage",
    "staff_row.attributes (rival + free_agent_staff)": "residual: staff card shows exact attrs in UI today; fogging staff is a display-contract decision, not done here",
    "coach_carousel staff rows": "residual: same staff display contract",
    # rival team containers
    "team.inbox": "scrubbed: []",
    "team.tactics/tactics_modules/line_matchups": "scrubbed: restore-safe blanks (identity re-seed)",
    "team.club_finances/player_budget/bonus_spent/board_confidence": "scrubbed: None/0/70 neutral (ensure_finances backfills)",
    "team.season_mandate/meeting/checkin contexts": "scrubbed: {}",
    "team.dynamics_log/dressing_room/lc_auditions": "scrubbed: []/{}",
    "team.analytics_identity/analytics_games/_parity_state": "scrubbed: neutral/[]/{}",
    "team.scout_synthesis/scout_shortlist/scout_watches": "scrubbed: blanked (prototype)",
    "team.fan_sentiment": "scrubbed: word-band centre",
    "team.owner_meeting_cooldown_until/team_talk_log": "scrubbed: ''/[] (PD-21 anti-farm timing is club-private)",
    "team.lineup": "public: dressed lines are observable; pre-game exact lines are a listed residual if Caleb wants them private",
    "team.draft_picks/salary_cap_info/retained_salary": "public: cap/pick ledger shown league-wide",
    "team.gm_profile/gm_name/mp_gm_name": "public: identity; mp_gm_token stripped by net_host/save layer",
    "team.staff_budget": "public: market-tier league rule",
    # league containers
    "league.decision_journal snap.ovr": "scrubbed: viewer belief (pot=consensus grade, public)",
    "league.trade_market listings ask_points/bids": "scrubbed: rival asks/bids removed, viewer's kept; cooldowns kept (timing only)",
    "league.preseason_predictions strength": "scrubbed: rank kept, strength dropped (derived from true rosters)",
    "league.ai_gm_security": "scrubbed: viewer's entry only",
    "league.ufa_considerations offers": "scrubbed: rival offers removed, viewer's kept",
    "league.revolutionary_state": "scrubbed: personalities/grudges/memory/pipeline/async blanked, expansion kept (public)",
    "league.entry_draft_session.boards": "scrubbed: viewer's board only (prototype)",
    "league.fantasy_draft_session.strategies": "scrubbed: viewer's only (prototype); pool rows belief-redacted by graph walk",
    "league.trade_blocks": "public: announced block",
    "league.standings/ahl_*/schedule/results": "public: league record",
    "league.draft_history/grades/recap, history_engine, retired_players": "public: historical record (grades are post-draft media grades)",
    "league.rivalries/media_*/news": "public: narrative surface",
    "league.salary_cap_system": "residual: market comps are league aggregates; per-player comp rows, if added, would need belief pricing",
    "league.universe_pack": "public: provenance manifest",
    "league.prospect_world_pool": "scrubbed: unowned prospect rows belief-redacted by graph walk (lane E v102), same as draft/undrafted pools",
    # top-level (host-club private unless noted)
    "scouting_reports/scout_region_assignments": "scrubbed: host/viewer only (prototype)",
    "career_data/contract_negotiations/trade_negotiations": "scrubbed: {} / [] (host-private; viewer==host keeps)",
    "inbox_messages/pending_sessions/recently_viewed_players": "scrubbed: [] (host-private)",
    "training_programs/waiver_claims/settings": "scrubbed: {}/[] (host choices + pending claims are private)",
    "rng_seed/rng_state": "scrubbed: None (already stripped client-bound by save layer; defence in depth)",
    "integrity": "scrubbed: dropped (prototype; binds true attributes)",
    "game_results/schedule/news_stories/league_history/narrative_ledger": "public: league record; game player_ratings are performance, not attributes",
    "draft_classes/player_stats_history/team_stats_history": "public/residual: embedded player rows redact by graph walk; stat history is performance record",
    "shot_charts": "residual: shot locations are observable events; no attribute scalars known",
    "media_storylines": "residual: narrative text may quote belief/consensus; free-text leak cannot be scrubbed structurally",
    "news_stories/inbox text (own)": "residual: free text generated host-side may mention sealed facts in prose; structural scrub cannot prove prose clean",
}

_RIVAL_TEAM_BLANKS = {
    "inbox": [],
    "tactics": {},
    "tactics_modules": {},
    "line_matchups": {"F": [None] * 4, "D": [None] * 3},
    "club_finances": None,
    "player_budget": 0,
    "bonus_spent": 0,
    "board_confidence": 70.0,
    "board_expectation": None,
    "season_mandate": {},
    "season_meeting_context": {},
    "checkin_context": {},
    "dynamics_log": [],
    "dressing_room": {},
    "lc_auditions": {},
    "analytics_games": [],
    "_parity_state": {},
    "analytics_identity": {"quality": 35, "philosophy": 30.0,
                           "baseline": 30.0, "prev_gm_name": ""},
    "fan_sentiment_trail": [],
    "owner_meeting_cooldown_until": "",
    "team_talk_log": [],
}

_HOST_PRIVATE_TOP = {
    "career_data": {},
    "contract_negotiations": {},
    "trade_negotiations": [],
    "inbox_messages": [],
    "pending_sessions": [],
    "recently_viewed_players": [],
    "training_programs": {},
    "waiver_claims": [],
    "settings": {},
}


def _scrub_derived(view, viewer_name, own_ids, belief_by_id):
    """Blank/belief-value derived containers (see DERIVED_INVENTORY).

    Every blank is restore-safe: _restore_team/_restore_league treat
    missing/empty as old-save defaults (finances/tactics re-seed).
    """
    league = view.get("league") or {}
    for team in league.get("teams") or []:
        if not isinstance(team, dict) \
                or team.get("team_name") == viewer_name:
            continue
        for key, blank in _RIVAL_TEAM_BLANKS.items():
            if key in team:
                team[key] = copy.deepcopy(blank)
        if isinstance(team.get("fan_sentiment"), (int, float)):
            team["fan_sentiment"] = _morale_band_centre(
                team["fan_sentiment"])

    # Decision journal: snap.ovr is true overall at decision time.
    journal = league.get("decision_journal")
    if isinstance(journal, list):
        for entry in journal:
            if not isinstance(entry, dict):
                continue
            for asset in entry.get("assets") or []:
                if not isinstance(asset, dict):
                    continue
                snap = asset.get("snap")
                if not isinstance(snap, dict) or "ovr" not in snap:
                    continue
                try:
                    pid = int(asset.get("player_id"))
                except (TypeError, ValueError):
                    pid = None
                if pid is not None and pid in own_ids:
                    continue
                belief = belief_by_id.get(pid)
                snap["ovr"] = int(round(belief)) if belief else 0

    # Trade market: ask_points is the seller's true valuation; bids
    # are rival clubs' private offers. Keep the viewer's own.
    market = league.get("trade_market")
    if isinstance(market, dict):
        listings = []
        for listing in market.get("listings") or []:
            if not isinstance(listing, dict):
                continue
            listing = dict(listing)
            if listing.get("seller") != viewer_name:
                listing["ask_points"] = 0
            listing["bids"] = [
                b for b in listing.get("bids") or []
                if isinstance(b, dict) and b.get("team") == viewer_name]
            listings.append(listing)
        market["listings"] = listings
        market["shortlist_nudges"] = {}

    predictions = league.get("preseason_predictions")
    if isinstance(predictions, dict):
        for row in predictions.values():
            if isinstance(row, dict):
                row.pop("strength", None)

    security = league.get("ai_gm_security")
    if isinstance(security, dict):
        league["ai_gm_security"] = (
            {viewer_name: security[viewer_name]}
            if viewer_name in security else {})

    considerations = league.get("ufa_considerations")
    if isinstance(considerations, list):
        for cons in considerations:
            if isinstance(cons, dict):
                cons["offers"] = [
                    o for o in cons.get("offers") or []
                    if isinstance(o, dict)
                    and o.get("team_name") == viewer_name]

    revolutionary = league.get("revolutionary_state")
    if isinstance(revolutionary, dict):
        for key in ("memory", "cap", "commissioner", "pipeline",
                    "async_mp"):
            if key in revolutionary:
                revolutionary[key] = None
        for key in ("gm_personalities", "grudges"):
            if key in revolutionary:
                revolutionary[key] = {}

    # Host-private top level: only the host club's own view keeps it.
    if viewer_name != view.get("user_team"):
        for key, blank in _HOST_PRIVATE_TOP.items():
            if key in view:
                view[key] = copy.deepcopy(blank)
    # RNG stream/seed must never ride a client view (save layer
    # already strips client-bound; a provider that forgot must not
    # leak deterministic futures through the fog path either).
    view["rng_seed"] = None
    view["rng_state"] = None


# ---------------------------------------------------------------------------
# Promotion guard: belief-sim is an explicit decision, never silent
# ---------------------------------------------------------------------------
def promotion_guard(save_data, *, allow_belief_sim=False):
    """May a client promote to host from this save/view?

    Returns {ok, belief_sim, redacted_for, redacted_rows, warning}.
    A fog-redacted view sims from the promoting club's belief for
    every rival (attributes, potential, tactics, finances all
    belief/blank), and cannot serve other clubs' fog views at all
    (redact_save_data refuses). ok=False unless the caller passes
    allow_belief_sim=True -- the league's explicit acceptance that
    the promoted host's belief becomes canonical truth.
    """
    if not isinstance(save_data, dict) \
            or "fog_redacted_for" not in save_data:
        return {"ok": True, "belief_sim": False,
                "redacted_for": None, "redacted_rows": 0,
                "warning": ""}
    rows = save_data.get("fog_redacted_rows") or 0
    warning = (
        "This state is a fog-redacted view for %r (%s rival rows at "
        "scout belief, rival tactics/finances blanked). Promoting "
        "from it sims from belief, not truth, and that belief "
        "becomes canonical for the league; other clubs' fog views "
        "cannot be derived from it. Prefer the original host's "
        "truth state." % (save_data.get("fog_redacted_for"), rows))
    return {"ok": bool(allow_belief_sim), "belief_sim": True,
            "redacted_for": save_data.get("fog_redacted_for"),
            "redacted_rows": rows, "warning": warning}


def sealed_audit(view, viewer_team_name):
    """Structural leak list for a redacted view ([] = clean).

    Checks the invariants the adversarial test greps for: every
    non-own player row stamped, sealed resets applied, rival
    private containers blank, journal/market/prediction scalars
    belief-or-blank, rng/integrity absent. Free-text prose and
    staff attributes are DERIVED_INVENTORY residuals, not checked.
    """
    leaks = []
    if not isinstance(view, dict):
        return ["view is not a dict"]
    if view.get("rng_seed") is not None \
            or view.get("rng_state") is not None:
        leaks.append("rng seed/state present")
    if "integrity" in view:
        leaks.append("integrity fingerprint present")
    league = view.get("league") or {}
    own_ids = set()
    for team in league.get("teams") or []:
        if isinstance(team, dict) \
                and team.get("team_name") == viewer_team_name:
            for bucket in ("roster", "ahl_roster", "prospects"):
                for row in team.get(bucket) or []:
                    if isinstance(row, dict):
                        own_ids.add(row.get("id"))
    seen, stack = set(), [view]
    while stack:
        node = stack.pop()
        if id(node) in seen:
            continue
        if isinstance(node, dict):
            seen.add(id(node))
            if _is_player_row(node) and node.get("id") not in own_ids:
                if not node.get("_fog_redacted"):
                    leaks.append("unstamped rival row id=%r"
                                 % (node.get("id"),))
                if node.get("hidden_gem") \
                        or node.get("generational_goalie"):
                    leaks.append("sealed flag set id=%r"
                                 % (node.get("id"),))
                if node.get("potential_info") is not None:
                    leaks.append("potential_info present id=%r"
                                 % (node.get("id"),))
                if isinstance(node.get("potential"), dict):
                    leaks.append("dict-form potential ceilings "
                                 "present id=%r" % (node.get("id"),))
                for key in _SEALED_DELETE_KEYS:
                    if key in node:
                        leaks.append("sealed key %s present id=%r"
                                     % (key, node.get("id")))
                if node.get("position_familiarity"):
                    leaks.append("position_familiarity present "
                                 "id=%r" % (node.get("id"),))
                contract = node.get("contract")
                if isinstance(contract, dict) \
                        and contract.get("ntc_waiver_for"):
                    leaks.append("ntc_waiver_for present id=%r"
                                 % (node.get("id"),))
                band = node.get("potential_band")
                if isinstance(band, dict) and band.get("history"):
                    leaks.append("band history present id=%r"
                                 % (node.get("id"),))
                continue
            stack.extend(node.values())
        elif isinstance(node, (list, tuple)):
            seen.add(id(node))
            stack.extend(node)
    for team in league.get("teams") or []:
        if not isinstance(team, dict) \
                or team.get("team_name") == viewer_team_name:
            continue
        for key in ("inbox", "dynamics_log", "analytics_games"):
            if team.get(key):
                leaks.append("rival %s.%s not blank"
                             % (team.get("team_name"), key))
        for key in ("tactics", "tactics_modules", "season_mandate",
                    "dressing_room", "lc_auditions",
                    "scout_synthesis", "scout_watches"):
            if team.get(key):
                leaks.append("rival %s.%s not blank"
                             % (team.get("team_name"), key))
        if team.get("club_finances"):
            leaks.append("rival %s.club_finances present"
                         % (team.get("team_name"),))
    market = league.get("trade_market")
    if isinstance(market, dict):
        for listing in market.get("listings") or []:
            if isinstance(listing, dict) \
                    and listing.get("seller") != viewer_team_name \
                    and listing.get("ask_points"):
                leaks.append("trade_market rival ask_points present")
            for bid in (listing.get("bids") or []) \
                    if isinstance(listing, dict) else []:
                if isinstance(bid, dict) \
                        and bid.get("team") != viewer_team_name:
                    leaks.append("trade_market rival bid present")
    predictions = league.get("preseason_predictions")
    if isinstance(predictions, dict):
        for name, row in predictions.items():
            if isinstance(row, dict) and "strength" in row:
                leaks.append("preseason strength present for %r"
                             % (name,))
    return leaks
