"""Item 7 workflow inbox: only due decisions stop Continue."""
from datetime import date, timedelta
from types import SimpleNamespace as NS

import workflow_inbox as wi
from game_classes import EmailMessage

TODAY = date(2026, 12, 29)


def msg(**kw):
    base = dict(sender="League Office", subject="Hello", content="Body",
                category="League", game_date_sent=TODAY)
    base.update(kw)
    return EmailMessage(**base)


def trade(sent_days_ago=0, **kw):
    return msg(sender="Boston Bruins", category="Trade",
               subject="Trade offer from Boston Bruins",
               action_type="trade_offer",
               action_data={"negotiation_id": "n1"},
               game_date_sent=TODAY - timedelta(days=sent_days_ago), **kw)


# -- tiers -------------------------------------------------------------------

def test_fyi_never_blocks_however_urgent():
    m = msg(is_urgent=True, is_important=True, priority=4)
    assert wi.classify(m, TODAY)[0] == wi.TIER_FYI
    assert wi.continue_blockers([m], TODAY) == []
    assert wi.deadline_label(m, TODAY) == ""


def test_decision_with_time_left_does_not_stop_continue():
    m = trade(sent_days_ago=1)  # 14d window, 13 left
    tier, dl, days = wi.classify(m, TODAY)
    assert tier == wi.TIER_DECISION and days == 13
    assert wi.continue_blockers([m], TODAY) == []
    assert "Due in 13d" in wi.deadline_label(m, TODAY)


def test_due_today_and_overdue_block():
    due = trade(sent_days_ago=14)
    assert wi.classify(due, TODAY)[0] == wi.TIER_BLOCKER
    assert "DUE TODAY" in wi.deadline_label(due, TODAY)
    over = trade(sent_days_ago=16)
    assert wi.classify(over, TODAY)[0] == wi.TIER_BLOCKER
    assert "OVERDUE 2d" in wi.deadline_label(over, TODAY)
    blockers = wi.continue_blockers([due, over], TODAY)
    # Same negotiation = same decision = ONE stop.
    assert len(blockers) == 1
    assert blockers[0]["action_id"] == "inbox"


def test_stale_overdue_demotes_no_deadlock():
    m = trade(sent_days_ago=14 + wi.STALE_OVERDUE_DAYS + 5)
    tier, _dl, days = wi.classify(m, TODAY)
    assert tier == wi.TIER_DECISION and days < -wi.STALE_OVERDUE_DAYS
    assert wi.continue_blockers([m], TODAY) == []
    assert "stale" in wi.deadline_label(m, TODAY)


def test_decided_mail_is_fyi():
    m = trade(sent_days_ago=20, action_done=True)
    assert wi.classify(m, TODAY)[0] == wi.TIER_FYI


def test_game_day_and_presser_never_block():
    gd = msg(action_type="game_day", requires_response=True,
             game_date_sent=TODAY - timedelta(days=3))
    pp = msg(action_type="postmatch_presser", requires_response=True,
             game_date_sent=TODAY - timedelta(days=3))
    assert wi.classify(gd, TODAY)[0] == wi.TIER_DECISION
    assert wi.continue_blockers([gd, pp], TODAY) == []


def test_offer_sheet_uses_stamped_match_deadline():
    m = msg(action_type="offer_sheet_match", requires_response=True,
            action_data={"player_id": "p1",
                         "match_deadline": (TODAY + timedelta(days=2)).isoformat()})
    tier, dl, days = wi.classify(m, TODAY)
    assert (tier, days) == (wi.TIER_DECISION, 2)
    assert "Due in 2d" in wi.deadline_label(m, TODAY)


def test_wallclock_deadline_ignored_for_game_calendar():
    # Old producers stamped date.today()+3 (wall clock). Sent on the game
    # calendar with a 7d window: derived deadline must win.
    m = msg(action_type="contract_counter", requires_response=True,
            response_deadline=date(2031, 1, 1))
    assert wi.deadline_for(m, TODAY) == TODAY + timedelta(days=7)


def test_stamp_message_fills_deadline():
    m = msg(action_type="arbitration_walkaway", requires_response=True,
            game_date_sent=None)
    assert wi.stamp_message(m, TODAY) is True
    assert m.game_date_sent == TODAY
    assert m.response_deadline == TODAY + timedelta(days=2)
    fyi = msg(game_date_sent=None)
    wi.stamp_message(fyi, TODAY)
    assert fyi.response_deadline is None


# -- dedupe ------------------------------------------------------------------

def test_dedupe_same_decision_tweaked_copy():
    a = trade(sent_days_ago=14)
    b = trade(sent_days_ago=14, content="Regenerated copy, same deal")
    pairs = wi.dedupe_messages([a, b], TODAY)
    assert len(pairs) == 1 and pairs[0][1] == 2


def test_dedupe_fyi_recurring_later_day_kept():
    a = msg(subject="Weekly report", game_date_sent=TODAY)
    b = msg(subject="Weekly report",
            game_date_sent=TODAY - timedelta(days=7))
    assert len(wi.dedupe_messages([a, b], TODAY)) == 2
    c = msg(subject="Weekly report", game_date_sent=TODAY)
    assert len(wi.dedupe_messages([a, c], TODAY)) == 1


