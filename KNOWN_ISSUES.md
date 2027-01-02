# Known issues

Current version is **0.26.122** (the `VERSION` file is the source of
truth). This list was last fully audited at 0.26.48 on 2026-12-26
(beta8; archive/docs_2026-12/BETA8_AUDIT_20261226.md) and has **not** been re-audited line
by line since. Some items below may
already be fixed, and newer issues live in `CHANGELOG.md`. Treat it
as a floor, not the whole truth. If it's here, we know; "me too +
version" still helps. Detail/evidence: archive/docs_2026-12/BETA_CLOSURE_20261225.md,
archive/docs_2026-12/NUMBERS_LEDGER.md, archive/docs_2026-12/AUDIT_EVIDENCE_PACK.md, BETA_RELEASE_GATE.md.

**Status: late-alpha / playtest build, not beta.** The beta gate
ledger (BETA_RELEASE_GATE.md) is HOLD: most gates are BLOCKED or
UNPROVEN on the current head, scope freeze is not declared, and
real-PC install/update/rollback plus Caleb/Chris acceptance are
still owed. Nothing in this file should be read as a beta claim.

**Composite ratings (2026-12-31 ruling):** hidden by default.
Settings > Interface > "Show composite ratings on player cards"
opts in to scout-belief composite bars on the player profile.
Display only: the toggle changes nothing in the sim, AI, or
scouting, values are fog-safe (no scout read = no bars), and there
is still no attribute editing and no category-average header.

**Leagues outside the NHL (0.26.118):** wages are on the NHL scale,
club finances are not kept, scoring is a little low, and there is no
promotion or relegation yet.

**Watched games (0.26.120):** shots still swing a lot from game to game (10 to 57 a
team in testing); about 11 hits a team (the NHL has about
20), a power play near 18%, no line brawls, and the league's scoring
slider is ignored. Games watched before 0.26.119 still list raw events
in Replay.

## Unproven (not known-broken, not yet proven)

- **Long careers:** beta8 soak (on beta7 code, fresh seeds) reached
  2 seeds x 3 champion seasons + year-4 partial, 1 seed stuck in
  season 1 (LTIR dead-end, fixed in beta8), 1 season-1 partial --
  the 5-year target was NOT reached and there is no 5y claim. A
  fresh single-version 5y soak on beta8 code is still owed.
  Advance is now deterministic for a given save+seed (RNG state
  persists in saves; beta8), so soak trajectories are reproducible.
  Memory: save-transient peak cut sharply in beta8; projected soak
  peak ~0.9-0.95GB is a projection, not a re-soak measurement.
- **Engine parity:** paired n=256/path (beta8): bulk 2.703 /
  quick 2.740 / coarse 2.715 / watched 2.568 / playoff 2.723
  GPG/team. Watched is 0.135 below bulk (target ~0.10); coarse and
  playoff PP% (18.1/17.9) sit just under the 19-22 band vs
  bulk/quick ~22.5; GameSim talent/injury factor sensitivity
  remains larger than bulk/quick. Closer, not one sport yet.
- **Caleb-PC / real Windows:** install on a clean machine, DPI
  scaling 125/150/200%, visualizer 60 Hz smoothness feel, and the
  human click battery have only been tested headless. Your report
  here is the proof.
- **Art Ross concentration:** fresh soak (beta7 code, 6 seasons)
  leader 147.0+-7.6 vs lightweight season harness 125.5+-8.8 --
  the discrepancy is unresolved and no star-weight retune has
  been made on it. NHL band 110-135. Tuning/design call pending.

## Design calls pending (behaviour is intentional until decided)

- **Scoring environment:** PP% / OT rate / standings spread
  final targets are a Caleb/Chris call (archive/docs_2026-12/BETA_QUESTIONS.md).
- **Save-scumming:** no ironman mode. The random state is saved, so
  reloading and doing the same things gives the same results; doing
  something different first can change them. Accepted for now.
- **Team preselected** in New Career (first in list) and menu
  density (69 items) -- blind-play friction, IA call pending.

## Known limitations

- **Salary as a talent signal:** decided and built in 0.26.51
  (`salary_cap_system` `MARKET_*`). Salary is still a partial public hint
  of ability; it has not been re-measured since.
- **Ironman/durability:** decided and built in 0.26.51 (`injury_data`
  `IRONMAN_*`). How often players now play a full season has not been
  re-measured since.

- **Colourblind-safe palette** reaches migrated semantic tones
  (beta8 design-system pass: inline styles 905 -> 81). Direct
  token reads and HTML span colours stay standard-mode; numbers/
  letters are always printed alongside, so nothing is colour-only.
- **Sound** is procedural (horn/crowd/whistle/confirm). No music,
  no per-team horns. Volume is Low/Medium/High in Settings > Sound.
- **Localization:** English only. ~1,800 hardcoded UI strings in
  native_ui, no translation framework yet (deferred past beta).
- **Accessibility:** focus rings, screen-reader names, interface
  scale and keyboard shortcuts are in; a full screen-reader pass
  on a real Windows reader is still owed.
- **Multiplayer** is LAN/VPN, same-version, host-authoritative.
  Spectator feed exists; treat MP as the least-tested surface.
- **Data:** "Utah Hockey Club" (now Mammoth), lottery clubs ranked
  12-16 can't move up yet (the odds of #1 are the NHL's), duplicate generated names at large DB
  sizes, players generated/fictional (real data only in
  cap/dead-cap/NTC tables).
- **Mod support:** CSV roster import only (Game > CSV Roster
  Import) to start a NEW career with a hand-built league. There
  is no attribute editing anywhere -- no player/staff editor, no
  live-league CSV export to edit and re-import (removed
  2026-12-30). CSV-imported leagues still have no draft pool
  or AHL shell beyond the file (setup regenerates staff/FA
  systems around it). Roster-source licensing options:
  ROSTER_SOURCE_OPTIONS.md.
- **Legacy saves:** pickle-era saves load via a restricted reader;
  only load saves from people you trust (SAVE_COMPATIBILITY.md).

## Not bugs

- Menu items greyed out before a career exists (hover for reason).
- Scoring slider only affects new careers; a running career keeps
  its league rule.
- A save that fails its integrity check being refused — that is
  the protection working. Send us the file.
- Extension signed in the final contract year does not change
  this season's cap hit — it activates at expiry, by design.
