# Puck Dynasty distribution (Steam-style)

Players get **one launcher** (Battle.net-style): the Setup download
opens the modern launcher in Install state, fetches the verified
game payload, and from then on the same window is Play / Update /
patch notes / community. The Inno Setup wizard was retired as the
visible face 2026-12-30 (Caleb: "incredibly cheap and old
fashioned"); `installer.iss` stays in-tree one release as a repair
fallback and is no longer built by CI.

## Layout
- Install: `%LOCALAPPDATA%\Programs\PuckDynasty` (per-user, no admin)
- Careers/settings/logs: `%LOCALAPPDATA%\PuckDynasty` — preserved
  across updates, reinstalls, and uninstall (opt-in delete prompt)
- Rollback backup: `<install>\.rollback` (previous version);
  `PuckDynasty.exe --rollback` restores it

## Release assets (GitHub Releases, built by CI)
1. `Puck-Dynasty-Setup-v<version>.exe` — launcher bootstrap
   (`puck_dynasty_setup.spec`, same entry script, launcher-only
   closure), first install / repair. Qt-dominated download
   (~35-55 MB expected, comparable to the old 57.8 MB Inno Setup);
   it then downloads asset 2, so first-install bytes exceed the
   Inno route — the trade for a modern face + always-latest.
2. `PuckDynasty-v<version>-update.zip` — update payload (app files)
3. `update.json` — manifest {version, payload_name, sha256, size}
4. Portable zip (existing) for testers who prefer it

## Launcher modes (one binary, `puck_dynasty_native.py`)
- `PuckDynastySetup.exe` — bootstrap, Install state
- `PuckDynasty.exe --launcher` — installed front door (shortcuts)
- `PuckDynasty.exe --game` — straight into the game (Play target)
- `PuckDynasty.exe --uninstall` — launcher uninstall surface;
  careers/settings kept unless the player opts in
- `--apply-update` / `--rollback` — existing updater helper modes

First install: launcher fetches `releases/latest`, downloads the
update payload with progress/pause/cancel, verifies SHA-256 vs
`update.json` (mismatch = refusal, nothing installed), installs
per-user, writes Desktop/Start Menu shortcuts + HKCU uninstall
entry. Offline first run cannot install (payload is not embedded)
and says so plainly with retry; installed play is fully offline.

## Update flow (`native_ui/updater.py`, `update_dialog.py`)
Launch → background check of GitHub `releases/latest` → if tag
version > `VERSION`, prompt with release notes → download payload
with progress → verify SHA-256 vs manifest → stage → temp copy of
the exe (`--apply-update`) waits for exit, backs up current install
to `.rollback`, swaps payload preserving saves/settings/logs,
relaunches. Any failure mid-swap auto-restores the backup.
`PD_NO_UPDATE_CHECK=1` disables the check.

## Code signing (HELD — no purchase made)
The Setup download and exe are **unsigned**: no certificate has
been bought. Player-facing guidance (README, QUICKSTART, tester
packet, launcher "First run & updates" card — copy lives in
`native_ui/launcher_content.py`) says so plainly: SmartScreen may
warn "Windows protected your PC" / "unknown publisher" on first
run, that is expected and not a virus detection, and the route is
**More info → check the app name is Puck Dynasty → Run anyway**,
only for a download from the official releases page; otherwise
**Don't run**. The SHA-256 in `update.json` is for the
`-update.zip` payload only, and the launcher checks it itself. No
hash is published for the Setup exe or the portable zip, so never
tell players to check those against `update.json`. Do not soften this copy or claim
signing until a certificate actually exists.
Options if/when Caleb approves a purchase, cheapest first:
- Azure Trusted Signing (~US$10/mo, identity validation, CI-friendly)
- OV certificate (~US$200-400/yr, SmartScreen reputation builds up)
- EV certificate (instant SmartScreen trust, pricier, hardware token
  or cloud HSM)
Wire in CI: sign `PuckDynasty.exe` in the payload and sign the
Setup bootstrap after its PyInstaller build, via `signtool` with
cert from CI secrets. Until then both are unsigned and SmartScreen
will warn — the launcher does not claim otherwise.
Never commit certificates or passwords. Steam itself does not
require signing, but the standalone installer does for trust.

## Local test
`python tests/test_updater.py` — simulated old→new update with
saves/settings preservation, hash-mismatch refusal, rollback.
`pytest tests/test_launcher_v2.py` — launcher state machine,
install engine, hash refusal, shortcut/uninstall plans, Qt states.
