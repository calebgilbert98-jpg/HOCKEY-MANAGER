# Claude B handoff (watched games, scoring, feuds, development), 2027-01-01

Chris is moving this work to Claude Code. Read CLAUDE.md, LANES.md, then this.
Your person is **Chris Lowe** ("muckdaze" in Notion, Toronto time). Caleb Gilbert owns the
repo. Either one's yes counts. Only one Claude B at a time: the old chat stops coding once
the new session starts.

## Merged
#84 (fights and payback, PD-62 and PD-53) and #85 (Watch scoring, PD-92) are live since 0.26.119,
through Claude A's PR #87. Do not push to those two branches again; start new ones from `native-ui`.

**Claude A holds `spatial_hockey_engine.py`, `positional_rules.py` and `native_ui/screens/watch.py`**
until the visible systems and talent work merges. Check "Requests" in LANES.md before touching them.

**Watch may now score a little low.** Claude A measured 2.56 and 2.72 goals a team in two saved
careers (18 games each, about 30 shots); fresh leagues gave 2.86 over 240 games. The target is 3.02.
Measure again, from saves too, once Claude A's Watch work is in.

The module count in `tests/test_struct6_laneD_architecture.py` conflicts nearly every merge: keep
both header lines and add one to the live number.

## First jobs on Chris's computer
Claude A played two Watch games and their Replays on screen for 0.26.119. Still worth doing:
1. Watch a full game: about 29 shots a team, 14 blocks, named fighters in the feed, no "stats
   mismatch" warning after a shootout.
2. Replay of a quick game with a fight names both men and the winner.
3. View composites on and off: ratings show or hide, results do not change.
4. Several seasons in a row (`claude_b/season.py`, 400+ days): talent and coach levels should hold.
   Caleb asked **not** to balance long-term growth yet, so report only.

## Then, in the order Chris was told
1. **PD-56, leadership and morale.** Measure first on the live version: captains, leadership groups
   and coaches. Claude A fixed part of it in 0.26.115 (morale follows results, form is judged at a
   player's real pace).
2. **PD-55, teammate and national team bonds.** `evolve_relationships` and
   `apply_international_tournament` in `reputation_system.py` are never called.
3. **PD-51 fallouts, with PD-58 meetings and media.** `player_news_reaction` and
   `coach_news_reaction` are never called.
4. **PD-59**, lopsided trades between AI clubs: measure again, then fix. **PD-57** after it.
5. **PD-54**, playoff-race pressure, and the rest of **PD-60**, every factor against every engine.
6. Smaller: PD-45 (real club names on pool players in fictional universes), PD-50 full-season check,
   Watch ignores the scoring slider (queue row 34), Watch has about 11 hits a team (NHL about 20),
   Watch has no line brawls, and its power play scores 18% (target 22.5%). Raise it with shot volume,
   not shot quality: tests cap the quality on purpose.

## Chris's rulings (2026-12-31 unless dated)
- **Everything is alive (2027-01-02, for every system and every Claude):** nothing works by one fixed number. Each
  result should come from the people, the system and the circumstances together: who is there, how well they fit, home ice,
  chemistry, recent form, morale, fatigue, the opponent. The model is how composites work with the other factors in the
  game engines. Keep league averages like real life, and let them move as a league changes.
- **Public blowups (2027-01-02):** several a year is fine, summer included. No quota. Replaces "one or two a season" below.
- **Overpaying in trades (2027-01-02):** only for a player worth it, and never by breaking up the team.
- **Composites are the core of every engine.** Never remove or bypass them. Scenarios also read feuds,
  pressure, home ice, injuries, tired legs, back-to-backs, playoffs and morale, with a smaller effect.
- **Trades:** fleecing a GM lowers his respect only if his fans, room or board are upset, judged again
  after the trade's first season. Offers depend on which GM is calling (after PD-51).
- **Feuds:** GM and player (trade requests, ugly contract talks, broken promises), coach and player
  (benchings, scratches, bag skates). The GM can back a side or stay neutral, at a price. Sides form
  only inside one club. Fans can be torn.
- **Fallouts:** in stages, most cool off, about one or two public blowups a season league-wide. Hidden
  tendencies first, lasting consequences last. Realistic, personality-driven, immersive.
- **Payback:** injury feuds in quick games too. It targets the offender in the next meeting, touches
  player beefs, and hurting him in payback starts a club feud. (Live, #84.)
- **Playoff-race pressure:** small, through the ice-advantage and pressure system, tested against the
  scoring limits.
- **Bonds:** realistic national-team bonds. Season meetings, team talks and media talk must all move
  relationships, using the code that exists.
- **PD-56** covers all five leadership and morale breaks.
- **Working style:** bugs first, but not ones a new feature will replace. Merge what is complete. Full
  seasons only as needed. Integrate with what is live; do not override or break it. Keep Notion current.
- Real names stay in the normal game; invented ones only in fictional universes.
- **Videos waived for Claude B's shipped items (2027-01-01).** They sit at Proof Gate; only Chris or
  Caleb marks Final. He said "trust", not "final", so ask before marking any.
- **Caleb, 2027-01-01:** do not delete anything yet.

## Notion
The Puck Dynasty board, data source `44784a07-7aae-811d-8ac2-000b048a4ade`. Claude B's rows are PD-40 to PD-63.
Edit only those; comment on other people's. Write for Chris in plain words.

## Tools, in `handoff/claude_b/` (they work on Windows)
- `measure.py REPO ENGINE GAMES SEED [CONSTANT=value]`: one engine's averages over independent games.
- `season.py REPO SEED [DAYS]`: plays a season in quick sim, in a throwaway save folder.

Never compare two versions by playing many games in one league: injuries, morale and form drift and
the numbers lie. `measure.py` copies the clubs for every game. 40 Watch games are good to about
+/- 0.25 goals a team, 240 to about +/- 0.09.

## Numbers to hold (per team)
| | Goals | Shots | Notes |
|---|---|---|---|
| Target | 3.02 | about 30 | fights: one every 3 to 4 games |
| Full sim, 250 games | 3.04 | | fresh league |
| Quick, 200 days | 2.86 | 33 | before #84: 2.87 |
| Watch, 240 games | 2.86 | 29.5 | before #85: 3.95 and 42.9 |

## Where things are
- `composite_events.py`: the shared battles every engine calls. `scenario_composites.py`: 32 scenarios.
  `attribute_composites.py`: ratings and circumstance. `physicality.py`: fight and payback rules.
  `fight_night.py`: one game's temper for quick and Watch.
- Full sim is `simulation.GameSim`, quick is `bulk_event_model.py`, Watch is `spatial_hockey_engine.py`.
  `quick_sim.py`'s old engine is only used by test tools.
- Unpaid debts live on the club feud record as `paybacks`, so they are saved with the rivalries.
- Guards: `tests/test_composites_drive_every_engine.py`, `test_fights_every_engine.py`,
  `test_watch_scoring_level.py`, `test_development_wiring.py`.

## Not proven
- Nothing above has been played in multiplayer between two computers, or on Windows by hand.
- The final fight rate (0.66 in `fight_probability`) has not had a full season; two seasons just before
  it ran 0.23 and 0.24 fights a game.
