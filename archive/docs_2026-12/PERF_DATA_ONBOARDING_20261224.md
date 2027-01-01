# Perf / data / onboarding lane — 2026-12-24 (native-ui)

Method: headless probe (seed 42, wizard Default NHL+AHL, Toronto,
quick detail) under 4-soak contention — CPU-time is the metric, wall
is contention noise. Plus static audits. Soaks untouched.

## 4. Target-PC perf

| Question | Verdict | Evidence |
|---|---|---|
| Install/package size | OPEN (trimmed) | No dist/ build in tree; total exe size unmeasured until a Windows PyInstaller run. Bundle datas measured: 33.9MB → 10.9MB after trim (below). Qt+Python runtime will dominate the rest. RELEASE_CHECKLIST only asserts exe ≥5MB — too weak to catch bloat. |
| Startup headless | PASS (engine) / OPEN (Qt window) | import game_manager 0.11 CPU-s, GameManager() 0.05 CPU-s, RSS 25MB. No PySide6 in this VM, so Qt window creation unmeasured; module count (337 root .py, 95 native_ui files) suggests seconds, not tens of seconds — verify on Caleb PC. |
| New-career generation | PASS | apply_startup_settings (Default wizard) 4.49 CPU-s, RSS 113MB. |
| Advance day/season | PASS w/ spike | Dec24 perf lane: 1.92 CPU-s/day in-season ⇒ ~6–7 min CPU per bulk season (~210 days). Worst day: Oct 1 development spike 15.2 CPU-s — a visible freeze, worse on low-end. Fresh Sep-advance probe starved by soak contention (7 CPU-s in 7:44 wall at nice 19); not re-measured. |
| Memory | PASS | Fresh career 113MB RSS headless (+Qt est. 80–150MB). Season-2029 save load 509MB RSS (perf lane, after trim fix). 8GB machine comfortable; 4GB tight alongside a browser. |
| DPI/scaling 100/125/150 | OPEN | Qt6 default high-DPI scaling (no policy override in run()); in-app Interface scale 100/125/150% scales theme fonts/padding, fixed panels resize on revisit. Window floor 1024×640 logical; topbar compacts <1280. No real-Windows proof — already on BETA_CHECKLIST Caleb-PC list (125/150/200%). |
| Low-end estimate | OPEN | At ~½ this VM's single-core speed: generation ~9s, day advance ~4s in-season, Oct-1 spike ~30s freeze, bulk season ~13 min. The spike is the low-end pain point, not steady-state. |

Fix shipped: spec datas trimmed — icons/ (6.8MB) and Tk-era
banners/logo/background (~16MB) have no native-UI reader (only
assets/portraits + web_portraits + theme json load at runtime).
Datas 33.9MB → 10.9MB (−68%). Rink PNG kept for the GAME_VIEWER
fallback path. VERSION/QUICKSTART/CRASH_REPORTING added to datas.

## 5. Data / content

Fresh Default census (seed 42): 32 NHL + 30 AHL teams (pre-fix),
5,314 team players + 1,200 FA + 1,008 draft prospects = 7,522 pool
(the "~8,000" label is honest; roster caps bite below total_players).

