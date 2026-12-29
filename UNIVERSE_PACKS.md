# Universe Packs

A universe pack is a complete fictional hockey league you can start a
career in: invented clubs, players, salary cap, era and history.
Packs are **clean-room fictional only** — the validator requires
`manifest.fictional: true` and rejects packs without the attestation.

Start one from **Setup → Universe Packs**: generate a universe in the
wizard, load the shipped sample (`universe_pack_samples/
northern_lights_league`), or import a `.pdpack` / `.zip` / `.json`
pack. Every pack must pass validation **and** the test-sim gate
(a real round-robin through the engine) before Start unlocks.

## Format

A pack is a directory, a `.pdpack`/`.zip` archive, or a single
`.json` bundle with six sections:

| File | Contents |
|---|---|
| `manifest.json` | `format` (`puck-dynasty-universe-pack`), `format_version` (1), `id` (slug), `name`, `league_name`, `author`, `fictional: true`, `description`, `version` |
| `teams.json` | list of `{id, name, city, abbr, division, conference, arena, primary_color, secondary_color, founded}` — 4..40 clubs, unique ids/names/abbrs, colours `#RRGGBB` |
| `players.json` | list of `{id, first_name, last_name, position (C/LW/RW/LD/RD/G), age, rating 40..99, potential, salary, contract_years 0..8, team_id, pool, nationality?, attributes?}` |
| `rules.json` | `{games_per_team, salary_cap, salary_floor, playoff_teams (power of two), playoff_format (divisional/conference), scoring_rate 0.70..1.40, roster_limit, draft_rounds}` |
| `era.json` | `{name, start_year, description}` |
| `records.json` | list of `{category, holder, team_id?, season?, value?}` — fictional history |

Player pools: `roster` and `prospect` need a `team_id`;
`free_agent` and `draft_prospect` are league pools. Each club's
roster must dress a team: 20..`roster_limit` players, 12+ forwards,
6+ defensemen, 2+ goalies, and day-one payroll at or under the cap.
The slate must be buildable: `games_per_team` covers every opponent,
team-games total is even, at most ~6 meetings per opponent.

`attributes` optionally overrides individual 1..100 engine attributes
(skating, shooting, …); otherwise attributes are centred on `rating`
with deterministic spread, so a player's overall lands on the rating
the pack promises.

## Programmatic use

```python
import universe_packs as up

pack = up.create_fictional_pack(name="My League", team_count=16,
                                games_per_team=60, seed=42)
report = up.validate_pack(pack)          # ok / errors / warnings / stats
gate = up.test_sim_pack(pack)            # real engine round-robin
up.export_pack(pack, "my-league.pdpack") # or .json / a directory
pack = up.load_pack("my-league.pdpack")
up.apply_pack_to_game(game, pack, "Port Sable Voyagers", "GM Name")
```

Playoff field, cap and floor are consumed in play: the bracket is a
seeded power-of-two tournament sized by `playoff_teams` (at most
two conferences), and the pack cap/floor run through a custom-base
cap system that grows from the pack base instead of jumping to the
real league's cap path. `roster_limit`/`draft_rounds` are validated
but not yet consumed in play (fixed 23 / 7).
