# Puck Dynasty distribution (Steam-style)

Players get **one polished installer**, then updates in-app — no
full reinstall, no re-download of the whole game by hand.

## Layout
- Install: `%LOCALAPPDATA%\Programs\PuckDynasty` (per-user, no admin)
- Careers/settings/logs: `%LOCALAPPDATA%\PuckDynasty` — preserved
  across updates, reinstalls, and uninstall (opt-in delete prompt)
- Rollback backup: `<install>\.rollback` (previous version);
  `PuckDynasty.exe --rollback` restores it

## Release assets (GitHub Releases, built by CI)
1. `Puck-Dynasty-Setup-v<version>.exe` — Inno Setup installer
   (`packaging/installer.iss`), first install / repair
2. `PuckDynasty-v<version>-update.zip` — update payload (app files)
3. `update.json` — manifest {version, payload_name, sha256, size}
4. Portable zip (existing) for testers who prefer it

## Update flow (`native_ui/updater.py`, `update_dialog.py`)
Launch → background check of GitHub `releases/latest` → if tag
version > `VERSION`, prompt with release notes → download payload
with progress → verify SHA-256 vs manifest → stage → temp copy of
the exe (`--apply-update`) waits for exit, backs up current install
to `.rollback`, swaps payload preserving saves/settings/logs,
relaunches. Any failure mid-swap auto-restores the backup.
`PD_NO_UPDATE_CHECK=1` disables the check.

## Code signing (required before public/Steam release)
Unsigned installer + exe trigger Windows SmartScreen
"unknown publisher". Options, cheapest first:
- Azure Trusted Signing (~US$10/mo, identity validation, CI-friendly)
- OV certificate (~US$200-400/yr, SmartScreen reputation builds up)
- EV certificate (instant SmartScreen trust, pricier, hardware token
  or cloud HSM)
Wire in CI: sign `PuckDynasty.exe` before Inno packaging and sign
the Setup exe after, via `signtool` with cert from CI secrets.
Never commit certificates or passwords. Steam itself does not
require signing, but the standalone installer does for trust.

## Local test
`python tests/test_updater.py` — simulated old→new update with
saves/settings preservation, hash-mismatch refusal, rollback.
