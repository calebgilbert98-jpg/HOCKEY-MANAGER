# Club Finances (Item 4)

Every top-flight club — yours and the AI's — runs a real set of books.
Open **Finances > Club Finances** for the dense one-screen view: cash,
season profit, revenue/expenses vs forecast, attendance, board room,
the full P&L, board budgets, pricing controls, sponsorship/media, last
home gate, season history, and the league money table.

## Revenue

- **Gate receipts** — every home game (regular, preseason at reduced
  realization, playoffs at a premium) books attendance × your average
  ticket price. 12% goes into the league revenue-sharing pool and is
  redistributed in equal shares monthly.
- **Concessions & merch margin** — per-fan spend scaled by your
  concessions price index, booked at net margin.
- **Sponsorship** — a named multi-year contract (2–4 years) priced off
  market size and recent performance; it renews at season rollover.
- **Local media** — market-scaled, re-priced each season.
- **Central media** — equal shares for every club, cap-linked.
- **Merchandise** — market and fan-sentiment scaled.

## Expenses

Player cash payroll (NHL + farm + signing bonuses), staff payroll,
arena operations (fixed monthly + per home game), travel,
admin/marketing, league dues/insurance, and interest if the club is
overdrawn. Cash carries across seasons; deep losses trigger a recorded
owner injection (at a board-confidence cost) and a cash mountain above
$150M is dividended to the owner.

## Markets and arenas

Each club has a market index (Toronto/NY Rangers/Montréal at the top,
Winnipeg/Utah/Buffalo at the bottom; fictional clubs get a stable
hash-derived market) and an arena capacity. Market drives the fair
ticket price, sponsorship, local media, merch and the board budgets.
A median market at a fair price and .500 hockey roughly breaks even at
a cap payroll; big markets print money; small markets are board-bound
well under the cap and must choose between payroll and profit.

## Board budgets bind

Each season the board sets a **player-cash budget** and a **staff
budget** from the club forecast (market, arena, your pricing, cash,
board confidence), with a one-time transition allowance so a committed
roster is never an instant fire sale. The budgets are enforced:

- AI clubs' spendable room is capped by their board room — a
  cash-poor AI club stops adding salary until it sheds cash.
- Your signings that would take committed player cash over the board
  budget are refused with the numbers named (league-minimum fillers
  and cap-floor compliance are exempt, as with the board-confidence
  gate).
- Staff hiring checks the staff budget (existing rule, now board-set).

## Pricing decisions

Ticket price and concessions index are yours to set, with a live
preview of expected attendance and gate. Demand is elastic and
elasticity rises past the fair price: the first 10% is absorbed by
diehards, a 60% gouge empties the building and drags fan sentiment,
which also makes the building quieter (arena atmosphere reads expected
fill). Fair or fan-friendly pricing lifts sentiment. Sustained
overpricing keeps costing morale monthly. AI clubs re-price monthly by
expected gate+concessions minus a morale penalty — they price near
fair, not at the gouge optimum, and a desperate board prices for cash.

Pricing also feeds next season's board budget through the forecast:
price the building empty and the board budgets from the smaller gate.

## Save/load

The whole money state is one plain dict per club and round-trips
through saves (including multiplayer snapshots). Old saves backfill
lazily with market/arena/sponsorship/board budgets on first use.
Player budget, bonus spending, board confidence and fan sentiment —
previously reset on every load — now save too.
