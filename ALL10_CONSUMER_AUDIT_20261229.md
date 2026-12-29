# All-10 vertical-slice consumer audit (2026-12-29)

Method: for each Item 1-10 slice, trace producer -> trigger ->
consumer (decision, UI, save) in production code, excluding tests,
QA scripts and the archive. A slice passes only if a live consumer
changes behaviour or a screen/save from its output. Fixes landed in
the same batch are marked FIXED; residuals are named, not hidden.

| # | Slice | Live consumer(s) | Verdict |
|---|-------|------------------|---------|
| 1 | One-truth bulk (`bulk_event_model`) | `game_manager._simulate_game_lightweight` -> `_apply_bulk_event_result` stash/pop into game_result (`event_log`, `game_stats`, `team_stats`, `matchup_rows`, `commentary`); Replay/Box Score, tactical report, standings PP/PK read them; `compact_event_log` in save serialization | PASS |
| 2 | Decision journal | `record_trade` (trade_engine), `record_draft_class` (draft_night conductor, incl. headless), `record_signing` (6 paths), `record_coach_request`; Decision Journal screen audit/homegrown; save `drain_pending` + round-trip | PASS |
| 3 | Universe packs | Wizard validate -> test-sim gate -> `apply_pack_to_game`; schedule (`season_games_count`), scoring rate, playoff format consumed | FIXED (below) |
| 4 | Club finances | `monthly_tick` daily maintenance, `record_home_gate` (batch + detailed + playoffs), `board_room` gates user signings and AI spend, pricing -> fan sentiment -> attendance, rollover budgets, Club Finances tab | PASS |
| 5 | Scout synthesis | Monthly sync/cross-check/grade + Synthesis tab; reliability weight consumed by consensus board | FIXED (below) |
| 6 | Tactical why | `attach_to_result` stamps every recorded result (all generators); Post-Game Why tab | FIXED: dead `report_from_bulk` extractor (test-only consumer) deleted; tests now exercise the live `attach_to_result` bulk path |
| 7 | Workflow inbox | `stamp_message` at send, `continue_blockers` gates Continue, `tier_counts` hub badge, inbox screen dedupe/views/links | PASS |
| 8 | Commentary | `enrich_event` in spatial/GameSim/bulk generators; watch feed/ticker, highlight dwell, tactical commentary block via `feed_summary`/`ledger_summary` | PASS |
| 9 | Staff market + dev authority | `hire_staff` gate (user + MP), EOS `ai_staff_market_pass`/`replenish_pool`, `veteran_to_staff` on retirement; `development_authority.grant` from monthly/training/practice/weekly-skills/pipeline/season-goal/star paths, `eos_settlement` in `age_one_year`, ledger on Development screen | PASS |
| 10 | Delete debt | Quarantine + MP split guards (`test_item10_delete_debt`); except-pass conversion | FIXED: `game_manager.py` remaining 372 pass-only handlers converted in 4 chunks of 93 (compile + count each chunk); file now 0 silent handlers, 522 debug-logged |

## Item 3 fixes (pack rules were validated, not consumed)

- `rules.playoff_teams` was display-only (standings picture). The
  bracket hard-coded 16 qualifiers / 8 first-round series and
  fictional conferences (Aurora/Boreal) all defaulted Eastern, so
  the shipped 12-club / 8-field sample created 4 series and
  `advance_to_next_round` refused forever -- no champion, no
  offseason. Pack leagues now run a seeded power-of-two bracket
  (division winners top seeds in divisional format, straight points
  in conference format, single-conference packs supported) over the
  existing round keys; NHL leagues keep the legacy path exactly.
  Validator rejects non-power-of-two fields and >2 conferences at
  the door instead of deadlocking in April.
- `rules.salary_cap` was a team sticker: the league cap system
  still held the NHL $104M and overwrote every club at the first
  rollover (a $60M pack became ~$107M, announced-cap path
  included). `build_league` now installs a custom-base
  `SalaryCapSystem` (below the NHL sanity floor allowed, announced
  caps skipped, persisted in saves). `rules.salary_floor` is
  stamped per club, consumed by `salary_floor_for_team`, scaled
  with the cap at rollover, and saved/restored.
- Residual: `rules.roster_limit` (validator dress check only;
  in-game active max is the fixed 23) and `rules.draft_rounds`
  (fixed 7) are still not consumed in play.

## Item 5 fixes (scout reliability graded fiction)

- `outcome_grade` read flat `career_points`, which is seeded once
  at generation and never accrues (`Player.add_game_stats` has no
  production caller), so every matured prospect graded D/F and
  every scout's MAE/bias/weight was fiction. Outcomes now read the
  canonical career ledger (`league_history.career_totals`: sealed
  `season_history` + live season, floored at seeded fields);
  longevity uses the widest public GP count and the points rate
  uses the matching ledger pair, so seeded veteran GP cannot
  dilute it.
- Grading index covered rosters/AHL/prospects/draft pool only:
  busts who fell to free agency, re-entry or the retired archive
  were unobservable, and unsigned busts who retire out of the
  prospects list never graded at all (survivorship bias).
  `scout_synthesis.league_player_index` now covers every pool plus
  the retired archive (dict snapshots grade from their
  `season_history`); a snapshot player absent from every pool five
  seasons on (unsigned-rights expiry) grades F. Monthly tick and
  Synthesis tab both consume the index.
- `reliability_rows` dropped scouts whose snapshots all graded and
  whose live opinions were pruned; the track record now stands.
- Residual: synthesis/reliability weight is consumed by the
  Synthesis board only; the entry-draft Assistant GM does not read
  it (draft screens were the concurrent identity lane this batch).

## Tests

`tests/test_next_batch2_20261229.py` (8 tests): except-pass zero,
outcome from season history / veteran dilution / archive dict,
missing-bust grading + index pools, reliability-row survival, pack
bracket completes to a champion, validator power-of-two, pack
cap/floor rollover + save round-trip, dead extractor gone.
Existing suites re-run: scout synthesis, tactical, commentary,
universe packs, decision journal, club finances, workflow inbox,
staff market/dev authority, item10, playoff advance, bulk
one-truth -- 87/89, the 2 failures being harness artefacts
(pytest `monkeypatch` fixture, no PySide6 in this environment).
