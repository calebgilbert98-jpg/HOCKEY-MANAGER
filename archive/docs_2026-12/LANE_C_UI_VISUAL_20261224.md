# Lane C — UI/visualizer re-audit vs EHM native (2026-12-24)

Target: `HOCKEY-MANAGER-native-ui` (PySide6). Sources: `HOCKEY-MANAGER-fix`
+ `HOCKEY-MANAGER-visual-break` Dec 23–24 reports. Sim/data files untouched.
No GitHub, no package. Screens: 72 files in `native_ui/screens/` =
69 registered + hub = **70 navigable** (+ base/systems_common helpers;
`records` is a redirect to Stats/Records tab by design).

## Evidence gates (all run this lane, offscreen Qt 6.12.1, real GameManager)
- `qa_lane_c/qa_lane_c.py` **36/36 PASS**: back/forward+context, name
  resolution (exact/substring/payload/garbage), modal clamp+wrap, Trade
  Block sort/multi, standings name-column-only, watch clean default/
  numbered token/carrier ring/puck outline/interp easing, replay scrub+
  checkpoint seek+garbage guards, **all 70 screens show**.
- `qa_lane_c/harness.py`: 12 key screens × {1280×800, 1920×1080} =
  24 screenshots in `qa_lane_c/shots/`, all instantiate, hscroll_max=0.
- Replay seek: cold-to-300 ≈11–41ms, warm-back ≈9–37ms (300 synthetic
  events; checkpoint every 64). Caleb-PC/DPI proof still owed (below).

## Deficiencies found → fixed this lane
1. **Player profile + Free Agents screens never constructed.**
   `_build_header(p, team)` / `_build_header(layout)` overrode
   `BaseScreen._build_header()` called from `__init__` → TypeError on
   every open; nav swallowed it, user stranded. Renamed
   `_fill_header`/`_build_fa_header`. This alone broke every name click.
2. **No back/forward at all** (Esc dumped to hub, context lost).
   History stack with player/team context, topbar ◀ ▶, Alt+Left/Right,
   Backspace, mouse thumb buttons, Esc=back. Forward truncates on new nav.
3. **Right-click/double-click names only on 4 screens** (roster/lines/
   camp/scouting); 35 QTableWidget screens had dead names.
   App-level `NameActionFilter`: right-click/Menu-key menu + double-click
   profile/team on every table/list without its own custom menu
   (payload → exact → longest-substring resolution; draft/lines/etc.
   double-click meanings preserved).
4. **Modal clamp bypassed**: `dialogs/modal.py` claimed all dialogs route
   through it; 388 raw QMessageBox/QDialog sites don't. App-level
   `DialogClampFilter`: clamp to 92% screen (non-destructive wanted size),
   wrap long labels, keep on-screen; Esc = top dialog (Qt) then back.
5. **Dashboard dead panels**: NEXT GAME/DIVISION/TEAM LEADERS/RECENT
   FORM/SCHEDULE/MILESTONES headers weren't links. Wired + tooltips.
6. **Standings**: any-cell click navigated (accidental), duplicate
   `cellClicked` connections accumulated per refresh on 2 tables, view
   pills clipped at 1280 ("eague Overview"), PTS column ~600px.
   Name-column-only, connect-once, two-row controls, Team col 320px.
7. **Trade Block**: plain text lists, no sort/multi/right/double-click,
   salaries all **$0** (legacy `player.salary`; contract salary is real).
   Sort OVR/Age/Salary/Name, ExtendedSelection multi-remove,
   double-click profile/negotiate, contract salary. QListWidget = no
   CTk widget-storm/BadAlloc class; selection never rebuilds.
8. **Visualizer choppy + cluttered**: 100ms snapshot teleport, generic
   blue/red unnumbered tokens, invisible puck, winprob/momentum/tension/
   matchup strip default-on, 2× default, scorebug without shots/strength.
   Now: 60fps easing interpolation (snap only >60ft), EHM home-colour /
   away-white tokens with jersey numbers, gold carrier ring, puck 2.2ft
   white outline, meters opt-in (📈 toggle), 1× default, scorebug
   shots + PP/strength pill. (Label GC trap: keep Python ref or Qt
   child label vanishes — fixed, QA-asserted.)
