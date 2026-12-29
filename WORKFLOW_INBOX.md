# Workflow Inbox (Item 7)

The inbox is a workflow, not a pile: only decisions that matter stop
Continue, deadlines are unmistakable, duplicates collapse, names are
hyperlinks, and views/columns are the GM's own.

## Tiers (`workflow_inbox.classify`, one source for inbox + hub + Continue)
- **⛔ Blocker** — undecided typed decision whose deadline is today or
  past. The only inbox tier in `get_continue_state`. Stale mail >30d
  past deadline demotes to Decision so an orphaned message can never
  deadlock the calendar.
- **⏳ Decision** — undecided typed decision with time left. Counted
  down in the row and reader; Continue advances freely.
- **FYI** — news, notices, decided mail, optional pressers, and
  generic `requires_response` mail with no inbox action (media
  interview requests). Urgent flags alone never promote FYI.

## Deadlines (game calendar, never wall clock)
Windows are the real mechanics: trade offers 14d (stale-expiry),
offer-sheet match 7d (CBA), trade-alt 3d, arbitration walk-away 2d
(48h), RFA qualifying 7d, buyout 15d, staff renewal 14d, contract
counter / media fine 7d. `send_email_to_user/team` stamp
`game_date_sent` + `response_deadline` centrally at send; old saves
derive sent+window and wall-clock stamps that disagree are ignored.

## Dedupe
By decision identity (action + negotiation/player/staff + team), not
byte identity: regenerated copies collapse to one row (×N badge), one
Continue stop, fuller copy shown. FYI keys include the game date, so
recurring notices on later days still land.

## Hyperlinks
Reader From/Subject/body and a Linked chip row link player names to
profiles and team names to team pages (exact ids first, then known
mentions). Continue blocker "Open Inbox" lands on the exact message.

## Custom columns / saved views
Columns: Tier, Deadline, Sender, Subject (always), Category, Date,
Flags. Built-in views (Workflow, Blockers, Decisions, FYI, Unread)
plus GM-saved views (filter+search+columns), persisted in QSettings
(user-level, survives saves/careers) with last view restored.

## Hub
Inbox tile badge shouts `⛔ N` only when blockers exist; otherwise it
is the plain unread count. Tile sub names pending decisions.
