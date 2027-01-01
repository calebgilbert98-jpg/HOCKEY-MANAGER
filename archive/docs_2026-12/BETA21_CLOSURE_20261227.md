# Beta21 closure v0.26.61 — Prompt pack fourth pass (merged-tree integration)
Local only. No GitHub push, no upload. NOT beta-ready: Prompt 9 gate still fails.
Version bumped 0.26.60 -> 0.26.61 (VERSION, native_ui/VERSION, installer.nsi).

## Snapshot honesty (read first)
The live tree was being edited by concurrent fresh-fix lanes during
integration (spatial engine changed mid-harness; first n=48 attempt died on
the new definitions_ledger import). All proof below is on a frozen snapshot
taken 2026-12-28T01:54:39Z (~/workspace/pd-footage/beta21/tree). That
snapshot already contains partial fresh-fix edits on top of the fourth pass:
definitions_ledger instrumentation, PP opportunities redefined as advantage
sequences (denominator changed — PP% not directly comparable to beta20),
_wall_seal converted to a dt-scaled hazard, and game_manager/dressing_room
edits timestamped minutes before the freeze. The live tree has since
diverged further. Package = snapshot. Do not treat beta21 as a clean
fourth-pass-only tree, and re-verify before shipping it to Caleb.

## Merged paired n=48 (seeds 1-48, same stub fixture, shipped cap65)
Harness qa_promptpack_integration4/merged_base48.json +
diag4_merged.json (assists/SH/EN). Baseline = beta20 merged
(before4_base48.json). Lane A measured cap68 numbers (shots 30.02 etc.)
did NOT reproduce on the frozen tree — cap65 + wall-seal dt hazard cost
most of the shot recovery.

| Metric | Band | Beta20 | Merged | Paired Δ (sdΔ) | Verdict |
|---|---|---|---|---|---|
| GPG/team | 2.7-3.1 | 3.02 | **3.08** (xG 2.83) | +0.06 (1.74) | PASS |
| Shots/team | 28-32 | 27.72 | **28.41** | +0.69 (6.28) | PASS low end (lane A cap68: 30.02) |
| Attempts/team | ~55 | 40.34 | 41.26 | +0.92 | FAIL low |
| SV% | ~.900 | .891 | .889 | -0.001 | near |
| PP% pooled | 18-24 | 24.5 (67/274) | **24.1** (52/216) | — | borderline; denominator redefined, not comparable |
| NZ time % | 15-22 | 23.91 | **23.43** | -0.49 (2.89) | FAIL, improved |
| Entries/team | ~45-55 | 60.85 | **62.92** | +2.06 (9.23) | FAIL, worse |
| Controlled share | ~50% | 50.2 | **49.1** | -1.1pp | near PASS |
| Width span_y ft | hold ~41 | 41.40 | 41.09 | -0.31 | held |
| Faceoffs/game | 50-65 | 43.71 | **45.63** | +1.92 (9.20) | FAIL low, improved |
| Icing/game | 4-6 | 4.46 | **4.46** | 0.00 | PASS |
| Offside/game | 3-5 | 2.17 | **2.38** | +0.21 | FAIL low, improved |
| Penalties/game | ~6 | 5.73 | 4.90 | -0.83 | low |
| OT rate | ~23% | 20.8 | 22.9 | +2.1pp | PASS-ish |
| Assists/goal | 1.6-1.8 | 1.070 | **1.109** (28/33/39) | — | FAIL, improved (cap68: 1.162) |
| SH / EN share | ~3% / ~5% | 8.8 / 7.0 | 8.2 / 5.8 | — | SH FAIL, EN near |

## Lane C live after-arm (still running, NOT live proof)
lean10.py seed 20261228 still running at closure; latest flushed census
rollover-2027 (2028-07-01): top6F 78.04, top4D 76.00, G1 77.34,
roster >=85/80/75 = 43/164/282. Matched point Sep27: after 79.61 vs
before 79.32; Apr28 79.12; >=85 held at 45 through Apr28 (fresh 45).
Season GPG 2.725 (2026) / 2.749 (2027), SV% .913/.911. Before arm fell
80.48 -> 72.35 over 10y; after arm is only ~2 seasons in. Trajectory is
mildly encouraging, nothing more. Harvest
qa_promptpack_laneE/fourth_pass/after_seed20261228.json when it lands.

## Footage (merged snapshot, real Qt/xcb + Xvfb + x11grab + real cursor)
~/workspace/pd-footage/puck-dynasty-beta21-footage.mp4: 119.97s,
1600x1000, 30fps, 3596 frames, h264. Hub/team UI skim then Watch Live
1x ~92s (BOS@BUF P1 19:36 -> 12:57, 0-1, shots 5-7). No freeze >=1s in
watch segment (freezedetect). Contact sheet:
~/workspace/pd-footage/puck-dynasty-beta21-contact.png.
Defects seen: "BIG SAVE — Logan Girard" banner credits the shooter
(ticker: Shot Girard, Save Persson); goalie tokens half-clipped at
net/boards; skaters cluster in one end for long stretches, far half
empty; team page tables are mostly dead space with stats pushed far
right; setup screen scoring-rate label clipped at bottom; game clock
runs ~4.3x real time at "1x". Caleb-PC smoothness still unproven.

## Other lanes (from their reports, not re-proven here)
Lane B RSS: plateau PASS in measured windows (-100MB level, flat
late-season slope, deep state -73MB, save -1.6MB); continuous 10y
re-soak and Windows RSS still open. Lane C talent: diagnosis + cohort
parity settled, live 10y pending (above).

## Tests (snapshot tree)
laneA4 4/4, laneA3 3/3, beta17 spatial 17/17, positional 22/22,
calibration 6/6 + 6/6, p8 RSS 4/4, p8 retention/LTIR 6/6, laneC talent
3/3, generation 4/4, fog 6/6, p1 leftovers 8/8, planner 12/12,
conformance own runner OK 0 failures.

## Gate
P9 FAIL: NZ 23.4 / entries 62.9 / FO 45.6 / offside 2.4 / A/G 1.11 /
attempts / SH share bands; talent live 10y proof pending; RSS
continuous-soak + Windows unproven; Caleb PC + Chris first look +
human blind session open; snapshot contamination above.
Material improvement overall (shots into band, NZ/FO/offside/A/G up,
RSS plateau, talent cohort parity, tests green, real footage) — hence
the bump/package, local only: puck-dynasty-native-beta21-20261227.zip.
Next: att OZ possession length (entries root), wall-seal dt-hazard
re-tune vs cap68 shot recovery, harvest talent arm, fresh-fix
integration re-verification, human gates.