def test_sort_blockers_first_then_deadline():
    fyi = msg(subject="News")
    soon = trade(sent_days_ago=12)
    soon.action_data = {"negotiation_id": "n2"}
    due = trade(sent_days_ago=14)
    ordered = [m.subject for m, _n in wi.sort_workflow(
        wi.dedupe_messages([fyi, soon, due], TODAY), TODAY)]
    assert ordered[0] == due.subject and ordered[-1] == "News"
    counts = wi.tier_counts([fyi, soon, due], TODAY)
    assert counts == {"blocker": 1, "decision": 1, "fyi": 1,
                      "unread": 3, "due_soon": 1}


# -- links -------------------------------------------------------------------

def _index():
    star = NS(id="p1", full_name="Sebastian Aho")
    other = NS(id="p2", full_name="Andrei Svechnikov")
    team = NS(team_name="Carolina Hurricanes", roster=[star, other],
              ahl_roster=[], prospects=[])
    opp = NS(team_name="Boston Bruins", roster=[], ahl_roster=[],
             prospects=[])
    game = NS(league=NS(teams=[team, opp], free_agents=[],
                        draft_prospects=[], prospects=[]),
              database_manager=None)
    return wi.build_name_index(game), star


def test_message_links_ids_and_mentions():
    index, star = _index()
    m = msg(sender="Boston Bruins",
            subject="Offer sheet: Sebastian Aho — match or take picks?",
            content="Carolina Hurricanes must decide on Sebastian Aho. "
                    "Andrei Svechnikov is not involved.",
            action_type="offer_sheet_match",
            action_data={"player_id": "p1",
                         "offering_team_name": "Boston Bruins"})
    links = wi.message_links(m, index)
    labels = [label for _k, label, _t in links]
    assert labels[0] == "Sebastian Aho"          # exact id first
    assert "Boston Bruins" in labels
    assert "Carolina Hurricanes" in labels        # mention
    assert "Andrei Svechnikov" in labels
    assert len(labels) == len(set(labels))        # deduped


def test_linkify_escapes_and_links_once():
    index, star = _index()
    links = wi.message_links(
        msg(content="Sebastian Aho <script> Sebastian Aho",
            action_data={"player_id": "p1"}), index)
    html = wi.linkify_html("Sebastian Aho <script> Sebastian Aho", links)
    assert "<script>" not in html and "&lt;script&gt;" in html
    assert html.count('href="player:p1"') == 2
    assert html.count("<a ") == 2


# -- custom views / columns ----------------------------------------------------

def test_views_roundtrip_and_validation():
    view = {"name": "My due trades", "filter": "decision",
            "search": "trade", "columns": ["deadline", "bogus"]}
    raw = wi.views_to_json([view] + wi.BUILTIN_VIEWS)
    back = wi.views_from_json(raw)
    assert len(back) == 1                       # builtins not persisted
    assert back[0]["columns"] == ["deadline", "subject"]  # subject forced
    assert wi.views_from_json("not json") == []
    assert wi.validate_view({"name": "  "}) is None
    assert wi.matches_view_filter(trade(14), "blocker", TODAY)
    assert not wi.matches_view_filter(msg(), "decision", TODAY)


# -- Continue integration ------------------------------------------------------

def test_get_continue_state_respects_tiers():
    from game_manager import GameManager
    gm = GameManager.__new__(GameManager)
    gm.current_date = TODAY
    gm._headless_sim = False
    gm.game_manager = None
    gm.league = None
    gm.user_team = NS(team_name="Carolina Hurricanes",
                      inbox=NS(messages=[msg(is_urgent=True),
                                         trade(sent_days_ago=1)]))
    # Compliance helpers need a real club; stub the ones that would
    # fail-closed on this bare namespace.
    gm._cap_compliance_blocker = lambda: None
    gm._ltir_compliance_blocker = lambda: None
    gm._floor_compliance_blocker = lambda: None
    label, blockers = gm.get_continue_state()
    inbox_blockers = [b for b in blockers
                      if str(b.get("id", "")).startswith("inbox_decision")]
    assert inbox_blockers == []          # FYI + not-due decision: no stop

    gm.user_team.inbox.messages.append(trade(sent_days_ago=14))
    _label, blockers = gm.get_continue_state()
    inbox_blockers = [b for b in blockers
                      if str(b.get("id", "")).startswith("inbox_decision")]
    assert len(inbox_blockers) == 1      # due decision stops, once
    assert inbox_blockers[0]["action_label"] == "Open Inbox"

    gm._headless_sim = True
    _label, blockers = gm.get_continue_state()
    assert [b for b in blockers
            if str(b.get("id", "")).startswith("inbox_decision")] == []


def test_soft_presser_has_no_countdown():
    m = msg(action_type="postmatch_presser", requires_response=True,
            response_deadline=date(2026, 12, 31))
    assert wi.deadline_for(m, TODAY) is None
    assert wi.deadline_label(m, TODAY) == "" or "Due" not in wi.deadline_label(m, TODAY)


def test_generic_response_wallclock_stamp_bounded():
    # Media interview mail: requires_response but no typed inbox action,
    # so there is nothing to decide in the inbox. FYI, never a stop --
    # however old, whatever its wall-clock stamp says.
    sent = date(2026, 10, 5)
    m = msg(requires_response=True, game_date_sent=sent,
            category="Media",
            response_deadline=date(2026, 12, 31))
    assert wi.classify(m, sent)[0] == wi.TIER_FYI
    assert wi.continue_blockers([m], date(2026, 12, 31)) == []
