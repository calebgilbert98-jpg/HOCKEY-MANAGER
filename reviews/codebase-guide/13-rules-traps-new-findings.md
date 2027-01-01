# 13 Cross-cutting rules, traps and new findings

What every Claude changing this code must keep in mind, whichever area it works in, plus the issues found while writing this guide. Chapter references are to files in this folder. Line numbers are at commit df58b438 (v0.26.107).

## Rules (from CLAUDE.md on `coordination`)

| Rule | Where it bites | Check |
|---|---|---|
| Never push `native-ui` from a lane; every push there ships a release. Work on `claude/<lane>-<topic>`, PR into `native-ui`, release owner merges with a yes from Caleb or Chris. | any change | LANES.md |
| Claim a lane (and a Notion PD card) before editing; shared files `game_manager.py`, `game_classes.py`, `save_load_system.py`: one open PR at a time, claimed in LANES. | any change | LANES.md |
| AI systems skip every human club: `game_classes.is_human_managed(team)` (local user's club and any MP-claimed club). Not `is_user_team`, not `team is league.user_team` (`league.user_team` is never set). | every AI decision | ch 06 section 6a, ch 11, ch 07 |
| Composites drive every engine (full, quick, Watch); the setup option only shows or hides them. | engines | ch 04, ch 05 |
| No player or staff attribute editing in the live game. | screens, context menu, IR | ch 10 |
| Host is authoritative in MP: client writes go through `mp_routes._mp_route`; host handlers validate, claim one-shot, apply once. | screens, MP | ch 09, ch 10 |
| Fog of war: other clubs' players read through `scouting_profiles` (`belief_overall`, `belief_overall_fail_closed`, `perceived_potential_grade`), never `overall_rating()` or `true_potential_grade`. | screens, AI | ch 07, ch 10 |
| Updates never touch saves under `%LOCALAPPDATA%\PuckDynasty`; releases never prerelease; keep `--workpath pyi_build`. | build | ch 12 |
| Don't loosen a threshold or test to pass; don't edit VERSION, CHANGELOG, KNOWN_ISSUES, BETA_RELEASE_GATE, whats_new in a lane PR. | tests, release | ch 12 |

## Traps that cross chapters

1. **Silent failure is the default.** `getattr(x, 'field', default)` plus `except Exception: pass` (or debug-level logging) everywhere. A misspelled or missing field makes a feature quietly dead. Before relying on a field, grep that something assigns it. Known dead fields: `team.head_coach` (set only by dressing_room hire/fire), `team.farm_team`, `is_user_controlled`, `Player.role`, `PlayoffSeries.name` (it is `round_name`), `team.otl` (it is `ot_losses`), `sim.stats`, `league.user_team`, `app.inbox_messages`, `app.add_inbox_message`, `development_engine`. Use `PD_DEBUG=1` and logging, not `print` (lost in the windowed exe).
2. **Saving is a whitelist for Team and League.** A new Team or League field must be added to `_serialize_team`/`_restore_team` (or the league pair) with a default, or it is lost on every load and never reaches MP clients (same serializer). Player and staff save their whole `__dict__`, but every key ending `_date` is turned into a `date` on load (`save_load_system.py:5421`), which breaks `birth_date`. New player pools must also join the ID reseed, count check, duplicate check and fingerprint. ch 08.
3. **GameManager is reused across loads.** Per-career caches and the career shim carry over unless reset in the load path. ch 03, ch 08.
4. **Dates.** Game date is `gm.current_date`; `league.current_date` is frozen at Jul 1. Many helpers fall back to `date.today()`/`datetime.now()` when no season or date is passed (cap minimum, burial exemption, deadline checks, draft lock, offseason programs, START_DATE). Always pass the game date. Hooks after `current_date += 1` (game_manager.py:4954) see tomorrow. ch 03.
5. **Positions and ordering.** Defencemen are `LEFT_DEFENSE`/`RIGHT_DEFENSE`, rarely `DEFENSE`; `str(PlayerPosition.X)` is `'PlayerPosition.X'`. `team.recent_results` is newest LAST. ch 02.
6. **Inbox decisions.** `action_type` + plain `action_data`, delivered per club with `send_email_to_team` (`send_email_to_user` reaches only the host's club; `headlines.deliver` copies to every human). Claim spent state before effects, then `retire_inbox_duplicates`. Register in `workflow_inbox.DECISION_WINDOWS` to block Continue. The 50-message cap can evict a live decision. ch 02.
7. **Threads.** Continue, Season Flow, Sim to Date, Watch finish, save/load and the host snapshot run on workers with guards but no lock on the league. Schedule Quick Sim runs `simulate_day` on the UI thread. ch 10.
8. **Tests can lie.** `tests/run_all.py` passes exit code 5 (no tests collected) and ignores skips; ~10 files have no test functions; `conftest.py` doesn't set `PD_USER_DATA` (run with `PD_USER_DATA=$(mktemp -d)`); tests that build `GameManager` with `object.__new__` skip `__init__` and miss bugs it causes. ch 12.
9. **Adding a module** to the shipped game: add it to `_ENGINE_ALLOWLIST` in the spec and bump the hard-coded count 360 in `tests/test_struct5_laneD_architecture.py:189` and `test_struct6_laneD_architecture.py:193`. `game_manager.py` must stay under 18,500 lines (`tests/test_item10_delete_debt.py`). ch 01, ch 12.
10. **Running from source:** set `PD_NO_UPDATE_CHECK=1`, or pressing Update can move the checkout into `.rollback`. ch 12.

## New findings (found while writing this guide, 1 Jan 2027)

These are in addition to the 1,406 findings in `reviews/2027-01-01-code-review.md`, and are marked **New** there too. Nothing was fixed.

| Severity | Lane | Where | Finding | Note |
|---|---|---|---|---|
| Critical | D (Claude C) | game_manager.py:273 with game_manager_mp.py:602,1920,1949,2810,3906 | `GameManager.__init__` sets `self._mp_swapped_user_team = None`, which hides the mixin method of the same name. On a real host, `rfa_qualify`, `arbitration_walkaway`, `offer_sheet_match` and `offer_sheet_trade_alt` raise TypeError. The first two mark the message spent first, so the decision is lost; an arbitration accept has already rewritten the salary. | Tests build the host with `object.__new__(GameManager)`, so they never see it. Rename the attribute or drop it. |
| High | E (Claude B) / G (Claude B) | native_ui/screens/trades.py:2141,2143,2311; native_ui/screens/waivers.py:239 | `client.connected()` and `host.running()` are properties (net_client.py:528, net_host.py:496), so calling them raises and `safe_call` returns False. Every client trade proposal goes through the single-player AI path and client waiver claims never leave the machine. | Read the property without calling it. |
| High | none | buyout_window.py:91-130 | `execute_buyout` sets `team_name` to "Free Agent" but never adds the player to `league.free_agents` and leaves his contract live. June-window AI buyouts and the user's inbox buyout remove the player from the game. `apply_buyout_decision` reports success even when the buyout was refused. | Add him to the pool and end the contract in one place. |
| High | Shared file | game_manager.py (_schedule_cache, _season_last_game_date, _season_end_handled_year) | `GameManager` is reused across loads and these are never reset. Loading today's fallback save sims games against the old league's Team objects; loading a later-season save after an earlier one trips the 7-day safety net and a false "season slate shortfall" halt. | Reset per-career caches in the load path. |
| High | Shared file | game_manager.py:10440-10466, 10610 | Bulk (Quick) shootouts are booked as OT wins (ROW, shootout=False) because the lightweight path returns no shootout flag. Standings tiebreaks and stats are wrong when NHL detail is Quick. | Return and record the shootout flag. |
| High | none | native_ui/update_dialog.py:347 with native_ui/updater.py (_swap) | The update check also runs from a source checkout. If `native_ui/VERSION` is older than the latest release and Update is pressed, `_swap` targets the repo root and moves everything, `.git` included, into `.rollback` (reproduced on a fake folder). | Only offer updates in a frozen build; set `PD_NO_UPDATE_CHECK=1` for source runs meanwhile. |
| High | B (Claude B) | simulation.py (empty-net shot path) | An on-net shot at an empty net is saved against the pulled goalie about 7% of the time (27 of 400 in a test), charges that goalie a goal against, and books as an even-strength goal. | Resolve empty-net shots as goals, credited EN. |
| High | Shared file | game_classes.py (Inbox cap) | The 50-message inbox cap can evict an undecided decision message. | Never evict messages with a live `action_type`. |
| High | Shared file | game_classes.py / save_load_system.py (staff renewal) | Saving and loading during the summer breaks staff renewal: the staffer is stuck on 0 contract years for good, and `league.staff_renewal_offers` is not saved. | Save the offers list and restore renewal state. |
| Medium | none | roster_limits.py (compliance notices) | The four compliance notices are sent to `app.inbox_messages`, which never exists, so they are dropped. | Send with `send_email_to_team`. |
| Medium | Shared file | game_manager.py:6917 (_simulate_playoff_day) | Playoff days skip daily maintenance and the monthly block: no club-finance accrual in May and June, April's Player and Rookie of the Month are never awarded, and the lottery only runs through its backstop. | Run maintenance on playoff days. |
| Medium | Shared file | game_manager.py:10726 (_start_offseason) | The offseason jumps the date past June 16-30, so the buyout inbox card is already overdue when first seen (due Jun 30, first playable day Jul 1) and blocks Continue even with no candidates. `league.current_date` stays frozen at Jul 1. | Give the card a reachable deadline; keep league.current_date in step. |
| Medium | none | native_ui/main_window.py:7518 | Each Continue pushes six wait cursors and pops one, so five stay on Qt's override-cursor stack. | Balance push and pop. |
| Medium | B (Claude B) | simulation.py (3-on-3 OT lineup) | 3-on-3 overtime dresses three forwards and no defencemen. | Dress 2F + 1D, or the coach's OT unit. |
| Medium | B (Claude B) | simulation.py (listeners, _suppress_skate) | Adding a play-by-play listener changes the result for the same seed (1-6 without, 2-0 with a no-op one); the batch path always adds one. The `_suppress_skate` perf flag is never read. | Keep listeners out of the RNG stream. |
| Medium | B (Claude B) | simulation.py (breakaways) | Breakaway shots are never generated, so penalty shots can never happen. | Generate breakaways or remove the dead path. |
| Medium | Shared file | game_manager.py and native_ui/screens/schedule.py (sim.stats, notable_events) | Callers read `sim.stats` (GameSim has none) or take OT from `notable_events`, where GameSim never records a period, so the OT flag passed to narrative and media is always False. | Read the engine's own OT flag. |
| Medium | Shared file | game_manager.py (user-game path) | Post-game fights are rolled on top of the fights GameSim already played live. | Drop the second roll. |
| Medium | Shared file | game_manager.py:17781 | `_pregame_atmosphere` calls `is_fan_favourite(home_team, _p)` with arguments reversed: it always returns False and writes player reputation fields onto the Team. | Swap the arguments. |
| Medium | B (Claude B) | bulk_event_model.py | Bulk never books SHG, ENG, GWG, faceoffs or TOI to season stats, and form (`mesh.record_performance`) only moves in GameSim, so Quick and Watch games never change form. | Book the canonical stats from every engine. |
| Medium | A (Claude A) | native_ui/screens/draft.py:1032,1110 | Native `do_draft_pick` and `do_sim_pick` add picks straight to `team.prospects` instead of `team.add_player`, so drafted players keep `team_name` "Prospect World" or "Free Agent". | Use `team.add_player`. |
| Medium | Shared file | game_manager.py:293, 17636 | A fresh career runs on a `SimpleNamespace` stand-in; `career()` never runs, so the "GM can be sacked" setting is never applied, and after the first load the career becomes a real `CareerState` that behaves differently. | Build the real CareerState at career start. |
| Medium | Shared file | game_manager.py:57 (START_DATE) | The career start year follows the computer's clock, while cap and no-trade data are 2026-27. A machine clock in 2027 starts the career a season off. | Pin the start season to the data's season. |
| Medium | C (Claude A) | save_load_system.py (writer vs 256 MiB reader limit) | The reader refuses files over 256 MiB uncompressed but the writer never checks, so a long career can write a save it cannot load. | Check size on write and warn. |
| Medium | C (Claude A) | save_load_system.py (team raw data) | Live objects stored in raw team data (`trade_block` holds Player objects, coaching staff) come back as detached copies after load. | Store ids and resolve on load. |
| Medium | C (Claude A) | save_load_system.py (playoff bracket restore) | Loading a save with no playoff bracket keeps the previous career's live bracket. | Clear it on load. |
| Medium | C (Claude A) | save_load_system.py (load_game non-quiet errors) | A non-quiet `load_game` error path raises ImportError because tkinter is not bundled; callers must pass `quiet=True` and read `_last_load_error`. | Remove the Tk dialog path. |
| Medium | none | native_ui/main_window.py (fallback saves) | Every Continue writes a full save into `saves/fallback/` that is never pruned; `checkpoint_manager` is archived and never assigned, though the Save screen still mentions checkpoints. | Prune fallbacks; fix the screen text. |
| Medium | none | .github/workflows/build-native.yml | Nothing checks that the version was bumped or that the release tag is new, and a manual dispatch from any branch also releases. No test guards `prerelease: false`. | Add the checks. |
| Medium | Shared file | game_classes.py (snapshot_team_lines) | `snapshot_team_lines` returns None for lineups edited on the Lines screen. | Accept the Lines screen's lineup shape. |
| Low | Shared file | game_classes.py (stint codes) | Both New York clubs get the stint code "NY ". | Use the abbreviation. |
| Low | none | analytics identities (database_generator.py) | Analytics identities are seeded on template teams that the database generator then deletes. | Seed after generation. |
| Low | none | ELC slide headline | The ELC slide headline never names the player. | Pass the name. |
| Low | none | staff_retirement_news | `staff_retirement_news` is written but never read. | Surface it or remove it. |
| Low | none | definitions_ledger.py | `compute_metrics("lightweight", ...)` raises SchemaError; it has no production caller yet. | Fix before wiring it in. |
| Low | none | packaging/version_info.txt | The numeric Windows file version is stuck at 0.26.78. | Bump it with VERSION. |

Correction to the first review: it said monthly development never runs. The monthly engine (`_dev_engine`, called at `game_manager.py:5158`) does run; the dead path is the weekly `_process_player_development`, because `development_engine` is never assigned.
