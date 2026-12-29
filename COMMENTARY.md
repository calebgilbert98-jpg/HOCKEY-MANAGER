# Event-Grain Commentary (Item 8)

One table drives every commentary line in the game:
`commentary_micro_events.CATEGORIES` maps each event type any
generator emits (52 types across spatial, GameSim and bulk) to

- **category** — feed grouping (scoring, chance, goaltending,
  possession, transition, physical, discipline, stoppage,
  special_teams, bench, ceremony, milestone, shootout, silent);
- **priority** — 0–100. `>= 85` is a highlight: it flushes the
  routine queue in PresentationSync, presents in fast-forward, and
  renders big in the watch feed;
- **delay_s** — minimum wall-seconds the line stays newest at 1x
  (the PresentationSync dwell).

Subtype intensity (robbery save, seam pass, major penalty…) nudges
priority +2 and delay +0.05s per point. 112 subtypes carry 378
original variant lines (no copied text; the coverage test asserts no
duplicate template string anywhere in the table). Variant choice is a
stable hash of the event identity — enriching never touches sim RNG,
so outcomes are unchanged (spatial seed-7 game: same 0–4, same 1,659
events before/after).

## Wiring

- **Spatial** (`spatial_hockey_engine._emit`): every non-skate event
  is enriched (`commentary`, `commentary_category`,
  `commentary_priority`, `commentary_delay_s`, `commentary_big`,
  `subtype`) and recorded in `sim.micro_event_ledger`. Emit sites
  stamp the payload the classifiers read: pass geometry with
  `completed=None` (in-flight lines describe the attempt, never
  assert completion), shot context (one-timer/rebound/rush/point),
  save/goal/miss xG quality + geometry, goal strength (pp/sh/en/ev),
  hit/turnover cause, entry carrier, shootout shooter/goalie.
  Attack direction flips per period; classifiers read
  `attack_dir_home` so seam/stretch/slot geometry stays truthful.
- **GameSim** (`simulation._emit_pbp`): same enrichment + ledger for
  every non-skate type, headless included (previously only the six
  micro families). Goal events stamp strength.
- **Bulk** (`bulk_event_model.simulate_bulk_game`): events enriched
  after generation with running score/clock; entry events use the
  canonical `zone_entry` name/kinds, save `team` is the defending
  team (spatial/GameSim convention), grade maps to xG-scale quality.
  Returns a `commentary` feed summary (counts by category/type +
  priority highlights) that rides the matchup stash/pop route into
  `game_result["commentary"]`.
- **Reports** (`tactical_report`): every report carries a
  `commentary` block — total lines, category counts, chronological
  priority highlights (goals/final mandatory, never crowded out;
  routine ceremony excluded). Legacy quick / pre-item-8 saves report
  it unavailable instead of inventing lines. Rendered in
  Tactics > Post-Game Why.
- **Watch feed** (`native_ui/screens/watch.py`): enriched lines
  render for all types (goal keeps siren + away–home score);
  priority drives big styling, fast-forward presentation and the
  big-moment beat. Unenriched streams keep the legacy text branches.
- **PresentationSync** (`visualizer_engine`): dwell reads
  `commentary_delay_s`, highlight flush reads
  `commentary_priority >= 85`; unenriched streams keep the legacy
  dwell/highlight tables bit-for-bit.

## Coverage

`tests/test_commentary_categories.py` scans the three generators'
emit sites and asserts every emitted type is in the table (the misc
fallback can never mask a missing category), every subtype has
>= 3 variants, all templates render with known placeholders, and
spatial/GameSim/bulk/report/sync/watch wiring behaves. Measured on
the seed-7 spatial stream: enriched lag p50 0.74 / p95 3.27 game-s
vs legacy dwell 0.70 / 3.10; full game 13.4 wall-min at 1x.
