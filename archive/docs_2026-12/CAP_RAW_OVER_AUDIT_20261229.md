# Cap raw-over audit — it wasn't LTIR (2026-12-29)

Local only. No pushes, no connectors.

## Year report claim
`~/workspace/puck-year-playtest-report.md` #4: "18–27 teams raw-over-cap
all season (LTIR-compliant). Relief too generous or salaries inflated
vs $113.5M cap." (Season cap was $104M; $113.5M is 2027-28.)

## Audit (seed 20261229, Toronto, bulk, native simulate_day)
Census every 15 days, NHL clubs only, before fix:

| date | raw-over | med raw | med gate | med LTIR relief | LTIR players | med roster | max roster |
|---|---|---|---|---|---|---|---|
| Sep 1 | 0 | $98.08M | $98.08M | $0 | 0 | 23 | 23 |
| Sep 16 | 24 | $106.82M | $102.53M | $0 | 10 | 26.5 | 39 |
| Oct 1 | 20 | $105.24M | $103.21M | $0 | 0 | 24 | 37 |
| Oct 16 | 14 | $103.70M | $102.73M | $0 | 2 | 24 | 36 |
| Oct 31 | 22 | $105.34M | $103.50M | $0 | 5 | 25.5 | 34 |

LTIR relief formula was correct (`max(0, hit - space_at_placement)`,
gate-basis space). Median relief $0 while 14–24 clubs sat raw-over:
the gap was not LTIR.

## Root causes
1. **Waiver-wire discount churn (main).** AI waive = demotion intent;
   the day gate counts wire men at expected buried charge and the
   23-man count excludes them, but they stayed on the NHL roster list
   counting FULL hit in the raw total until Mon/Thu clearance
   processing. Daily merit-promotion/compliance swaps kept fresh wire
   bodies rolling, so raw-over was permanent and roster lists hit
   34–39. Invariant warning named it `cap_over_raw_relief` and the
   report read that as LTIR.
2. **Summer-ceiling AI spending.** `_spendable` and daily-compliance
   `_enforce_cap` used cap+10% Jul–Sep; AI payrolls spent September
   to the summer ceiling, then shed on paper via wire discount
   instead of real money in October.
3. **FA budget never decremented.** Top-3 offers in one evaluation
   each fit the same `available_budget`; September signings stacked
   2–3× the room the GM had.
4. **Automatic LTIR.** Every 10+ game injury went on LTIR even with
   $10M+ space (relief $0): no cap benefit, only a healed activation
   that can cap-block and force sheds. IR frees the same spot.
5. **Invariant checker** ignored the summer ceiling (September camp
   payrolls = cap_over ERRORs) and didn't split raw-over cause.

## Fixes
- `waiver_logic._place_on_wire` / `waiver_system.place_on_waivers`:
  AI placement moves roster -> AHL list (assignment in transit, where
  clearance lands him anyway); raw total == gate + filler exemption.
  Claim/clearance already sweep both lists. Lineup scrubbed.
- `roster_limits.is_available` / `ir_system.dress_eligible`: wire men
  cannot dress or be recalled/promoted back next day.
- `ai_team_management._spendable` + `_enforce_cap`: AI additions and
  AI compliance price against hard cap + LTIR year-round. Human GM
  keeps the summer rule at the day gate.
- `ai_team_management._evaluate_free_agency`: decrement
  `available_budget` by AAV (salary + bonus) per offer.
- `ir_system.ai_manage_ir`: LTIR only when `expected_ltir_relief > 0`,
  else IR; IR -> LTIR upgrade when a squeeze/setback makes relief real.
- `invariant_checker`: applicable ceiling = summer ceiling + LTIR;
  raw-over warning suppressed in summer, cause split
  (LTIR / wire discount / filler) in detail + values + summary.

## After fix (same seed/path, 60 days)
| date | raw-over | med raw | med gate | LTIR players | med roster | max roster |
|---|---|---|---|---|---|---|
| Sep 16 | 4 | $102.78M | $102.36M | 8 | 23 | 25 |
| Oct 1 | 2 | $102.51M | $102.44M | 1 | 23 | 24 |
| Oct 16 | 0 | $102.52M | $102.52M | 1 | 24 | 30 |
| Oct 31 | 1 | $102.44M | $102.44M | 2 | 24 | 33 |

Remaining raw-over is genuine: LTIR relief in use or a cap-exempt
emergency filler (Florida Oct 31: $0.71M over, $0.78M filler).
Gate-over = 0 at every census, before and after. Healed-on-LTIR = 0.
LTIR placements in 60d: 15, median relief created $1.21M.

Residual, not fixed here: median buried one-way money in the AHL is
still $5.5–7.4M/club (payrolls spend to ~$102.5M gate vs $104M cap
with expensive demoted depth). That's cap-ecosystem balance, not
noncompliance; raw/gate now agree so it reads honestly.

## Tests
- New `tests/test_cap_raw_over_wire_ltir.py`: 7 tests, all pass
  (manual runner; no pytest in this VM).
- Existing: R6 LTIR 12/12, beta8 cap/LTIR 6/6, LTIR softlock 5/5,
  p8 retention/LTIR 6/6, pool promotion 10/10, watched injuries 4/4,
  R7 trade passivity 12/12, invariant selftest PASS,
  qa_invariant_checker 27/27, qa_cap_ecosystem 97/97,
  qa_cap_over_fix 26/26 (was 24/26 pre-fix: the 2 failures were the
  summer-ceiling `_enforce_cap` gap above).
- qa_slice_edge.py fails to import `checkpoint_manager` in this VM
  (pre-existing, unrelated).
