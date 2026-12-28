# Puck Dynasty — Beta checklist (native)

## Before sending a build
- [ ] `python3 run_regression.py` (core) green — one command:
      beta closure, lane C, save/MP trust, a11y, rivalry/story/
      media memory, bundle+syntax. `--quick` for a fast gate,
      `--full` adds wizard/error-hunt/MP. Soaks run separately.
- [ ] Lane B/C QA re-run or explicitly deferred with reason.
- [ ] Version bumped (VERSION + native_ui/VERSION + installer +
      CHANGELOG top entry matches).
- [ ] Zip excludes: qa_output, saves, __pycache__, .git, archive.
- [ ] SHA-256 recorded next to the download link.
- [ ] No GitHub push / public post without Caleb's say-so.

## Caleb-PC proof (owed — headless cannot prove these)
- [ ] Watch a full game: 60 Hz smoothness feel, no puck jumping,
      boards/net behaviour, banner timing, label legibility.
- [ ] Windows scaling 125/150/200%: modals, Trade Block, load screen
      clipping, topbar.
- [ ] Clean-machine install and first career start under
      5 minutes. Current beta zip is a source build (no exe /
      installer inside): Python 3.11+ + `Puck Dynasty.bat`,
      first run installs requirements.txt.
- [ ] Shop-player + presser Auto click feel in a real career.

## Known open gates (named, not silent)
- 5×10-year soaks + factor parity n=384 (deferred; fast samples in
  the closure report).
- Balance: standings spread, Art Ross concentration, PP%/OT rates,
  AdvGS shape gaps — design calls for Caleb/Chris.
- Pickle save trust: only load saves from people you trust.
- MP spectator stream transport; accessibility pass.

## Tester packet (send with every beta build)
- [ ] TESTER_PACKET.md + QUICKSTART.md + KNOWN_ISSUES.md +
      SAVE_COMPATIBILITY.md current for this version.
- [ ] Bug template (.github/ISSUE_TEMPLATE/bug_report.md) and
      triage rules (docs/FEEDBACK_TRIAGE.md) unchanged or noted.