9. **Replay had no scrubber** (Dec 23 Tk had full-game scrubber) and
   cold seek re-consumed from event 0; rink tiny (fitInView before
   sizing, no resize refit). Scrub slider with 60ms coalesced drag +
   exact release, 64-event checkpoints, forward-seek from cursor,
   garbage seek ignored, resize refit, puck outline parity.
10. **Topbar brand clipped at 1280** ("PUCK DYNAS"), window floor
    1280×800, topbar section lit for only 6 screens, unknown-screen
    silent. Responsive topbar, floor 1024×640, full section map,
    status-bar message on unknown screen.

## Exhaustive Dec 23–24 UI/visual checklist
Status: PORTED (this lane) · ALREADY (native had it, verified) ·
SUPERSEDED (Qt/native makes Tk fix moot) · BLOCKED (named gate).

### Visualizer (VISUAL_BREAK A–D, RED_FLAGS #2/#10/#11/#13/#14/#15, BETA visualizer)
| Item | Status | Evidence |
|---|---|---|
| Broadcast visualizer default Watch | ALREADY | watch.py rink+tabs; screenshots |
| Scorebug clock/shots | PORTED | shots added; team-colour pills still BLOCKED (text bug) |
| Strength pill PP/EN | PORTED | from on-ice counts; EN label not distinguished |
| Winprob/momentum meters | ALREADY→opt-in | 📈 Meters toggle, hidden default (clean broadcast) |
| Tension/matchup strip | ALREADY→opt-in | same toggle |
| PBP feed + period summaries | ALREADY partial | Text tab/ticker; period summaries unverified |
| Three Stars | ALREADY | `_show_three_stars` |
| Clickable players/live line | ALREADY | rink click card, box-score click |
| Carrier ring | PORTED | gold ring follows token |
| Numbers labels | PORTED | jersey on token, QA |
| Names/off label modes | BLOCKED | next: label-mode cycle button |
| Shot map | ALREADY | Shot Chart tab |
| Shot trails/skate marks/hit bursts | BLOCKED | decoration; opt-in only if added |
| Goal banner + slow-mo replay | BLOCKED partial | ticker+hold exist; no banner/slow-mo |
| BIG SAVE banner / role labels | BLOCKED | event-stream presentation |
| Pause, 1/2/4× | ALREADY | speed combo, 1× default now |
| Auto pace, −10s | BLOCKED | step buttons substitute in replay |
| Next Big Moment, Sim to End | ALREADY | replay + watch |
| Full-game scrubber | PORTED | replay slider, coalesced |
| Scrub coalesce ≤60ms | PORTED | QA + code |
| Cold seek/checkpoint prebuild | PORTED | 64-event checkpoints; no bg prebuild needed at this scale |
| Smoothness/jerk/target smoothing | PORTED (presentation) | 60fps easing; engine jerk BLOCKED (sim lane) |
| Chrome/feed 10Hz | ALREADY | 100ms pump; render 60Hz separate |
| Formation DP/cache, overlap solver | BLOCKED | visualizer_engine not in native; sim owns positions |
| Net barrier/tunneling/swept boards | BLOCKED | sim/physics lane; avoid sim files |
| Too-many-men/goalie-return/shootout/event dedupe | BLOCKED | sim stream lane |
| Garbage speed/seek/dims guards | PORTED/ALREADY | replay seek guards QA; combos constrain speed |
| Clean default, clutter opt-in | PORTED | strip hidden, QA screenshot |
| Camera modes full/puck/player | ALREADY | camera toggle + click-follow |
| Screenshot export crop-to-camera | BLOCKED | no export feature in native |
| Panel spill/FPS z-order/after-destroy | SUPERSEDED | Qt layout/lifecycle |
| Stars hide on scrub-back | BLOCKED | verify with real completed game |
| MP spectator presentation-only | BLOCKED | native watch sims locally; no host stream transport |
| Legacy visualizer fallback env | SUPERSEDED | native is the UI |
| DPI 125/150/200%, real-PC smoothness | BLOCKED | Caleb PC gate (below) |

