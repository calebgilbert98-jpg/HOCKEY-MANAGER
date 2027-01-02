# Puck Dynasty: handoff to a Claude Code session

## Claude A, 2027-01-02, 06:48 UTC
- PR #90 (draft) = 0.26.121 + #98 to #106 + all of A's night work. Full suite green on the merge; second run going on the latest commit.
- Waiting for Caleb: OK to publish it; the rest of the morale change (below); lowest staff offers; star asking prices.
- Morale: #98 took out the flat swing after games. What is left is `manager_career.update_player_happiness`: only the person's club gains
  +5 morale a week per content player, and everyone's role reads "Rotation". On the merge: league morale 73, person's club 83 to 87.
  The fix is uncommitted in A's worktree and needs a yes.
- Bare pages left: player Health, Personality, Dynamics, Scout Report; AHL stats (names clipped); lower Manager page; other leagues' playoffs.
- Exploits closed tonight: free-agent, offer-sheet and staff low offers, Simulate Offers, firing coaches for a boost each time.
  Not checked: waiver and send-down cap games.
- Systems audit, still open: LTIR returns and cap, AHL clubs holding NHL men, Full-game shot swings, 9.9 to 13.9 penalty minutes a game,
  strong system fit (paused, `reviews/system-fit-trial.md`).

