# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Scoring-balance tuning knobs shared by both sim engines.

One decision, two fidelities: GameSim (simulation.py) and AdvancedGameSim
(quick_sim.py) apply the SAME decisions below; each applies them at its own
shot-resolution gate. Never two copies of a decision.

Knobs (2026-09-28, Muck's direction: nudge OT rate toward the NHL ~23% and
goalie SV% slightly toward .900):
  - BASE_SAVE_TUNE: multiplicative goal-level gate applied at each engine's
    base save calculation (see retune note at the constant).
  - tie_late_factor(): "protect the point" is real hockey -- tied in the 3rd
    with under 10:00 left, both teams trade chances for structure. Applied on
    the xG/shot-chance gate (finishing), own channel, never overrides agreed
    math. Manufactures the regulation ties the NHL's OT rate expects.

Perf: pure arithmetic, called per shot. No state, no I/O.
Kill switch: TIE_LATE_XG_MULT=1.0 disables tie-late tightening;
BASE_SAVE_TUNE is the calibrated default level (see below).

Scoring Rate slider (2026-12-23, Caleb): one user-facing multiplier,
stored per save game (league.scoring_rate / game_manager.scoring_rate)
with settings.json as the new-game default. 100% = calibrated NHL
target (~3.02 GPG/team, modern NHL). Every engine applies it exactly ONCE, after
its final personal grade clamp -- an explicit user override of the
protected envelope, never part of the calibrated conversion chain and
never double-applied in the shared decision layer:
  - GameSim: post-clamp goal probability (simulation.py)
  - AdvancedGameSim/quick: post-grade-clamp shot chance (quick_sim.py)
  - Lightweight: goal expectation before the score draw (game_manager.py)
