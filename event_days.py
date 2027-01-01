# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""The league's tentpole days: draft, trade deadline, free agency.

No widgets in here, so the day loop and both interfaces can ask.
"""
from datetime import date


#: (month, day) the entry draft opens; it runs three days.
DRAFT_OPENS = (6, 23)


def is_draft_day(d=None):
    """Is this one of the draft's three days?"""
    d = d or date.today()
    return 0 <= (d - date(d.year, *DRAFT_OPENS)).days <= 2


def is_free_agency_day(d=None):
    """Free agency opens July 1."""
    d = d or date.today()
    return d.month == 7 and d.day == 1


def get_todays_event(d=None):
    """Return 'draft', 'deadline', 'free_agency', or None for the given date."""
    d = d or date.today()
    if is_draft_day(d):
        return 'draft'
    if is_free_agency_day(d):
        return 'free_agency'
    if d.month == 3 and d.day == 8:
        return 'deadline'
    return None


# event -> (subject, body, screen the button opens, button text)
EVENT_MAIL = {
    'draft': ("Draft day",
              "The NHL Entry Draft begins today.",
              "draft_central", "Open Draft Central"),
    'deadline': ("Trade deadline day",
                 "The trade deadline is today. The market closes this "
                 "afternoon.",
                 "deadline", "Open the deadline screen"),
    'free_agency': ("Free agency is open",
                    "The free agent market is open.",
                    "fa_frenzy", "Open Free Agent Frenzy"),
}
