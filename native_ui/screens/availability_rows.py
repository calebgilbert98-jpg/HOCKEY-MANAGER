"""Light availability rows: injuries / suspensions report spice.

Caleb (2026-12-29): the injuries report was plain text -- spice it
up a bit, NOT as much as the roster people-rows. So one compact row
per unavailable player: portrait, club-colour accent stripe (never
a text fill), position pill, clickable name, severity + return
pills coloured by severity, and a recovery timeline bar (games
served vs the diagnosed total). No OVR/POT/form/morale -- that is
the roster row's job.

Honesty rules: the diagnosed total comes from the last matching
injury_history entry apply_injury() recorded; when it is missing
(old saves, seeded injuries) the bar is omitted rather than faked.
The return date is an estimate read off the club's own upcoming
fixtures (he misses `games_remaining_injured` of them), labelled
"est." -- never presented as a medical promise.
"""
from datetime import date, datetime

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QProgressBar,
                               QPushButton, QVBoxLayout)

from native_ui.theme import TOKENS, style_text
from .base import avatar_icon, pill_label, pos_pill

# (label, pill bg, pill fg) by games still to miss. NHL speak:
# day-to-day / week-to-week / long-term, LTIR pinned to the top band.
_SEVERITY_BANDS = (
    (14, "Long-term", "#7f1d1d", "#fecaca"),
    (4, "Week-to-week", "#713f12", "#fde68a"),
    (1, "Day-to-day", "#14532d", "#bbf7d0"),
    (0, "Due back", "#155e75", "#cffafe"),
)


def severity_for(remaining, ir_status=""):
    """(label, bg, fg) severity band for an absence still to serve."""
    try:
        rem = max(0, int(remaining or 0))
    except (TypeError, ValueError):
        rem = 0
    ir = str(ir_status or "").strip().upper()
    if ir == "LTIR":
        return "Long-term · LTIR", "#7f1d1d", "#fecaca"
    for floor, label, bg, fg in _SEVERITY_BANDS:
        if rem >= floor:
            if ir == "IR" and floor >= 4:
                label = label + " · IR"
            return label, bg, fg
    return _SEVERITY_BANDS[-1][1:]  # pragma: no cover - floor 0 hits


def injury_progress(player):
    """(served, total, remaining) in team games, or (None, None, rem)
    when the diagnosed total was never recorded for this injury."""
    try:
        rem = max(0, int(getattr(player, "games_remaining_injured", 0)
                         or 0))
    except (TypeError, ValueError):
        rem = 0
    itype = str(getattr(player, "injury_type", "") or "").strip()
    hist = getattr(player, "injury_history", None)
    if isinstance(hist, list):
        for entry in reversed(hist):
            if not isinstance(entry, dict):
                continue
            if itype and str(entry.get("type", "") or "").strip() != itype:
                continue
            try:
                total = int(entry.get("games", 0) or 0)
            except (TypeError, ValueError):
                continue
            if total >= rem and total > 0:
                return total - rem, total, rem
            break
    return None, None, rem


def _as_date(value):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value or "")[:10]
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def upcoming_team_dates(league, team_name, today):
    """Sorted dates of the club's unplayed fixtures from today on.

    Reads both schedule shapes (dict entries and (date, home, away)
    tuples); played games (scores stamped) and past dates drop out.
    """
    today_d = _as_date(today)
    out = []
    for entry in list(getattr(league, "schedule", None) or []):
        try:
            if isinstance(entry, dict):
                if entry.get("event_type") == "NHL_EVENT":
                    continue
                if entry.get("home_score") is not None:
                    continue
                when = _as_date(entry.get("date"))
                home = getattr(entry.get("home_team"), "team_name",
                               entry.get("home_team"))
                away = getattr(entry.get("away_team"), "team_name",
                               entry.get("away_team"))
            elif isinstance(entry, (tuple, list)) and len(entry) >= 3:
                if entry[1] == "NHL_EVENT":
                    continue
                when = _as_date(entry[0])
                home = getattr(entry[1], "team_name", entry[1])
                away = getattr(entry[2], "team_name", entry[2])
            else:
                continue
            if when is None or team_name not in (home, away):
                continue
            if today_d is not None and when < today_d:
                continue
            out.append(when)
        except Exception:
            continue
    return sorted(out)


def return_label(remaining, upcoming_dates):
    """Return pill text: schedule-based estimate when the fixtures
    reach far enough, plain games count otherwise."""
    try:
        rem = max(0, int(remaining or 0))
    except (TypeError, ValueError):
        rem = 0
    if rem == 0:
        return "due back"
    dates = list(upcoming_dates or [])
    # He misses the next `rem` fixtures; he is back for the one after.
    if len(dates) > rem:
        when = dates[rem]
        return "est. back %s %d" % (when.strftime("%b"), when.day)
    return "back in %d game%s" % (rem, "s" if rem != 1 else "")