| Question | Verdict | Evidence |
|---|---|---|
| Team names | FAIL (minor) | "Utah Hockey Club" (renamed Utah Mammoth 2025-26), "NY Islanders/Rangers", "Montreal" unaccented. Rename is keyed through real_cap_data/real_ntc_data/media/records + old saves — design/data call, not a drive-by fix. |
| AHL structure | FAIL → FIXED | AHL generated 30 teams (real: 32); Abbotsford+Henderson never existed; last two NHL clubs affiliate-less. Affiliations were index-order: most clubs got another club's farm team, and AHL rosters read the parent's ahl_roster, so wrong players showed. Fixed: 32 AHL everywhere (wizard + all LEAGUE_STRUCTURES), explicit real 32/32 affiliation map w/ fallback. Verified synthetic: 32 paired, 32 unique, TOR→Marlies, FLA→Charlotte, VGK→Henderson, WSH→Hershey. |
| Roster shape | PASS/FAIL | NHL exactly 23/club, positions perfectly uniform (128 per skater slot, 96 G) — template-clean, not organic. Age median 27, max 33, zero 35+ NHLers (no old veterans). Min dressed OVR 29. |
| AHL shell pool | FAIL (open) | Each AHL shell owns a 127-player roster (3,810 players = 72% of team pool) separate from the parent's ahl_roster (median 19) that AHL screens/sim actually read. Likely dead weight in generation/save/monthly ticks — but shape change invalidates soak comparability; needs owner call. |
| Names | FAIL (minor) | 5,314 team players, only 3,598 unique names; top duplicate ×9. Name pools exhaust at Default size. |
| Nationality mix | PASS-ish | NHL: CAN 47% USA 24% Other 8% SWE 7% CZE 5% RUS 5% FIN 3% (real ≈41/29/—/9/3.5/5/5). Canada-heavy, USA-light; "Other" is a player-visible label. |
| Payroll/contracts | PASS | Payroll $81.5M–$103.2M, median $99.4M; none over $104M cap or under $78M floor day one. Salary median $3.98M, max $20.5M, min $825k (above $775k league min). 8-yr deals exist (9) — NHL allows 8 only re-signing own player. |
| Rules vs NHL | MIXED | Cap $104M (2026-27 announced) ✓, floor $78M = 75% ratio (real gap ≈$26M) ✓-ish, 23-man ✓, 50-contract ✓ (soft gate by design), 84-game ✓ (new CBA), draft 7 rounds × 7 years of picks ✓, waiver eligibility table = real CBA ✓, waiver period 2 days ✓, league minimum schedule ✓. Lottery FAIL: bottom-11 only, worst team 25.5% (real: 16 non-playoff teams, 18.5/13.5/11.5…0.5, max +10 jump, two draws) while the comment claims "Real NHL numbers". Tanking-payoff design call — not fixed here. |
| Editor/modding | FAIL (thin) | Staff attribute editor exists (1–20, commissioner-style). No player editor (jersey number only), no CSV/EHM roster import wired into native UI (importers exist in tree, unreachable), no mod surface. Freeze scope defers mod workshop; player editor is the gap a beta tester will ask for first. |
| Custom leagues | FAIL (thin) | Wizard: NHL/AHL/ECHL/KHL toggles + sim detail + DB size + playoff format. No custom team count, no custom league creation, no expansion-at-setup (expansion exists in-season). ECHL/KHL team names generated, not real. |

## 6. Onboarding / docs

| Question | Verdict | Evidence |
|---|---|---|
| Tutorial/first-run | FAIL | No tutorial, no first-run guidance, no welcome flow. Setup wizard has hints; hub relies on blocker cards. QUICKSTART.md exists but was not in the packaged bundle — now added to spec datas. 37 docs/*.md guides also unpackaged (dev-facing). |
| Tooltips | MIXED | 74 setToolTip calls vs 396 QPushButton creations; icon-only/topbar nav largely untooltipped; setup difficulty/league pills untooltipped. Text-labelled buttons mostly fine. |
| Help | MIXED | "?" shortcuts dialog exists (good). No in-app help/manual screen. |
| Error messages | MIXED | 331 modal dialogs; 66 interpolate raw exception text ({e}) to the player; 162 print-only "[tag] … failed" diagnostics invisible in the windowed exe. Save-corruption and setup-unavailable messages are human and actionable (good model). |
| Crash reporting | FAIL → FIXED | Path works (version/platform/traceback, no save data) but: packaged exe is windowed so the crash was invisible (print only), same-second crashes overwrote each other, VERSION wasn't bundled (report would say "unknown"), GameManager init failure stranded the player on a team-less setup wizard. Fixed: Qt crash dialog when an app exists, microsecond+pid filenames, version lookup across bundle locations, unwritable-install-dir fallback, loud init failure with dialog + exit. Retested: unique files, Version 0.26.43. |
| DB-size labels | PASS (hint fixed) | Labels match measured pools, but the hint under the pills never updated when a different size was picked. Wired to selection. |

## Fixes shipped this lane
1. AHL 30→32 teams + real 32/32 affiliations (database_generator,
   new_game_setup, ahl_league docstring).
2. Bundle datas −23MB; VERSION + QUICKSTART + CRASH_REPORTING bundled
   (puck_dynasty_native.spec).
3. Crash visibility/uniqueness/version + loud init failure
   (crash_report.py, puck_dynasty_native.py).
4. DB-size hint follows selection (native_ui/screens/setup.py).

## Open (owner/design calls)
- Utah Mammoth rename + NY/Montreal naming (keyed data + saves).
- Lottery odds to real NHL table (tanking payoff).
- AHL shell 127-player pool trim (soak comparability).
- Player editor / roster import surface; custom league sizes.
- Tutorial/first-run flow; in-app help.
- Windows proof: package size, Qt startup, DPI 125/150, clean install.
