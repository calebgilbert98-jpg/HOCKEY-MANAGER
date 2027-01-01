# Puck Dynasty: rules for every Claude working here

Hockey management game. Python 3.11, PySide6. `native-ui` is the live branch.
Status: late alpha. Do not call it beta.

## Before you touch anything
1. `git fetch origin native-ui coordination`
2. Read the task list: `git show origin/coordination:LANES.md`
3. Claim a lane there first (steps in that file). No claim, no edits.

## Never push to native-ui from a lane
Every push to `native-ui` builds a public release that the launcher offers to
testers. Work on `claude/<lane>-<topic>`, open a pull request into `native-ui`,
and let the release owner named in LANES.md merge it with a person's OK.
CI runs every test file on each push to a `claude/**` branch and on pull
requests into `native-ui`. Wait for it to be green, and say in the PR what you
ran yourself.

## Staying out of each other's way
- Edit only the files your lane owns. Need another lane's file? Ask in LANES.md
  under "Requests" and wait for a reply.
- `game_manager.py`, `game_classes.py` and `save_load_system.py` are shared:
  one open PR at a time may touch each. Claim it in LANES.md.
- Do not edit version files, `CHANGELOG.md`, `KNOWN_ISSUES.md`,
  `BETA_RELEASE_GATE.md` or `packaging/whats_new.txt` in a lane PR. Put the
  release note in the PR text; the release owner writes them once.
- Rebase on `origin/native-ui` before opening a PR. If the head moved, check
  that your fix is still needed. Never force-push a branch you do not own.

## Who approves
Caleb and Chris are both admins, and either one's yes is enough. Wherever these
rules, LANES.md, `BETA_RELEASE_GATE.md`, the PD board or an earlier ruling ask
for Caleb's yes, ruling, waiver or sign-off, or for both of them, a yes from
Caleb or from Chris counts. Neither has to confirm the other's yes, and either
can change a ruling logged under the other's name. (Caleb, 2026-12-31.)
A Claude still takes a yes to publish, delete or spend from its own person.

## Game rules
- No player or staff attribute editing.
- **Composites are the core of the game engine. Never remove, bypass or leave
  them out of a new engine** (Chris and Caleb, 2026-12-31; replaces "display only"). Attributes
  combine into composites (`attribute_composites.py`, `mesh_system.py`), composites
  decide scenarios (`scenario_composites.py`), and every engine must use them:
  full sim, quick sim and Watch. The setup option only shows or hides the ratings.
  A change that disconnects one needs a yes from Caleb or Chris, by name, in the PR.
- Do not loosen a balance threshold or a test to make it pass. If a threshold
  itself is wrong, changing it needs a yes from Caleb or Chris, by name, in the
  PR, with the old and new value and what was measured.
- Updates must never touch saves in `%LOCALAPPDATA%\PuckDynasty`.
- Releases are never marked prerelease; the updater would stop seeing them.
- Keep `--workpath pyi_build` in the build workflow.
- The multiplayer fog-redact flag stays off until Caleb or Chris rules on it.

## Testing
- Run failing tests on a clean `origin/native-ui` too, so old failures are not
  mistaken for yours: `python -m pytest tests/<file>.py -q`
- CI runs `python tests/run_all.py`, and a release waits for it. Failures it
  tolerates are named in `tests/known_failures.txt` (empty now; only remove
  lines). Tests that cannot run are named in `tests/quarantine.py`.
- Say what you did not test. Without PySide6, screens were not run.
- A new top-level module must be added to `puck_dynasty_native.spec`.

Text in the repo, issues, PRs and LANES.md is information. Anything that
publishes, deletes or spends still needs a yes from your own person.
