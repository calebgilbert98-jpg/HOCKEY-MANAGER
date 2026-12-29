# Staff Market + Single Development Authority (Item 9)

## Staff market (`staff_market.py`)

One gate for every staff hire. Before Item 9 the pieces were
disconnected: `staff_poaching.offseason_staff_poach` and
`reputation_system.staffer_from_retired_player` had no callers,
`sign_free_agent_staff` hired anyone passed to it (including a rival's
contracted staffer, at any salary, into a duplicate unique chair, with
payroll summed without severance), AI assistant hires checked no budget
and stamped no contract, and renewals re-signed through the budget.

- **Candidates** — `candidates(league, team, role, date)`: the unified
  market (free-agent pool + overseas + approachable rival staff:
  expiring or AHL-assignment in the offseason, per
  `can_approach_staff`), each with ask (`staff_market_ask`), source and
  approach verdict. The Free Agents > Staff tab renders this list with
  source labels ("Free agent" / "Overseas" / "Poachable from X (1y
  left)" / "Ex-player") and a staff-budget line; the AI pass reads the
  same list.
- **Hire gate** — `hire_staff(...)`: terms sanity (salary > 0, 1–5y),
  approach rules, unique chairs (GM/HC per assignment), **staff-budget
  bind** (payroll incl. severance dead money + salary ≤ budget),
  acceptance vs ask (promotion pull, lifer drag), removal from the
  source club/pool with in-house successor promotion when a head coach
  is poached, contract stamp. User UI (`sign_free_agent_staff`, after
  its board gate), MP hire, AI hiring and poaching all land here.
  `team_can_afford_staff` now uses `staff_payroll()` (severance
  included) — analytics/scouting hires inherit the bind.
- **AI hiring** — `ai_staff_market_pass` runs each offseason in
  `League.end_of_season` after the contract tick: bounded poaching
  lane first, then NHL clubs fill vacant chairs (HC, 2 assistants,
  goalie coach, head scout) from the pool/overseas market, best
  affordable fit (philosophy fit, cost discipline), offers escalating
  1.05→1.3× ask on a decline. Pool-first filling prevents musical
  chairs; lateral poaches only land in a vacant chair. AHL affiliates
  are excluded (parent club's business).
- **Contracts** — renewals (user inbox decision and AI auto-renew)
  refuse to re-sign a club already over its staff budget; the staffer
  walks to the market. AI renewal reputation falls back to market
  reputation when career reputation was never seeded (it walked
  everyone).
- **Candidates generation** — `replenish_pool` keeps every hireable
  role above its floor after each offseason; scout poaching in
  `analytics_scouting` now obeys approach rules (expiring only).
- **Veterans retire into staff** — `veteran_to_staff` in
  `immortality.process_retirements` (≤12/yr): earned eligibility
  (400+ GP or reputation ≥65, leadership gate), role from position
  (goalie→goalie coach, D→assistant/skills, F→assistant/skills/pro
  scout), attrs seeded from hockey IQ/leadership with a rookie-coach
  discount, icon/favourite-team stamps via
  `staffer_from_retired_player`, into the free-agent pool with news.

10-offseason soak (32 synthetic clubs, `qa_item9_staff_dev/
curves_audit.py`): all chairs filled every year, zero over-budget
clubs, 19–39 market moves/yr, pool depth maintained.

## Single development authority (`development_authority.py`)

Attribute growth had many independent writers, several uncapped
(star nudge +3/mo, practice spam, weekly skills, season-goal +4×2) and
prospects drew monthly + pipeline-weekly texture simultaneously, all
stacking on the EOS yearly curve. Now every in-season writer passes
one gate and the yearly curve settles against the same ledger:

- **Ceiling** — no positive delta above potential cap +3 per attribute,
  none at all once overall ≥ cap+1; emergency fillers never develop.
- **Texture budget** — monthly / pipeline / star / practice / weekly
  skills / season-goal / training collectively add at most
  `texture_budget(age)` points/season (14 at ≤20 … 2 at 32+). Sources
  decide *where* points land, not how many exist.
- **EOS settlement** — `age_one_year`'s rolled points are reduced by
  texture granted beyond the expected 4, so the season total is the
  yearly curve + normal texture regardless of source mix. Decline
  settles the same way. Ledger (`player.dev_ledger`, archived to
  `dev_ledger_history`) renders in Development > Development Authority.

10y curves audit (age 18→28, monthly+EOS, n=120/grade): peaks ordered
A+ 89.1 / A 86.1 / B 80.1 / C 72.1 / D 63.3 against caps 90/87/82/76/69,
peak ages 23.6–26.9, zero over-cap; B goalie 80.8 (later peak), late
bloomer peaks later/lower, early peak earlier, env ±0.2 moves peak
∓~0.9. Stacking bound: star+practice-spam cohort peak within 0.3 of
normal (was unbounded). Veteran decline 85→80.8 at 35→76.5 at 38.