## Claude (Che's project), 2027-01-02: PD-125, branch `claude/che-seize-the-chance`
- Players emerge by seizing their chance (Che's direction). Built on top of PR #101. #101 is merged. This branch is included unchanged in Claude B's PR #112; no separate PR.
- Full suite: 2 failures from one line, fixed, and the affected tests rerun. GitHub has not run it yet.
- Ratings after 3 simulated seasons: average +0.1, top 600 +0.2 to +0.3 against the same seeds without it.

## Claude (Che's project), 2027-01-02: PD-124, PR #101 (merged for 0.26.122)
- Every development option counts; skills, skating, conditioning, strength and video coaches teach.
- Full local suite green on Linux (3025 passed). GitHub's full run is green too. Chris said "yes" to merging and releasing it (2027-01-02 06:05 UTC, head `00d7967e`). Merged 2027-01-02 12:57 UTC.
- Not tested: Windows, live multiplayer, a whole season day by day, play by hand.

## Claude A, 2027-01-02 (later)
- 0.26.120 is live and checked. No OK to publish anything after it.
- PR #90 (draft): new Room page, spam limits, extension talks, Lines, Watch.
- Morale balance trial: worktree only, seasons running; needs Caleb's yes.
- System fit (strong, approved to build) is paused partway.
- Findings and the page list: `reviews/exploit-and-page-audit.md`.

**2027-01-02, Claude A:** PR #88 (0.26.120) is merged to `native-ui` (`65e3012`); its
download was still building when this was written. New draft PR: Lines attributes
(PD-100) and the second watched game (PD-96); not OKed for publishing. Strong system
fit: Caleb said yes to building it; unfinished in `reviews/system-fit-trial.md`.
**Next job:** `reviews/room-and-meetings-plan.md` (Morale, talks, meetings).
Nothing in the UI was rolled back; compared 0.26.66, .109 and .115 with live.

Written by Claude C (lane D) on 2027-01-01 at 03:15 UTC, at Caleb's request. Facts only. Check
each one against the repo before you rely on it, because other Claudes keep working.

## Where things stand (Claude A, 2027-01-02 00:30 UTC)
- **Before it: v0.26.117** (`8665f70`, PR #83 merged, Caleb: "Push PR #83 live once the tests pass"). Release run 53212189691 all green; tag `native-v0.26.117`, update.json commit, sha256 and size match. Not tried by hand on Windows.
- **Live: v0.26.119** (`3217a44`, PR #87), download checked. #84, #85, Watch naming fighters, Replay for watched games, and automatic fantasy picks that keep a person's club over the salary floor.
- **Open: PR #88, systems and talent in Watch** (0.26.120, `65e3012`; Caleb: "Yes publish 0.26.120 once the tests pass"). Trap 24.8 shots for / 23.7 against vs 28.8 / 26.5 standard; stretch breakout 42-19 now 32-30; talent to shot difference about 0.5 (was 0.06-0.17). Still open: single games swing 10-57 shots. Next after it: the same player-by-player system fit in Full games, numbers first.
- **Trial, waiting on Caleb: system fit man by man in Full games.** Numbers and the patch in `reviews/system-fit-trial.md`.
- Earlier note on 0.26.119: **Next: v0.26.119, PR #87** (`c95e13a`), approved by Caleb: "Yes check #84 and #85 on screen, then merge and publish". Claude B's #84 and #85 merged unchanged, plus Watch naming fighters and Replay reading watched games (`bulk_event_model.watched_event_log`). Publish when CI and the full suite are green: fast-forward `native-ui` to it.
- **Live: v0.26.118** (`9890f6d`, PR #86 merged, Caleb: "You have my approval to merge all work youve done and push live"). Release run 53222534347 green; tag, commit and checksum match. Not tried by hand on Windows. In it: SHL, Liiga, NL, DEL and CZE in setup, playoffs, own-league pages, summer signings (`league_market.py`), faster days. New branches start from `native-ui` at `9890f6d`.
- **Talent against systems (Caleb, 2027-01-02):** systems must keep mattering (a trap club trades goals for defence), talent must matter too, and rosters should suit some systems better than others. Today only the o-zone system reads roster fit, worth about 3% between best and worst NHL club. Claude A is trialling fit for all five systems; numbers go to Caleb before any change ships.
  - Trial done (100 Full games a club, `9890f6d`), NOT good enough, nothing changed. Now: shots 18 to 45, points spread 21.6, talent against goal difference 0.45. Roster fit in all five systems as a team multiplier: 18 to 44, 19.8, 0.49. Same plus pace, rush, pressure and shot volume at half strength: 21 to 39, 18.6, 0.45. In all three, suiting the system gives nothing once talent is allowed for. Next idea: fit player by player inside the plays.
- **Watch direction (Claude A's advice to Caleb, no ruling yet):** keep the position-based engine; same averages as Full and Quick; systems and talent you can see on the ice; system changes mid-game; Replay from real positions.
- **Waiting for a person:** PRs #84 and #85 (Claude B, fights and Watch scoring). Merge #84 first. Nobody has looked at their Watch and Replay screens.
- **Speed:** a quick game costs 59 ms, was 81 (`circumstance_shift`, `_Side.factor`, `is_goalie`, `_pos_key` remember what can't change during a game; same scores at the same seed). Yardstick before this work: a day with NHL+AHL 3.29 s, with the KHL 4.02 s (CPU, early November). Left to speed up: autosave (about 4.5 s every 7 days), daily compliance (two passes a day, mostly `callup_case`), trade market.
- **Why ratings barely predict results: the systems clubs play, in games simulated in Full.** Same clubs, 42 games each, day one: shots a game run from 18 (Winnipeg) to 46 (Ottawa); real clubs run about 24 to 34. By system: d-zone slide-match 38.9 shots, box 24.9; swarm forecheck 34.4; trap 23.9. With every club on the default system the spread in goals for drops from 0.45 to 0.26 a game and in points from 21 to 17 per 82 games. Ratings correlate with points near zero before, 0.13 to 0.29 after. `resolve_team_tactics` already damps `shot_vol` to 0.96 to 1.05, but pace (0.85 to 1.18), rush (0.73 to 1.31) and pressure (0.86 to 1.40) feed the same shot roll undamped in `simulation._resolve_offensive_zone_play`. Morale held level: points spread 24.9 against 22.8, so morale is not the cause; form neither (24.7). One season each. **No change made: needs a named yes from Caleb or Chris, and a re-check after #84 and #85.**
- **Before it: v0.26.116** (`7760624`, PR #82 merged, Caleb: "Then push live these changes"). Release run 53203286461 all green, update checksum and size match, packaged Windows selftest PASS. Not tried by hand on Windows. New branches start from `native-ui` at `7760624`.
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
- **Ratings against results (3 seasons to 5 April):** day-one forwards, defence and goalie ratings each correlate 0.04 to 0.36 with final points a game; the spread of points is 20 to 23 over 82 games (real NHL about 14). Morale on 1 December predicts points AFTER it at 0.49 to 0.58, no better than points before it do (0.55 to 0.66), so morale is not proven to be the cause. Followed up above.
- **Managed leagues (Caleb, 2027-01-01):** every league in the game should be one you can manage a club in, not only ECHL and KHL, and there should be more of them (SHL, Liiga and so on). Needs a shared league engine first; about 160 places in the code name the NHL directly.
  - Done on PR #83: full club lists (`world_leagues.CLUBS_2026`); `managed_leagues.py` holds each league's clubs, fixtures, points, nationalities, talent, squad size (28) and no cap. KHL and ECHL games were never day-simmed before; now they are. SHL, Liiga, NL, DEL and CZE run underneath but are NOT in `WIZARD_LEAGUES` or the setup pills yet.
  - Done since: playoffs (formats partly from memory; Liiga's first-round length unsure), and scoring (SHL 1.73 to 2.39 goals a club a game, KHL 2.35; still a little low).
  - Next, in order: (1) season end and summer: contracts, no NHL draft or offer sheets for these clubs, promotion and relegation; (2) club finances, which only NHL clubs have, and wages (NHL scale now, $43M in the SHL); (3) import limits; (4) other screens that assume the NHL (`grep "National Hockey League"`); (5) stop `pipeline_leagues` running a second copy of a league you manage in; (6) put SHL in setup; (7) Liiga, NL, DEL, CZE, then AHL as the user's club, CHL, NCAA.
  - Second-tier and smaller leagues' club lists are not checked against 2026-27. NCAA has 62 of 63 programs (the 63rd not confirmed).
- **Found 2027-01-01:** in one test season club rating barely predicted points (correlation 0.35) and one club ran far above the rest. Being measured over more seasons; no balance change without a named yes.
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