Watched games (spatial_hockey_engine) do NOT read the rate yet: they play
at the calibrated level whatever the slider says.
Multiplayer: the host's save carries the rate in every STATE_SYNC
snapshot; clients cannot change it locally.
"""

# Retuned 2026-12-23 (Caleb: scoring a bit low): 0.95 -> 1.01.
# Generated-league GameSim at slider 100%: 2.539 GPG/team at 0.95
# (256g), 2.572 at 1.00 (256g), 2.711 at 1.03 (256g) -- 1.01 splits
# the last two toward the 2.58-2.65 band (SE ~0.07 at 256g). Protected grade
# clamps untouched; the personal clamp stays the final calibrated
# step and the slider remains the only post-clamp override.
# Empirical re-check: qa_scoring_slider.py --calibrate.
# AdvGS level parity (2026-12-23): AdvancedGameSim previously ran
# ~2.17 GPG at 100% vs GameSim ~2.645. Fatigue unification (shared
# pool/curve), D11 shot_fate wiring, consistency wiring, the AdvGS
# penalty scale fix, its 0.285 shot-volume gate and mesh
# ADVGS_MISS_LEVEL=0.62 brought it to 2.641 GPG / 26.3 SOG vs
# GameSim 2.672 / 28.5 (256g, same league/game seeds, slider 100%);
# slider 85%: 2.289 vs 2.281, 115%: 2.770 vs 2.867 (128g). The slider
# still applies exactly once per engine, post-clamp; the AdvGS level
# lives in its volume/fate inputs, never in a second slider pass.
# Re-check: qa_advgs_parity.py --calibrate.
BASE_SAVE_TUNE = 1.01

TIE_LATE_WINDOW_SECONDS = 600
TIE_LATE_XG_MULT = 0.80

# Score-state volume (Slice C, 2026-12-23): the tie-late xG factor
# above is clamp-absorbed in GameSim (measured: 0.80 -> 0.35 at a
# 900s window moved OT only 13.3% -> 14.1% at 128g, GPG identical --
# the personal grade clamp eats the conversion cut). Real score
# effects live on VOLUME: leading teams shell, trailing teams push,
# and tied-late teams protect the point. Both engines apply this on
# their shot-volume gate (GameSim OZ gate, AdvGS event-type gate),
# which is also what compresses margins toward the NHL ~22-23% OT
# rate. Mean-preserving-ish by construction (trailing push mirrors
# leading shell), so the calibrated GPG level / scoring slider are
# untouched; the tied-late cut is the only net-negative term and it
# applies to a small slice of game time.
SCORE_STATE_VOLUME = {
    # period -> (leading_by_1, trailing_by_1, leading_by_2plus,
    #            trailing_by_2plus)
    # Beta11 laneB: pairs are now ~mean-preserving (pair means
    # 1.01-1.03, was 1.01/1.025/1.075-1.085) and the P3 ratio is
    # 1.49/1.64 (was 1.69/1.89). The old table claimed
    # "mean-preserving-ish" but was not: at GameSim's ^1.75 exponent
    # P3 trailing-by-1 volume was 1.69 vs leading 0.68 (pair mean
    # 1.19), inflating GameSim level ~+0.1 GPG/t vs bulk while
    # compressing margins (1-goal 52-56% vs bulk 40%, OT coarse
    # 29.3%). Margin compression is kept; the free goals are not.
    1: (0.98, 1.04, 0.96, 1.07),
    2: (0.94, 1.10, 0.91, 1.14),
    3: (0.82, 1.22, 0.77, 1.27),
}
# Beta11 laneB: tied-late 0.35 (0.16 at GameSim ^1.75) manufactured
# regulation ties far beyond protect-the-point hockey and was the
# other half of coarse OT 29.3% / SO 16%. 0.55/0.88 still tightens.
TIED_LATE_VOLUME_MULT = 0.55    # tied, 3rd, <10:00: protect the point
TIED_THIRD_VOLUME_MULT = 0.88   # tied, 3rd, >=10:00: mild caution

# Power-play chance quality (Slice C): PP chances grade against a
# discounted contest (the kill box concedes the outside; the goalie
# moves across on seam plays). GameSim used 0.60 (5v4) / 0.48 (5v3);
# PP% sat at 12.3% with 1.25 PP SOG/opp (NHL ~1.8 at ~13% conv).
# Deepening the discount grades more PP looks A/B -- conversion
# still runs through the protected personal clamp, no PP ceiling.
# AdvGS applies the same discount to its grade contest on the PP.
# 0.35/0.25 -> 0.09/0.08 (2026-12-24 shot-volume/PP lane): at
# anchor 0.76 PP% was 17.7 with PP SOG/opp already ~2.0 (NHL
# ~1.8) -- PP volume was fine, PP chance QUALITY was not (conv/
# SOG 9.1% vs NHL ~11.7%). Deepening the contest discount grades
# PP looks A/B; pooled PP% 20.3 (4x164g GameSim). AdvGS applies
# sqrt of this, so its PP lift is smaller by construction.
# RE-ANCHOR 2026-12-24: PP% 16.7 pooled 328g post-deflation
# (finishers -5 vs goalies -3); deepen 0.09->0.05 / 0.08->0.045.
# 2026-12-29: raised to 0.26. Season PP% was 33 at 0.05, 29.3 at 0.12 and
# 29.1 at 0.20 (NHL 21.6), so grading had stopped mattering.
# 2026-12-30: PP% fixed through shot volume instead (simulation
# PP_SHOT_GATE_MULT 0.90->0.60: PP SOG/opp 2.54->1.76, PP% 20.5).
# The values below are the current ones; everything above is history.
PP_CONTEST_MULT = 0.26
PP_CONTEST_MULT_5V3 = 0.14
# PP scenario relief (Slice C): the man advantage is scheme relief
# in the personal-ceiling sense -- seam passes and a moving goalie
# lift a mid finisher's ceiling toward (never past) the protected
# envelope max via ceiling_scenario_mult's existing 1.5 cap.
PP_SCENARIO_LIFT = 1.50  # at ceiling_scenario cap; PP% 13.5 target ~20


def draw_team_goals(expectation, rng=None):
    """One team's goal total: Poisson(expectation), capped at 8.

    Re-soak: the rounded-normal draw (sigma 1.55) put 12.2% shutouts
    vs NHL ~6-7% -- a normal's left tail at 0 is far fatter than a
    goal process's. Poisson at mean 2.59: P(0)=7.5%, sd 1.61 (vs
    normal 1.55), tie rate essentially unchanged in Monte Carlo.
    Never raises; garbage expectation -> 0.
    """
    import math as _math
    import random as _random
    _r = rng or _random
    try:
        lam = float(expectation)
    except Exception:
        return 0
    if lam != lam or lam <= 0:
        return 0
    lam = min(lam, 8.0)
    # Knuth: fine at hockey lambdas (<= ~5).
    limit = _math.exp(-lam)
    k = 0
    p = 1.0
    while True:
        p *= _r.random()
        if p <= limit:
            return min(k, 8)
        k += 1
        if k > 12:
            return 8


def star_scoring_weight(overall, shooting=50, passing=50,
                        offensive_awareness=50, is_forward=True,
                        kind="goal"):
    """Lightweight-path goal/assist distribution weight for one skater.

    Re-soak: Art Ross 84, zero 100-pt seasons. The old weight
    (overall/100, forwards x1.5) made a 92-ovr star only ~1.2x as
    likely to record a point as a 76-ovr depth forward -- real top
    lines take a far larger share (ice time + PP1 + talent). Weight
    is exponential in an offensive blend (overall + shooting for
    goals, passing for assists): 92 vs 76 is ~2.9x before the
    forward factor. Pure arithmetic, never raises.
    """
    import math as _math
    try:
        ovr = float(overall)
        skill = float(shooting if kind == "goal" else passing)
        oa = float(offensive_awareness)
    except Exception:
        ovr, skill, oa = 75.0, 50.0, 50.0
    eff = 0.55 * ovr + 0.30 * skill + 0.15 * oa
    # /34 (2026-12-24): /30 + GPG 2.71-2.79 gave Art Ross 121-129 in
    # the verification soak; flattening one step plus the lightweight
    # base-goals cut brings the leader toward ~110-120 without
    # returning to the flat 84-point leader of the old linear weight.
    # /16 (Lane-3): /34 gave Art Ross 70.9 mean (range 63-79, zero
    # 100-pt) over 8 lightweight seasons at GPG 2.358 -- starved
    # vs NHL 110-135, confirming playtest 73/70. Top weight share
    # was ~8.5%; /16 roughly doubles star-vs-depth ratio.
    # /14 (2026-12-24 P0 lane, production-form 8 seasons): /16 gave
    # Art Ross 115.1 (105-134, in NHL band) but only 2.9 100-pt
    # players/season (2-4) vs NHL 5-12 and 0.38 50-goal scorers --
    # top end too thin below the leader. /14 thickens ranks 2-10
    # without moving team GPG (distribution only).
    # RE-ANCHOR 2026-12-24: centre 72 -> 68 with deflated attributes
    # (share ratios unchanged; keeps weights off the clamps).
    # /16 (2026-12-29 retarget): at 3.0 GPG + longer touch chains
    # /14-15 gave Ross ~135/Rocket ~64 vs NHL 121/52.
    w = _math.exp((eff - 68.0) / 16.0)
    if is_forward:
        w *= 1.35
    return max(0.02, min(8.0, w))


def score_state_volume_mult(period, seconds_left, score_diff):
    """Shot-volume multiplier for a team by score state.

    ``score_diff`` is from the shooting team's perspective
    (positive = leading). Regulation only; OT/playoff sudden death
    is untouched (period >= 4 -> 1.0). Never raises.
    """
    try:
        per = int(period)
        diff = int(score_diff)
        if per >= 4:
            return 1.0
        if diff == 0:
            if per == 3:
                if float(seconds_left) < TIE_LATE_WINDOW_SECONDS:
                    return TIED_LATE_VOLUME_MULT
                return TIED_THIRD_VOLUME_MULT
            return 1.0
        lead1, trail1, lead2, trail2 = SCORE_STATE_VOLUME.get(
            max(1, min(3, per)), SCORE_STATE_VOLUME[3])
        if diff == 1:
            return lead1
        if diff == -1:
            return trail1
        return lead2 if diff > 1 else trail2
    except Exception:
        return 1.0


def tie_late_factor(period, seconds_left, home_score, away_score):
    """Return the xG multiplier for tie-game late tightening.

    0.80 when tied in the 3rd with under 10:00 remaining, else 1.0.
    Never raises; garbage in -> 1.0 out.
    """
    try:
        if (int(period) == 3
                and float(seconds_left) < TIE_LATE_WINDOW_SECONDS
                and int(home_score) == int(away_score)):
            return TIE_LATE_XG_MULT
        return 1.0
    except Exception:
        return 1.0

# ---------------------------------------------------------------------------
# Scoring Rate slider
# ---------------------------------------------------------------------------
SCORING_RATE_MIN = 0.70
SCORING_RATE_MAX = 1.40
SCORING_RATE_DEFAULT = 1.00
# Calibrated league level at 100% (empirical, qa_scoring_slider.py).
# RETARGET 2026-12-29: 2.60 (2010s NHL) -> 3.02 (2024-25 NHL: 3.01
# GPG/team, 28.1 SOG, SV .900, PP 21.6%, OT 20.7%, standings
# 116-52, Art Ross 121, Rocket 52). Year playtest at old target:
# 2.58 GPG, Ross 91, Rocket 41, spread 136-47, OT 21.1% (OT was
# already NHL-correct; the job is raising scoring WITHOUT losing
# the tie rate -- score-state volume + parity compression carry it).
SCORING_TARGET_GPG = 3.02

# Per-engine level anchors (S1 recal 2026-12-23): slider 100% must mean
# ~2.62 GPG/team on the REAL generated (Small-DB) population. Prior
# calibration used the synthetic balance_validate population (goalies
# ~9.5 ovr weaker), so GameSim ran 2.05 and AdvGS 2.48 on real rosters
# at 100%. Volume/xG levers are clamp-absorbed by the protected grade
# envelope; the anchor rides the same post-clamp site as the slider
# (exactly once), so slider % stays relative to the NHL target.
# 1.35 -> 1.27 (Sprint1 parity re-soak 2026-12-24): full-detail league
# season seed707 ran GPG 2.785 / Art Ross 144 / SV .887 vs quick same
# seed 2.549 / 98 / .917, despite isolated GameSim ~2.44-2.53 -- the
# in-league talent/context amplification is real, so the league-level
# anchor (not the protected grade envelope) absorbs it. Predicted
# full GPG ~2.63, SV ~.894; Art Ross concentration remains a separate
# red (deployment/shooter share), not hidden by this cut. Trade-off:
# isolated/watched GameSim scoring drops ~6% (~2.31-2.38 GPG).
# 1.03 -> 0.87 -> 0.76 (2026-12-24 event-engine season anchor lane,
# qa_event_season.py production form _simulate_game_full_batch,
# paired leagues/seeds, 2 x 246 games = 15.4 g/team): at 1.03 pooled
# GPG/tm 3.273 (3.435/3.112), SV .903, PP 22.1%, OT 18.1%, SOG/tm
# 32.9 -- clear miss vs band 2.35-2.85 (lightweight season 2.623
# PASS, same harness form). NO season degradation in the event
# engine by 15 g/team (pooled 82g 3.171 -> 246g 3.273; injured/team
# only ~1.0-1.4 vs lightweight 2.11), so do not project lightweight
# degradation onto it. At 0.87 pooled GPG 2.964 (3.004/2.923), SV
# .915, PP 20.6%, OT 21.3%, SOG 33.5: response is sub-proportional
# (anchor -15.5%, goals -9.5%, elasticity ~0.6 -- tied/late push,
# volume +1.8%, more OT), still above band. 0.76 projects 2.74 at
# elasticity 0.6 and 2.59 at elasticity 1.0, both in band.
# Trade-offs named, not hidden: PP% falls below NHL ~21 (PP lift is
# a separate constant), SV rises above band top .920 (SOG volume
# ~33.5 vs NHL ~29-30 is the driver, not conversion), Art Ross pace
# (leader 27/31 pts at 15.4 g/team at 0.87) stays high --
# concentration is deployment/share, not level. Watched
# (high-fidelity) games share this anchor; checked post-tune in the
# same lane (archive/docs_2026-12/NUMBERS_LEDGER.md).
# PARITY RERUN 2026-12-25 (post-deflation/re-anchor/archetype/PP-unit,
# qa_sim_truth paired bulk256/quick128/watched64 + coarse season-form
# 2x164g): at 0.76 watched GPG 2.297/SV .926/OT 15.6% and coarse
# season-form GPG 2.456/PP 14.0/SV .924 -- both forms low, so the
# shared anchor (not an HF-only factor) moves 0.76 -> 0.86 (+13%).
# Quick at 1.10 ran GPG 3.203/PP 28.4 (PP units now dress in quick);
# ADVGS anchor 1.10 -> 0.89 (-19%). Bulk season-form GPG 2.647 PASS,
# lightweight base unchanged. Confirm run in archive/docs_2026-12/NUMBERS_LEDGER.md.
# Confirm iter1 at 0.86: watched 2.445/PP 21.8/SV .918/OT 20.3,
# quick (0.89) 2.660/22.6/.915/24.2 -- quick PASS, watched still
# under band and coarse form was the clearer low signal, so
# GameSim 0.86 -> 0.89 for iter2 (elasticity measured ~0.5).
# 2027-01-01, 0.93 -> 1.04 with the shot gate 0.279 -> 0.309, for the same
# NHL target of 3.02. Career games (_simulate_game_full_batch in careers
# from the wizard, both changes measured together):
#   gate .279 anchor .93   230 games  GPG 2.45  SOG 25.6  SV .904  PP 18%
#   gate .32  anchor .98   660 games  GPG 2.87  SOG 29.4  SV .902  PP 20%
#   gate .33  anchor 1.00  224 games  GPG 3.14  SOG 30.1  SV .895  PP 22%
# and, once form stopped sitting at its floor (mesh_system._expected_points):
#   gate .309 anchor .98   300 games  GPG 2.82  SOG 28.7  SV .902  PP 21%
#   gate .309 anchor 1.04  140 games  GPG 3.01  SOG 28.3  SV .894  PP 22%
# Three whole seasons at 1.04 (qa_season_soak.py, seeds 31 to 33, 3,900
# games) ran 3.08, 3.13 and 3.20, so 1.04 -> 1.00.
# Measure with careers, never with copies of clubs played over and over.
# Before that: 2026-12-30 hot-conversion confirm+tune: candE (BG 1.12/PP gate 0.613/OZ 0.279/anchor 0.97) season-form pooled 1536g (seeds 101/202+303/404 x384) GPG 3.128/SOG 30.2/PPO 2.88/PP 22.6%/PPG 0.650/SV .8998/OT 22.6 -- hot vs bulk 2.977/21.7/.902, NHL target 3.02; fresh seeds alone 3.184 (matches 3yr soak 3.16-3.27, so soak heat was this path). PP conv/SOG 12.4% ~NHL, heat is broad conversion -> anchor lever, PP gate untouched. Paired pooled: 0.945 -> 3.053/21.9/.9028 (still hot), 0.93 -> GPG 2.993/SOG 30.1/PPO 2.91/PP 22.0/PPG 0.639/SV .9044/OT 24.0 (OT rises as scoring falls, residual). Prior: 0.85->0.925 PP/SOG lane; 2026-12-29 0.97->3.78 at old PP volume. GameSim-only consumer, bulk/spatial/AdvGS untouched
GAMESIM_LEVEL_ANCHOR = 1.00
# 1.06 -> 1.10 (2026-12-24 OT-parity recal, see quick_sim knobs)
ADVGS_LEVEL_ANCHOR = 1.29  # 2026-12-29 sweep n=128/cell: 1.06->2.38, 1.20->2.63, 1.35->3.24 GPG

# Lightweight (quick/batch) goal-expectation anchor. 1.72 measured
# 2.809 GPG/team over 384 healthy-roster games and 2.71/2.79 in the
# 2y verification soak (target 2.55-2.65); GameSim coarse/high and
# AdvGS measured 2.59/2.65/2.64 pooled the same day, so only the
# lightweight anchor moves. 1.55 = -0.17 expectation.
# Native re-anchor (2026-12-24 Lane C, measured in THIS tree): native
# overall weights (sum 1.0) put generated top-15 skater avg at 70.3 and
# team strength at 0.53, vs the ~82.6/0.75 calibration scale above.
# At 1.63 the lightweight path measured 1.35 GPG/team, OT 39.6%
# (n=240, seed 20261224) -- bulk seasons were a different sport from
# GameSim (2.75, n=8). Base + talent centre re-anchored to the native
# scale; slopes unchanged so factor separation is preserved.
# Lane-3 balance proof re-anchor (2026-12-24, qa_balance_proof.py):
# current native overall scale puts generated top-15 avg at 81.8
# (sd 0.93, seed 20261224) and team strength ~0.78, NOT 70.3/0.53
# above -- scale moved after Lane C measured. At 2.78/70.3 the
# lightweight path measured 4.654 GPG/team (n=384 paired, sd 2.078,
# OT 19.0%): clear miss vs 2.35-2.85 band. Sweep at centre 81.8:
# base 1.63->2.839, 1.30->2.504 GPG/team; 1.42 interpolates ~2.62.
# NOTE (Lane-3): season GPG at 1.42 measured 2.047 with Art Ross
# 167 -- traced to injury recovery never ticking when teams_played
# carries Team objects (production form; game_manager checks
# team_name membership). That is an engine bug for the owning lane,
# NOT a base-goals miss: do not compensate here. Base stays at the
# fresh-roster calibration; season proof passes team NAMES (the
# form recovery actually honours) to measure balance as designed.
# Season level at 1.42 with recovery ticking (name form): 2.358
# GPG/team (8 seasons, sd 0.038), SV .921, OT 25.2% -- below s3
# 2.58 season target. +0.22 base -> season ~2.58, fresh ~2.83.
# RE-ANCHOR 2026-12-24 (post-deflation): fresh league (seeds
# 101/202/303) ctx strength .638-.655, top15 75.7-76.3, off .218-
# .252, def .149-.189 (pre star-threshold shift), fatigue 1.031.
# At old anchors fresh lightweight ran GPG/tm 2.264 / SV .924 /
# PP 19.5 / OT 26.3% (384g seed101, recenter ON, correction
# +0.827) -- below GPG band 2.5-2.75. Centre/refs below move to
# fresh means (correction ~0 fresh, drift-only thereafter) and
# base absorbs the level: 1.64 -> 2.45, then season-form proof
# (qa_balance_proof season, 4 seasons) ran GPG 2.926 / Ross 138 /
# PP 22.0 / SV .902 -- the 384g reused-roster harness never ticks
# injury recovery, so it understates season level. Base 2.12
# targets season GPG ~2.62.
LIGHTWEIGHT_BASE_GOALS = 2.77  # 2026-12-29 retarget (slope 2.5->2.2 mean-compensated)

# Lightweight skater-talent gradient (Sprint1 factor parity, n=384/cell
# 2026-12-24): talent+8 (all home skaters, +8.8 ovr) moved lightweight
# own-scoring only +0.453 vs AdvGS +1.151 -- _calculate_team_strength
# clamps at 1.0 (avg ovr 90), saturating exactly where a superteam
# should keep separating. Mean-preserving linear term on top-15 skater
# avg ovr, centred on the generated-league mean 82.6 (sd 0.96, so
# ordinary club spread moves only ~0.05 GPG; +8.8 ovr adds ~0.48).
LIGHTWEIGHT_TALENT_K = 0.055
LIGHTWEIGHT_TALENT_CENTER = 75.9  # RE-ANCHOR fresh top15 mean (was 81.8)

# League-relative recentering (2026-12-24 lightweight decline lane).
# Root measured from soak saves: the dressed NHL pool dilutes ~8 ovr
# over 5 years (seed404 top-15 avail 81.0 fresh -> 72.7 at 2031-12,
# strength .785 -> .596, star offensive_boost .394 -> .324) while
# goalies are retained far better (starter 84.4 -> 81.8,
# defensive_reduction .322 -> .220), because replacement talent pools
# in the AHL (2031 AHL skater p90 82 vs NHL dressed-18 mean 70.1 --
# promotion/retention failure, owning-lane bug, not fixed here).
# Every lightweight term above is anchored ABSOLUTELY at fresh-league
# level, so league-wide dilution is penalised twice (strength slope
# 2.5/40 = .0625/ovr + talent K .055/ovr) and only ~1/8 offset by the
# goalie term: GPG/tm 2.12 -> 1.85 by year 5 (seed404), SV .939.
# Scoring environment is relative -- absolute ovr drift is a
# pool-management artefact, not a rules change -- so the lightweight
# expectation is recentred on the CURRENT league means, preserving
# every team-vs-league spread (factor cells unchanged: one club's
# +8 talent / weak goalie moves the league mean by 1/32). Reference
# values are fresh-league means over seeds 101/202/303/404 measured
# 2026-12-24 (strength .764-.785, top15 avail 80.36-81.00, off
# .394-.399, dfn .322-.380, fatigue 1.048-1.050), so a fresh league
# gets ~0 correction. Fatigue league-mean decay (1.049 -> 1.011 in
# seed404-2031, stamina blend of a diluted top-10) is recentred the
# same way. GameSim/AdvGS anchors untouched (anchor lane).
LIGHTWEIGHT_LEAGUE_RECENTER = True
LIGHTWEIGHT_REF_STRENGTH = 0.645  # RE-ANCHOR fresh mean
LIGHTWEIGHT_REF_TOP15 = 75.88  # RE-ANCHOR fresh mean
LIGHTWEIGHT_REF_OFFENSIVE = 0.330  # RE-ANCHOR post star-shift (seed101 .343)
LIGHTWEIGHT_REF_DEFENSIVE = 0.290  # RE-ANCHOR post star-shift (seed101 .311)
LIGHTWEIGHT_REF_FATIGUE = 1.032  # RE-ANCHOR fresh mean


def lightweight_league_correction(ctx):
    """Additive goal-expectation correction for league-mean drift.

    ctx: dict with league means strength/top15/offensive/defensive
    (see GameManager._lightweight_league_context). Returns 0.0 when
    recentering is off or ctx is missing/incomplete. Clamped so a
    degenerate pool (e.g. all-filler league) cannot explode scoring.
    """
    if not LIGHTWEIGHT_LEAGUE_RECENTER or not ctx:
        return 0.0
    try:
        corr = (-(float(ctx["strength"]) - LIGHTWEIGHT_REF_STRENGTH) * 2.2
                - (float(ctx["offensive"]) - LIGHTWEIGHT_REF_OFFENSIVE) * 2.2
                - LIGHTWEIGHT_TALENT_K
                * (float(ctx["top15"]) - LIGHTWEIGHT_REF_TOP15)
                + (float(ctx["defensive"]) - LIGHTWEIGHT_REF_DEFENSIVE))
    except Exception:
        return 0.0
    # RE-ANCHOR: lower clamp -0.35 -> -1.10 symmetric, so a pre-
    # deflation save (ctx at old refs) recentres down instead of
    # inheriting the raised base at full strength.
    return max(-1.10, min(1.10, corr))


def lightweight_fatigue_recenter(ctx):
    """Multiplier restoring the fresh-league fatigue-factor mean."""
    if not LIGHTWEIGHT_LEAGUE_RECENTER or not ctx:
        return 1.0
    try:
        mean_fatigue = float(ctx["fatigue"])
    except Exception:
        return 1.0
    if mean_fatigue <= 0:
        return 1.0
    return max(0.95, min(1.08, LIGHTWEIGHT_REF_FATIGUE / mean_fatigue))

# Lightweight PP composition (2026-12-24 P0 lane): PP% measured 19.66
# (19.3-20.5, 8 production-form seasons) vs NHL ~21, because the opp
# draw averaged 3.17/tm (NHL ~2.9-3.1) and PPG is capped at team
# goals, truncating conversion. Opp weights mean 2.85/tm and base
# conversion 0.23->0.25: formula MC (200k) PP% ~21.3, PPG/tm ~0.61
# (NHL ~0.63). Composition only -- team goals unchanged.
LIGHTWEIGHT_PP_OPP_WEIGHTS = [3, 12, 26, 30, 18, 8, 2, 1]
# SIM TRUTH lane (2026-12-24): at bulk GPG ~3.07 PP% measured 24.9
# (n=256); base 0.25 -> 0.22, re-check if re-anchor moves bulk GPG.
# RE-ANCHOR re-check (same day): season-form GPG now 2.596 and PP%
# 18.5 (4 seasons, qa_balance_proof season) -- bulk level moved as
# flagged, so base restored 0.22 -> 0.25. Composition only.
# PARITY RERUN 2026-12-25: fresh paired PP 23.9% (n=256, PPG/tg .695)
# vs season-form PPG/tg .610 -- split the forms, 0.25 -> 0.235.
# Iter1 at 0.235: fresh PP still 23.2 -- 0.235 -> 0.225 iter2.
LIGHTWEIGHT_PP_BASE_P = 0.235  # 2026-12-29: toward NHL PP 21.6% at bulk PPO
# Shared special-teams pricing targets (2026-12-28 PP parity lane):
# ONE definition every generator prices toward. Bulk draws PPG at
# PP_CONVERSION_TARGET_P per opportunity and allocates SH goals at
# ~0.032/team-game over ~2.85 opps; spatial must reach the same
# rates through decision pricing (PK clear-first volume, PP seam
# quality), not a second conversion table.
PP_CONVERSION_TARGET_P = LIGHTWEIGHT_PP_BASE_P
SH_GOALS_PER_PK_OPP_TARGET = 0.012

SCORING_PRESETS = (
    ("Low", 0.85),
    ("NHL", 1.00),
    ("High", 1.15),
    ("Arcade", 1.30),
)

# Legacy Low/Medium/High dropdown -> slider value. Medium was 1.09x and
# High 1.30x on GameSim only; mapping preserves the player's intent.
_LEGACY_LEVEL_RATES = {"low": 1.00, "medium": 1.09, "high": 1.30}


def normalize_scoring_rate(value, default=SCORING_RATE_DEFAULT):
    """Clamp any stored/user value to a sane slider rate. Never raises.

    Accepts 0.85 / 85 / "85%" / legacy level names ("Low (Current)",
    "Medium (NHL Baseline)", "High (Arcade)"). Garbage -> default.
    """
    try:
        if value is None:
            return float(default)
        if isinstance(value, str):
            text = value.strip().lower().rstrip("%")
            for name, rate in _LEGACY_LEVEL_RATES.items():
                if name in text:
                    return rate
            value = float(text)
        rate = float(value)
        if rate >= 10.0:  # stored as a percent, e.g. 115 (slider min 70)
            rate /= 100.0
        if rate != rate or rate in (float("inf"), float("-inf")):
            return float(default)
        return max(SCORING_RATE_MIN, min(SCORING_RATE_MAX, rate))
    except Exception:
        return float(default)


def scoring_rate_label(rate):
    """Plain label: '100% — NHL (~3.02 goals/team/game)'."""
    rate = normalize_scoring_rate(rate)
    pct = int(round(rate * 100))
    name = min(SCORING_PRESETS, key=lambda p: abs(p[1] - rate))[0]
    if abs(dict(SCORING_PRESETS)[name] - rate) > 0.04:
        name = "Custom"
    return "%d%% — %s (~%.2f goals/team/game)" % (
        pct, name, SCORING_TARGET_GPG * rate)


def resolve_scoring_rate(*sources):
    """First explicit rate found on any source object/dict, else default.

    Sources are checked for scoring_rate, then legacy scoring_level.
    Used by engines (league/game_manager), save/load and MP so every
    path reads the same value. Old saves without the key -> 100%.
    """
    for src in sources:
        if src is None:
            continue
        try:
            if isinstance(src, dict):
                if src.get("scoring_rate") is not None:
                    return normalize_scoring_rate(src["scoring_rate"])
                sim = src.get("simulation")
                if isinstance(sim, dict) and sim.get("scoring_rate") is not None:
                    return normalize_scoring_rate(sim["scoring_rate"])
                if src.get("scoring_level") is not None:
                    return normalize_scoring_rate(src["scoring_level"])
                if isinstance(sim, dict) and sim.get("scoring_level") is not None:
                    return normalize_scoring_rate(sim["scoring_level"])
            else:
                rate = getattr(src, "scoring_rate", None)
                if rate is not None:
                    return normalize_scoring_rate(rate)
                league = getattr(src, "league", None)
                if league is not None and league is not src:
                    rate = getattr(league, "scoring_rate", None)
                    if rate is not None:
                        return normalize_scoring_rate(rate)
                gm = getattr(src, "game_manager", None)
                if gm is not None and gm is not src:
                    rate = getattr(gm, "scoring_rate", None)
                    if rate is not None:
                        return normalize_scoring_rate(rate)
        except Exception:
            continue
    return SCORING_RATE_DEFAULT


def apply_scoring_rate(probability, rate):
    """Scale a goal probability by the slider, capped sane. Once only."""
    try:
        p = float(probability) * normalize_scoring_rate(rate)
    except Exception:
        return probability
    return max(0.0, min(0.98, p))

# Process-global mirror of the active league's rate. Most GameSim call
# sites don't pass league=, so load/new-game/settings/MP-restore stamp
# the league value here and engines read it at construction. Explicit
# per-engine arguments always win over the mirror.
_active_scoring_rate = None


def set_active_scoring_rate(rate):
    global _active_scoring_rate
    _active_scoring_rate = normalize_scoring_rate(rate)
    return _active_scoring_rate


def get_active_scoring_rate():
    if _active_scoring_rate is not None:
        return _active_scoring_rate
    return SCORING_RATE_DEFAULT


def clear_active_scoring_rate():
    global _active_scoring_rate
    _active_scoring_rate = None


# ---------------------------------------------------------------------------
# Audit capture (one shape, every sim path)
# ---------------------------------------------------------------------------

def make_audit(sim_path, scoring_rate, overtime, home_goals=None,
               away_goals=None, home_name=None, away_name=None,
               factors=None):
    """Uniform per-game audit dict for factor-parity capture.

    Every path (GameSim coarse/high, AdvGS, lightweight quick) stamps
    the same fields, including the factor vector the game was played
    under (team strength, injured count, condition mean), so paired
    factor cells can be read back from recorded results instead of
    re-deriving state. ``factors`` is the heavy part; the result
    detail strip drops it beyond the keep window. Never raises.
    """
    audit = {"sim_path": str(sim_path or "unknown"),
             "scoring_rate": normalize_scoring_rate(scoring_rate),
             "overtime": bool(overtime)}
    try:
        if home_goals is not None:
            audit["home_goals"] = int(home_goals)
        if away_goals is not None:
            audit["away_goals"] = int(away_goals)
    except Exception:
        pass
    if home_name:
        audit["home_team"] = str(home_name)
    if away_name:
        audit["away_team"] = str(away_name)
    if isinstance(factors, dict) and factors:
        audit["factors"] = factors
    return audit


def audit_team_stats(team_stats, home_name, away_name,
                     home_goals, away_goals):
    """Stamp goals_for/goals_against onto per-game team_stats.

    GF/GA were dead fields: no path emitted them in team_stats, so
    audit aggregations had to re-derive them from scores (and the
    season aggregate never carried them). Returns a shallow-copied
    dict; existing keys are preserved. Never raises.
    """
    try:
        out = {}
        for name, gf, ga in ((home_name, home_goals, away_goals),
                             (away_name, away_goals, home_goals)):
            entry = dict((team_stats or {}).get(name) or {})
            entry["goals_for"] = int(gf)
            entry["goals_against"] = int(ga)
            entry.setdefault("hits", 0)
            out[name] = entry
        for name, entry in (team_stats or {}).items():
            if name not in out:
                out[name] = entry
        return out
    except Exception:
        return team_stats or {}
