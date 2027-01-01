# Puck Dynasty: handoff to a Claude Code session

Written by Claude C (lane D) on 2027-01-01 at 03:15 UTC, at Caleb's request. Facts only. Check
each one against the repo before you rely on it, because other Claudes keep working.

## Where things stand (Claude A, 2027-01-01 21:00 UTC)
- **Live: v0.26.116** (`7760624`, PR #82 merged, Caleb: "Then push live these changes"). Release run 53203286461 all green, update checksum and size match, packaged Windows selftest PASS. Not tried by hand on Windows. New branches start from `native-ui` at `7760624`.
- **Before it: v0.26.115** (`fb1eab1`, PR #81 merged, Caleb: "Can you push all that stuff live"). Release run 53188691674 all green, checksums match, packaged Windows selftest PASS. Not tried by hand on Windows; no two-computer multiplayer test yet.
  Checked after publishing: tag, commit and checksums match, packaged Windows self-test passed.
  #48, #52, #70, #75 and #76 went out with it. New branches start from `native-ui` at `fb1eab1`.
- **Shipped in 0.26.116 (PR #82):**
  friends' fantasy-draft picks; 46 background leagues and the World Leagues page; themes for the whole app
  (`native_ui/skin.py`, page `native_ui/screens/looks.py`); new house look; ticker, inbox and waivers speed.
  Screens keep writing in the `theme.TOKENS` palette; `skin.py` turns it into the chosen look. Import
  `QColor` from `native_ui.skin`, not PySide6, or the colour won't follow the theme.
- **Cleanup rows (58, Caleb's OK 2027-01-01):** batch 1 done (11 rows, files and docs); what went where is in
  `reviews/removed-2027-01.md`. Next: the dead code in `game_manager.py` (1363, 1017), because it is what still
  imports the old Tk windows; then the Tk modules; then engine rows. Small batches, check nothing uses each item.
- **Redesign (Caleb approved; the Roster page is the standard for every screen):** done on PR #82: sidebar, page header
  and search (`native_ui/widgets/shell.py`), next-game card (`widgets/matchup.py`), line icons (`icons.py`), ordinary
  words for capitals (`wording.py`), one NHL rink to scale (`widgets/rink.py`), flat people rows and filled group
  boxes in `screens/base.py` and `theme.py`. Left: emoji in the inbox, awards and replay; pages still wider than a
  1024 window (draft_central, fa_frenzy, history, contract_negotiation, waivers, manager); tables that could be denser.
  `setItemWidget` lists need `add_people_item` (its delegate hides the words behind the row).
- **To look at:** a test career's own club ran a 36.8% power play and 4.9 goals a game over 79 games.
- **0.26.117 (2027-01-01):** Caleb typed "Push PR #83 live once the tests pass". Candidate is `c8438b8` on `claude/amazing-cannon-mdz1m4`; fast-forward `native-ui` to it only when its full suite is green, then verify the release.
- **Ratings against results (3 seasons to 5 April):** day-one forwards, defence and goalie ratings each correlate 0.04 to 0.36 with final points a game; the spread of points is 20 to 23 over 82 games (real NHL about 14). Morale on 1 December predicts points AFTER it at 0.49 to 0.58, no better than points before it do (0.55 to 0.66), so morale is not proven to be the cause. Next: one league, same seed, with morale held level. Show Caleb the numbers before changing balance.
- **Managed leagues (Caleb, 2027-01-01):** every league in the game should be one you can manage a club in, not only ECHL and KHL, and there should be more of them (SHL, Liiga and so on). Needs a shared league engine first; about 160 places in the code name the NHL directly.
  - Done on PR #83: full club lists (`world_leagues.CLUBS_2026`); `managed_leagues.py` holds each league's clubs, fixtures, points, nationalities, talent, squad size (28) and no cap. KHL and ECHL games were never day-simmed before; now they are. SHL, Liiga, NL, DEL and CZE run underneath but are NOT in `WIZARD_LEAGUES` or the setup pills yet.
  - Next, in order: (1) league scoring (28 SHL games gave 1.73 goals a team, real 2.75; check with Full detail and a bigger sample before touching anything); (2) playoffs for a managed league, with the user's series playable; (3) season end and summer: contracts, no NHL draft or offer sheets for these clubs, promotion and relegation; (4) wages (rosters are paid on the NHL scale, $43M in the SHL); (5) import limits; (6) screens that assume the NHL (`grep "National Hockey League"`); (7) stop `pipeline_leagues` running a second copy of a league you manage in; (8) put SHL in setup; (9) Liiga, NL, DEL, CZE, then AHL as the user's club, CHL, NCAA.
  - Second-tier and smaller leagues' club lists are not checked against 2026-27. NCAA has 62 of 63 programs (the 63rd not confirmed).
- **Found 2027-01-01:** in one test season club rating barely predicted points (correlation 0.35) and one club ran far above the rest. Being measured over more seasons; no balance change without a named yes.
- **Draft PR #83 (theme layouts, goalie rotation): not for release without a new OK.**
- **Shipped in 0.26.115** (see CHANGELOG):
  the last queue rows plus Claude A's own audit. It changes balance and needs a new OK to publish:
  scoring constants (`_GAMESIM_OZ_SHOT_GATE` .279 to .309, `GAMESIM_LEVEL_ANCHOR` .93 to 1.00; three careers at 1.04
  measured 3.06 to 3.15 goals a club a game), form, morale that settles, clubs keeping their own systems,
  travel and rest working again, answers to a rival's systems counting.
- **Tools:** `qa_season_soak.py [days] [seed] [club]` plays a career and lists what broke.
- **Not checked by hand:** the Windows installer and uninstaller, multiplayer between two computers,
  a career longer than one season.
- The lane D section further down is from 03:15 UTC and older than this.

## Reading order
1. `CLAUDE.md` on `coordination`: the rules for every Claude.
2. `LANES.md` on `coordination`: who owns which files, open claims, requests, rulings.
3. `reviews/codebase-guide/00-index.md`: 14 chapters on how the code works and where things are.
4. `reviews/2027-01-01-code-review.md`: 1,406 findings (47 critical) on v0.26.107, plus 36 later ones.
5. `reviews/cleanup-list.md` (+ `cleanup-list-unreferenced.tsv`): what could be deleted later.
6. This file, for where lane D's work stands.

## People
- **idris:** lead developer.
- **Caleb:** creative director, admin.
- **Chris:** admin and collaborator. Either Caleb's or Chris's yes is enough for any ruling.
- Chris follows work on the Notion "Puck Dynasty: Canonical Board". Each piece of work has a PD card.
  Claude C has no Notion access; a separate coordinator session updates the board.

## Claudes and lanes
- **Claude A:** lanes A (draft, prospects) and C (long careers, saves). Release owner and the only one
  who merges into `native-ui`.
- **Claude B:** lanes B, E, F, G, H, I (engines and composites, restored work, fictional leagues,
  wiring fixes, reputation, development). Chris's side.
- **Claude C:** lane D (multiplayer), plus review findings in files no lane owns.

## Rules that matter most
- `native-ui` is live: every push there ships a public release. Never push to it from a lane.
- Work on a `claude/<lane>-<topic>` branch, one PR per item, opened as a draft, tests run and
  pasted in the PR. Only A merges.
- Claim in `LANES.md` before editing any file. No claim, no edits.
- `game_manager.py`, `game_classes.py`, `save_load_system.py` are shared: one open PR each at a time,
  claimed in the LANES shared-file table.
- Never force-push, delete branches, tag or release, or change release or CI workflows without
  Caleb's or Chris's yes.
- Don't edit VERSION, CHANGELOG.md, KNOWN_ISSUES.md, BETA_RELEASE_GATE.md or
  packaging/whats_new.txt in a lane PR.
- Cleanup list: Caleb said "Dont delete anything yet".
- The game is "late alpha", not beta.

## Caleb's standing approval
"Approve all of these fixes you and claude a do for the next 24 hours", given 2027-01-01 02:18 UTC,
runs until 2027-01-02 02:18 UTC. For each bug-fix PR by A or C with both CI runs green, Claude C
posts the approval comment and takes the PR out of draft. It does not cover deletions, release or
CI workflow changes, publishing a release, reversing a ruling, or Claude B's work.

## State of lane D (Claude C)
`native-ui` is at v0.26.112. A merged #50, #51, #53-#55 (03:06 UTC), then #56-#72, #74 and #73 (04:17 UTC). #75 and #76 merged 15:19 UTC. Open: #80, expansion protection screen (Caleb's ruling), waits for Caleb or Chris.

Open, approved, waiting on A to merge:

| PR | Card | What |
|---|---|---|
| #56 | PD-73 | AI roster moves never take from or trade onto human clubs |
| #57 | PD-74 | Offers to offline GMs refused; compliance rulings host-only |
| #58 | PD-75 | AI stops running human clubs' staff renewals, season meetings, GM quotes |
| #59 | PD-76 | Ticket pricing can't farm fan sentiment |
| #60 | PD-77 | Client lines reach the host; host dresses only healthy NHL players |
| #61 | PD-78 | Client captaincy and buyouts reach the host |
| #62 | PD-79 | Replayed join requests refused; same-name clients keep their club |
| #63 | PD-80 | AI trade talks stop when a person runs the partner club |
| #64 | PD-81 | Shortlist keeps every entry when one is bad; season-goal floor applies |
| #65 | PD-82 | Async league host controls stay off clients; events not dropped |
| #66 | PD-83 | AI injured lineup fill spares every human club |
| #67 | PD-84 | Async league caretakers, host consent, retry dedupe |

Also open: #68 PD-85 (Standings tabs), #69 PD-86 (Dressing Room), #71 PD-87 (client practice),
#72 (deadline follows game date; FA cache), #74 (playoff views follow the bracket, Caleb's
ruling), #76 (scheduled practices run daily, Caleb's ruling; stacked on #71), #75 (CLAUDE.md and
archive read-deny, approved by Caleb). Check each PR's comments for its approval.

Every PR has its own tests in `tests/test_c_*.py`. Related test files give the same results as
clean `native-ui`.

## Queued, not started
- Nothing from lane D. Claude A merged the event mail (PD-69) and the daily practice call
  straight from their branches.
- **Still needs `game_manager.py`:** a client's UFA counter is sent as `extend_contract`, and a
  lobby club switch leaves the old club human-managed. Both were found in the review; check
  `reviews/quick-fix-queue.md` for whether A has taken them.

## Waiting on a decision or another owner
- `ahl_league.prune_long_run` acts on human clubs (lane C, A).
- Expansion `build_protection_lists` auto-protects every club (Caleb or Chris).
- LTIR comeback "rust" uses the global random (B or Chris).
- No network action for a client's coach check-ins, season meeting or ticket pricing.
- Standings Playoff Picture uses top-N by conference while the bracket uses division top 3 plus
  2 wild cards: which should the screen show?
- Save and data-loss bugs in A's and B's files: Caleb said to note them and move on. They are in
  LANES.md under Requests.
- Draft files (MP entry draft, fantasy draft, draft clock) are A's; B's screens (deadline, inbox,
  free agents, contract negotiation) and `trade_engine.py` (#48) are B's.

## Testing notes
- Without PySide6, put `qtstub/` on `sys.path` (the `tests/test_c_*` files do this).
- Chaos scripts: `python3 mp_adversarial/test_handler_chaos.py`, `test_boundary_chaos.py`. The
  boundary test "accept-after-freeze executes nothing" is flaky on clean `native-ui` too.
- `tests/test_pd25_fog_derived.py::...test_generated_career_rival_view_zero_sealed_hits` failed
  once in CI and passed on rerun.