def _timeline(served, total, colour):
    """Recovery bar + caption, or None when the total is unknown."""
    if total is None or total <= 0:
        return None
    wrap = QVBoxLayout()
    wrap.setSpacing(2)
    bar = QProgressBar()
    bar.setObjectName("availability-timeline")
    bar.setRange(0, int(total))
    bar.setValue(max(0, min(int(served or 0), int(total))))
    bar.setTextVisible(False)
    bar.setFixedHeight(8)
    bar.setMinimumWidth(150)
    bar.setStyleSheet(
        "QProgressBar{background:%s;border:none;border-radius:4px;}"
        "QProgressBar::chunk{background:%s;border-radius:4px;}"
        % (TOKENS["surface"], colour))
    wrap.addWidget(bar)
    cap = QLabel("%d of %d games served" % (served, total))
    style_text(cap, "muted", 11, 600,
               extra="background: transparent;")
    wrap.addWidget(cap)
    return wrap


def availability_row(player, team_name="", headline="", detail="",
                     remaining=0, ir_status="", upcoming_dates=None,
                     served=None, total=None, extra_pills=(),
                     on_name=None, severity_text=None):
    """One light unavailable-player row (injury or suspension).

    Portrait + club accent stripe + pos pill + clickable name on the
    left; headline/detail under the name; severity pill, return pill
    and the recovery timeline on the right.
    """
    from native_ui.team_colors import colors as _team_colors
    tc = _team_colors(team_name) if team_name else {
        "primary": TOKENS["accent"], "on_primary": "#ffffff", "abbr": ""}
    accent = tc.get("primary") or TOKENS["accent"]
    frame = QFrame()
    frame.setObjectName("availability-row")
    frame.setStyleSheet(
        "QFrame#availability-row{background:%s;border:1px solid %s;"
        "border-left:4px solid %s;border-radius:8px;}"
        % (TOKENS["panel"], TOKENS["border"], accent))
    row = QHBoxLayout(frame)
    row.setContentsMargins(10, 6, 10, 6)
    row.setSpacing(10)

    face = QLabel()
    face.setPixmap(avatar_icon(player, tc, 38).pixmap(38, 38))
    row.addWidget(face, 0, Qt.AlignVCenter)
    row.addWidget(pos_pill(player), 0, Qt.AlignVCenter)

    info = QVBoxLayout()
    info.setSpacing(2)
    name = str(getattr(player, "full_name", "?") or "?")
    num = getattr(player, "jersey_number", None)
    if num:
        name = "%s  #%s" % (name, num)
    if on_name is not None:
        name_w = QPushButton(name)
        name_w.setObjectName("availability-name")
        name_w.setFlat(True)
        name_w.setCursor(Qt.PointingHandCursor)
        name_w.setStyleSheet(
            "QPushButton{text-align:left;font-size:14px;"
            "font-weight:800;color:%s;background:transparent;"
            "border:none;padding:0;}"
            "QPushButton:hover{text-decoration:underline;}"
            % TOKENS["text_strong"])
        name_w.clicked.connect(
            lambda _c=False, p=player: on_name(p))
    else:
        name_w = QLabel(name)
        style_text(name_w, "text_strong", 14, 800,
                   extra="background: transparent;")
    info.addWidget(name_w)
    sub_bits = [b for b in (headline, detail) if b]
    if sub_bits:
        sub = QLabel(" · ".join(str(b) for b in sub_bits))
        style_text(sub, "muted", 12, 600,
                   extra="background: transparent;")
        sub.setWordWrap(True)
        info.addWidget(sub)
    row.addLayout(info, 1)

    sev_label, sev_bg, sev_fg = severity_for(remaining, ir_status)
    right = QVBoxLayout()
    right.setSpacing(4)
    pills = QHBoxLayout()
    pills.setSpacing(5)
    pills.addStretch(1)
    for text, bg, fg in extra_pills:
        extra = pill_label(text, bg, fg)
        extra.setMaximumHeight(24)
        pills.addWidget(extra)
    sev = pill_label(severity_text or sev_label, sev_bg, sev_fg,
                     "Severity band by games still to miss")
    sev.setObjectName("availability-severity")
    sev.setMaximumHeight(24)
    pills.addWidget(sev)
    ret = pill_label(return_label(remaining, upcoming_dates),
                     TOKENS["surface_alt"], TOKENS["muted_blue"],
                     "Estimate from the club's upcoming fixtures; "
                     "the medical timeline decides")
    ret.setObjectName("availability-return")
    ret.setMaximumHeight(24)
    pills.addWidget(ret)
    right.addLayout(pills)
    timeline = _timeline(served, total, sev_fg)
    if timeline is not None:
        right.addLayout(timeline)
    row.addLayout(right)
    return frame
