# Feedback triage (beta ops)

How tester reports become fixes, so nothing rots in a chat log.

## Intake

Every report lands with: version, steps, expected vs actual,
repeat-from-save?, crash log / save attached? (TESTER_PACKET.md).
Missing version or steps → ask once, park as `needs-info`.

## Severity

| Sev | Meaning | Response |
|---|---|---|
| S0 blocker | Career softlock, crash on Continue, save refused/corrupted | Fix or workaround before next package; regression step added |
| S1 major | Wrong result, lost progress, dead button on a core loop | Fix in current cycle |
| S2 minor | Visual, wording, one-screen oddity | Batch with nearby work |
| Idea | Design suggestion | Logged, decided by Caleb/Chris, never silently built (freeze scope) |

## Rules

1. **Reproduce or it isn't triaged.** A report is `confirmed` only
   with a repro (save + steps, or a QA script that fails). No
   pass/fail on code existence.
2. **Every S0/S1 fix ships with a regression check** in the
   relevant `qa_*.py`, and `python3 run_regression.py` (core)
   is green before the package that claims the fix.
3. **Known-issues honesty:** confirmed-but-unfixed goes in
   KNOWN_ISSUES.md in the same package that ships without the fix.
   Fixed entries come out in the package that fixes them.
4. **Duplicates:** link to the first report, add version + "me
   too" count. Three independent reports of an S2 promote it to S1.
5. **Save-breaking anything** needs a changelog entry *before*
   release (SAVE_COMPATIBILITY.md). No exceptions for "small" ones.
6. **Close the loop:** reporter gets fixed-in-version or
   won't-fix-with-reason. Silence is not a status.

## Cadence

Triage on each package build: new reports classified, S0/S1
reproduced, KNOWN_ISSUES.md reconciled, battery run recorded in
the closure/ledger docs. Balance/design feedback routes to
archive/docs_2026-12/BETA_QUESTIONS.md gates, not the bug queue.
