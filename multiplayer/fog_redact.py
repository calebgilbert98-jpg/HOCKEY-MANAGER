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

Known limits (see PD-25 report): derived containers that snapshot
true values as scalars (decision_journal OVR-at-decision,
trade_market, revolutionary_state, preseason_predictions, inbox /
tactics / club_finances of rival clubs) are NOT scrubbed by this
prototype; a promoted client would sim from belief, not truth.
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
    "shoot_pass_tendency", "hitting_tendency",
    # goalie
    "goaltending", "positioning", "reflexes", "glove_hand",
    "stick_side", "rebound_control", "breakaway_skill",
    # misc sim-read numerics with no public card value
    "team_chemistry", "line_chemistry",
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
    "last_chat": "",
    "playing_time_concern": 0,
}

_TEAM_PRIVATE_KEYS = ("scout_synthesis", "scout_shortlist",
                      "scout_watches")


def enabled_from_env() -> bool:
    return os.environ.get(ENV_FLAG, "").strip().lower() in (
        "1", "true", "yes", "on")


class FogRedactError(ValueError):
    """Redaction could not be proven; caller must not send the view."""


def _is_player_row(node: Any) -> bool:
    return (isinstance(node, dict)
            and "id" in node
            and "first_name" in node
            and "last_name" in node
            and "primary_position" in node
            and ("potential_grade" in node
                 or "true_potential_grade" in node))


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
    if "potential" in row and isinstance(
            row["potential"], (int, float)):
        row["potential"] = cap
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
    for key in ("morale", "happiness"):
        if key in row and isinstance(row[key], (int, float)):
            row[key] = _morale_band_centre(row[key])

    contract = row.get("contract")
    if isinstance(contract, dict):
        if contract.get("no_trade_list"):
            contract["no_trade_list"] = []
        for key in ("pending_extension_salary",
                    "pending_extension_years",
                    "pending_extension_base_salary"):
            if contract.get(key):
                contract[key] = 0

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

    # Fog-off leagues display truth by design; redacting them would
    # change the game the league chose. League rules ride the save.
    rules = save_data.get("league_rules")
    if isinstance(rules, dict) and rules.get("fog_of_war") is False:
        return copy.deepcopy(save_data)
    view = copy.deepcopy(save_data)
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
    while stack:
        node = stack.pop()
        if id(node) in seen:
            continue
        if isinstance(node, dict):
            seen.add(id(node))
            if _is_player_row(node) and node.get("id") not in own_ids:
                _redact_row(node, viewer_team, viewer_name)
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
