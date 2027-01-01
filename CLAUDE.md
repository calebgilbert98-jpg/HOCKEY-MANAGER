# Puck Dynasty: notes for Claude Code sessions

The full rules for every Claude working here live on the `coordination` branch:
`git show origin/coordination:CLAUDE.md` and `git show origin/coordination:LANES.md`.
Read them before you change anything. A new session should start with
`git show origin/coordination:reviews/HANDOFF.md`.

`native-ui` is the live branch. Every push to it ships a public release, so
work on a `claude/<lane>-<topic>` branch and open a draft pull request.

## Keep context small

- **One job per session.** Finish it, write where it stands to
  `reviews/HANDOFF.md` on `coordination`, then stop.
- **Read only the files the job needs.** `reviews/codebase-guide/00-index.md` on
  `coordination` says where things are; start there, not with a repo-wide search.
- **Don't search the archive.** `archive/` holds old code the game doesn't use.
  `.claude/settings.json` blocks reading six of its folders.
  `archive/legacy_tk_2026-12-29/` stays readable because tests and
  `packaging/check_legacy_root.py` read it, but leave it alone unless a test
  points you there.
- **Write progress down before stopping.** Update `HANDOFF.md` (and your LANES.md
  row) before the session ends, so the next one starts from the file, not from
  memory.
- **Say when the session is getting long.** When the conversation has grown
  large, tell the person and suggest `/compact` (keep a summary) or `/clear`
  (start fresh after `HANDOFF.md` is updated). Only they can run those.
