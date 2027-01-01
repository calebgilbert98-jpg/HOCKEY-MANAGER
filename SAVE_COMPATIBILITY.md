# Save compatibility promise (playtest builds)

What we promise testers, and what we do not:

## The promise

1. **A save made by a playtest build loads in that build and in later
   playtest builds of the same 0.26.x line**, unless a changelog entry
   explicitly says otherwise *before* you download the new build.
   If we ever have to break saves, the changelog and
   KNOWN_ISSUES.md will say so in the release that breaks them —
   never silently.
2. **Saves are data-only (PDSS envelope) with an integrity
   fingerprint.** A corrupt, truncated or tampered save is refused
   with a clear error. It is never half-loaded and never silently
   "repaired" into a different career.
3. **Loading never modifies the save file.** If a load fails, your
   file on disk is untouched; keep it and attach it to the bug
   report (see TESTER_PACKET.md).
4. **Older legacy (pickle-era) local saves** load through a
   restricted reader. Only load saves from people you trust —
   that warning is in the game and it is real.
5. **Multiplayer snapshots** are signed PDSS envelopes; unsigned or
   wrongly-signed state from a host is rejected outright. Host and
   clients must run the same version (mismatch = clear error, not
   a desync).

## Not promised

- Saves from the old Tk/web lines, or from other forks, loading
  perfectly. They may load; treat anything odd as a bug report,
  not a betrayal.
- Forward compatibility: an older build opening a newer save.
  Downgrading mid-career is unsupported.
- That balance tuning will not change your league's future. Tuning
  changes apply going forward; your saved history is not rewritten.

## Tester habit that saves careers

Keep one backup copy of your `.hm` before each new build and before
big moments (draft, deadline, playoffs). If a new build refuses
your save, that backup + the crash log is exactly what we need.
