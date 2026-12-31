# PD-26 Coach Mode — Implementation Prep (2026-12-30)

Prep only. **Nothing is wired into the game, no engine code changed, flag
defaults off.** Full audit: `~/workspace/puck-pd26-coach-audit.md`.
Design (Caleb): watched changes outcomes; coach live inputs affect spatial;
watching worth ~0 win-prob points, skilled coaching max ~2–3; standing
orders express nearly all coaching; MP mode locked pre-game, host seed,
no reroll. PD-26 queues behind P0 PD-18/19/20/21/25 except the audit 9.0
lying-UI fixes.

## 1. What was built (`coach_pd26.py`, standalone, zero imports from game)

| Piece | Audit step | Notes |
|---|---|---|
| `CoachCommand` + `validate_command` guards | 9.4 (guards) | Pull-on-PK, pull-while-leading/tied, pull-before-P3, mid-play timeout, icing no-change, forecheck/line ranges all rejected with reasons. `set_matchup`/`set_pp_unit` declared, rejected `not_implemented_in_spatial` (no spatial consumer yet) |
| `StandingOrder` + `OrderEvaluator` + `default_orders()` | 9.3 | Trigger grammar: score diff × period × clock × manpower. Once/cooldown/priority. Pure function of `GameState` snapshot so bulk can run the same evaluator later. Defaults: chase forecheck, protect-lead shell, shorten bench, release bench, auto-pull down 1/2 (explicit order replacing the hard-coded override that fights the user) |
| `CoachSession` | 9.2 | Wraps `SpatialHockeySim`; inputs queue and apply at step boundaries on the sim thread (fixes GUI/sim race); watch mode refuses live user inputs while orders still run (makes "watching worth nothing" testable); every submission hash-chained into an input log for MP audit/replay. `set_systems` command wires the audit-9.0 lying tactics tab through the channel |
| `PregameLock` + `mode_allowed` | 9.8 | League `live_coaching: off/orders_only/live` gates mode; commitment = SHA-256(mode+orders+league+host seed) published pre-game; per-game seed derives from host seed+fixture; reveal verifies. Mode/orders/seed cannot change without breaking the hash |
| Parity harness + bots | 9.7 / §10 | §2 below |
| `PD26_COACH_UI_MOCK.html` | 9.9 | Static coach-bench mock, film target (§5) |

## 2. Parity harness

`python3 coach_pd26.py --n 16 --bots chase,sticky_l1 --workers 4`

Arms, paired seeds, identical fixture rosters both engines: **bulk**
(`bulk_event_model.simulate_bulk_game`, expectation = 3.02 anchor),
**watch** (spatial + default orders both sides, no live inputs), **coach
bots** (bot coaches home; away keeps default orders — the AI-coach stand-in
until 9.6). Bots: `sticky_l1`, `forecheck_max`, `forecheck_min`,
`pull_early`, `chase` (skilled composite), `shell`.

Output: per-arm GPG/goal-diff/home-win%/OT with SEs, **conditional slices**
(home win% by P3-start score state: tied/leading/trailing — pooled pass +
conditional fail = fail), arm differences with 95% CI vs **preregistered
bands** (`BANDS` in code: watch |Δwin%| ≤ 3 pts, |Δgoal-diff| ≤ 0.15;
bot gain ≤ 3 pts / 0.12 GD). Verdict is `inconclusive_n_too_small` when the
CI straddles the band — small n can never read as a pass. Talent tiers via
`--home-delta/--away-delta` (spatial OVR shift; bulk expectation shift
0.09 goals/OVR — an assumption to calibrate, even-team test doesn't use it).

Cost reality: spatial ≈ 20 s/game on this box, bulk ≈ 0.6 s. Certifying a
2–3 pt cap needs the audit-§10 programme (paired seeds, goal-diff primary,
pilot-variance-sized n, fresh confirm seeds) — hundreds of spatial games
per arm even parallelised, or a proven-identical fast spatial step.

## 3. Flag-off proof (no sim change when off)

`tests/test_pd26_coach_prep.py` (9 tests):
- `PD26_ENABLED is False` and **no game module imports `coach_pd26`**
  (grep-enforced in-test), so production behaviour cannot change.
- Flag-off `CoachSession` vs plain sim, 900 game-seconds: bit-identical
  score/shots/xG and every agent's position/fatigue/on-ice.
- Enabled with no inputs: also bit-identical (command channel itself is
  not a calibration change; chunked stepping decomposes to exact DT
  substeps).
- Guards, watch-mode refusal + orders firing, step-boundary application,
  hash-chained log, order once/cooldown, MP lock/reveal, harness honesty.

Note: pytest is not installed in this environment; tests were run via a
direct runner (all pass) and are plain pytest-style for CI.

## 4. What this prep does NOT do (next lanes, in audit order)

1. **9.0 lying UI** (do anytime): wire watch tactics tab to
   `sim.set_systems` (command exists here) or relabel; spatial dresses
   real PP1/PP2/PK1/PK2.
2. **9.1 one watched engine + mode plumbing**: kill/reroute legacy PBP
   watch; `mode ∈ {bulk,watch,coach}` chosen pre-game, recorded on result.
3. **9.3 bulk consumes standing orders** (deployment_policy/shift_engine
   channels) — agency parity; until then orders-in-bulk is unmeasured.
4. **9.5 fatigue teeth** — sticky-L1 cost is fictional until fatigue hits
   reads/shots/defence, not just top speed. Parity-sensitive; harness first.
5. **9.6 spatial AI coach parity** — port bulk levers (intermission
   adjustment, matching/last change, instruction vocabulary, pull/timeout
   policy) through this command channel. Without it coach mode is a
   difficulty drop.
6. **9.8 MP wiring** — protocol actions for mode/orders/live commands,
   spectator stream for watch, watch screen MP guard.
7. Matchup/shadow + PP-unit commands need spatial consumers (§2 table).

Open decisions for Caleb (from audit): pause policy in coach mode;
tactics-ownership reputation costs in coach mode; MP live-coaching default
(async recommendation: `orders_only`); opponent systems visible in watch?

## 5. Film plan for the mock (when a lane wires UI)

Film `PD26_COACH_UI_MOCK.html` states first (bench layout, cost labels,
order-fired reasons, lock banner), then audit §11 in-game: mode-lock flow,
watch period with disabled row + orders firing, each coach input with cost
visible, AI coach decisions readable, exploit reels (sticky-L1 P3 gassed
or fatigue model is lying), MP lock/replay. Acceptance: Caleb reads
phase/system/coach-decision off footage without commentary, plus §10
numbers. Neither alone ships it.