### Parity/UI (BETA_BLOCKER Dec 23, IMPROVEMENTS/SPRINT3 Dec 24, LEAD_AUDIT)
| Item | Status | Evidence |
|---|---|---|
| Names clickable everywhere | PORTED | NameActionFilter + profile fix |
| Standings team links | PORTED | name-column only, QA |
| Right-click everywhere | PORTED | filter; custom menus preserved |
| Back navigation/history | PORTED | history+context, QA |
| Dashboard links | PORTED | all panel headers wired |
| Blocker/modal responsive+clamp+wrap+Esc | PORTED | DialogClampFilter, QA |
| Trade Block sort/multi/right/double/no-rebuild | PORTED | QA + screenshot; Shift+F10 via context event |
| Trade Block BadAlloc/widget storm | SUPERSEDED | QListWidget, 3 lists |
| Profile crash | PORTED | root was BaseScreen clash (also Free Agents) |
| Load clipping | BLOCKED | save screen shows; no clipping repro headless — Caleb PC |
| Season Flow/auto-advance | ALREADY | season_flow screen |
| Lines cancel/revert | ALREADY | snapshot revert in lines.py |
| Inbox free-text search | ALREADY | `_matches_search` |
| Presser flow | ALREADY partial | inbox presser actions; Auto-answer click economy unverified |
| Shop-player bulk (188→2 clicks) | BLOCKED | single-player Shop only; bulk compare next |
| xG on box score | BLOCKED | not in boxscore dialog |
| Staff attribute editing | BLOCKED | no editor found in staff_detail |
| Grayed menu items w/ reasons | BLOCKED | menus always enabled |
| Scoring slider 70–140% | SUPERSEDED partial | settings scoring_level select; no slider |
| Offseason programs/season goals UI | ALREADY | screens registered+show |
| CTk Manager/Tactics/TradeBlock | SUPERSEDED | native screens |
| Cancellable advance | ALREADY partial | sim_progress dialog; thread audit is sim lane |
| Combo blank/bind/RowList cap | SUPERSEDED | Qt widgets |
| Installer/bats/crash/quickstart | BLOCKED | release lane; no package this task |
| Accessibility (colourblind/reduced-motion/font scale) | BLOCKED | LEAD_AUDIT #14; home/away token contrast helps only |
| GUI clickthrough matrix | PORTED | qa_lane_c 36/36 + 24-shot matrix (headless) |

## Remaining deficiencies / next / solutions (ranked)
1. **Caleb PC gate** (blocks "smooth/DPI/load-clip" claims): 60Hz watch
   feel, Windows 125/150/200% scaling, Trade Block + modal at 720p–1440p,
   load-screen clipping repro. Headless ≠ his monitor/fonts.
2. **Watch a real full game end-to-end** in native (this lane used
   synthetic snapshots + empty-state screenshots): banner/scorebug/
   strength/Three Stars/stars-scrub-back, replay of a completed game.
3. Label modes (numbers/names/off), goal/BIG-SAVE banner + slow-mo,
   Auto pace, −10s, team-colour scorebug pills, screenshot export.
4. Bulk shop-player/compare-all; xG box score; staff attr editor;
   grayed menu reasons; scoring slider UI (sim wiring = other lane).
5. Hub hero black label backgrounds; hub panels sparse at season start;
   rink letterbox dead space (cap view height to rink aspect);
   standings `load_team_name` safe-call log spam (fallback works);
   menu bar + topbar duplicate nav (EHM has one) — design call.
6. MP spectator stream; accessibility pass; name-filter index rebuild
   is 30s-cached substring scan (~2k names, right-click only — fine).

## Files changed (native_ui only + qa_lane_c + this report)
`main_window.py`, `widgets/name_actions.py` (new), `dialogs/modal.py`,
`dialogs/shortcuts.py`, `screens/watch.py`, `screens/replay.py`,
`screens/standings.py`, `screens/trade_block.py`,
`screens/player_profile.py`, `screens/free_agents.py`.
