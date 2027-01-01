"""Updates & Community -- the launcher surface (Battle.net-style).

One screen, reachable from the main menu footer: current version +
update status wired to the real updater, patch notes parsed from
the bundled CHANGELOG.md (offline-safe), and community cards that
only point at real destinations (the project's GitHub releases /
issues / home). No fake counts, news or posts.

Dynasty Navy by default (#1d3f7d headers, #3d7bff accents,
#b9d4fa header text -- Caleb's approved hub palette); body surfaces
come from theme TOKENS so it sits with the rest of the game.
"""
import html
import threading

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPushButton,
                               QTextBrowser, QVBoxLayout, QWidget)

from .base import BaseScreen
from native_ui import launcher_content as lc
from native_ui import updater
from native_ui.theme import TOKENS, style_text

NAVY = "#1d3f7d"
ROYAL = "#3d7bff"
HEADER_TEXT = "#b9d4fa"


class LauncherScreen(BaseScreen):
    title = "Updates & Community"

    # Injectable seams for tests / filming (mocked checker, no net).
    checker = staticmethod(updater.check_for_update)
    opener = staticmethod(
        lambda url: QDesktopServices.openUrl(QUrl(url)))

    _check_done = Signal(object, object)  # manifest, error

    def _build_header(self):
        # Own header row below replaces the identity band (no
        # duplicate "UPDATES & COMMUNITY" title over itself).
        pass

    def _build_body(self):
        self._manifest = None
        self._entries = lc.load_patch_notes()
        self._check_done.connect(self._on_check_done)
        self.setStyleSheet(f"""
            QFrame#launcher-card {{
                background: {TOKENS["panel"]};
                border: 1px solid {TOKENS["border_strong"]};
                border-radius: 12px; }}
            QLabel#launcher-card-head {{
                background: {NAVY}; color: {HEADER_TEXT};
                border-radius: 8px; padding: 7px 12px;
                font-size: 13px; font-weight: 800;
                letter-spacing: 2px; }}
            QPushButton#launcher-primary {{
                background: {ROYAL}; color: #ffffff; border: none;
                border-radius: 9px; padding: 11px 18px;
                font-size: 15px; font-weight: 800; }}
            QPushButton#launcher-primary:disabled {{
                background: {TOKENS["surface"]};
                color: {TOKENS["faint"]}; }}
            QPushButton#launcher-btn {{
                background: {TOKENS["panel_alt"]};
                color: {TOKENS["text"]};
                border: 1px solid {TOKENS["border_strong"]};
                border-left: 5px solid {NAVY};
                border-radius: 9px; padding: 10px 16px;
                font-size: 14px; font-weight: 700;
                text-align: left; }}
            QPushButton#launcher-btn:hover {{
                border-left-color: {ROYAL}; color: #ffffff; }}
            QTextBrowser#launcher-notes {{
                background: {TOKENS["panel"]}; color: {TOKENS["text"]};
                border: 1px solid {TOKENS["border_strong"]};
                border-radius: 12px; padding: 10px 14px; }}
        """)

        head = QHBoxLayout()
        back = QPushButton("‹  Main Menu")
        back.setObjectName("launcher-btn")
        back.setCursor(Qt.PointingHandCursor)
        back.clicked.connect(
            lambda: self.main_window.show_screen("main_menu"))
        head.addWidget(back)
        title = QLabel("UPDATES & COMMUNITY")
        style_text(title, "text_strong", 24, 900,
                   extra="letter-spacing:2px; background:transparent;")
        head.addWidget(title)
        head.addStretch(1)
        ver = QLabel(f"Version {updater.current_version()}")
        style_text(ver, "muted", 13, 700)
        head.addWidget(ver)
        self._layout.addLayout(head)

        cols = QHBoxLayout()
        cols.setSpacing(12)
        cols.addWidget(self._left_column(), 5)
        cols.addWidget(self._notes_card(), 7)
        self._layout.addLayout(cols, 1)
        self.set_update_state()  # not_checked render

    # ---------------------------------------------------------- left
    def _card(self, heading):
        card = QFrame()
        card.setObjectName("launcher-card")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)
        head = QLabel(heading)
        head.setObjectName("launcher-card-head")
        lay.addWidget(head)
        return card, lay

    def _left_column(self):
        wrap = QWidget()
        col = QVBoxLayout(wrap)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(12)

        card, lay = self._card("GAME UPDATE")
        self._status_head = QLabel("")
        style_text(self._status_head, "text_strong", 19, 900,
                   extra="background:transparent;")
        self._status_head.setWordWrap(True)
        lay.addWidget(self._status_head)
        self._status_detail = QLabel("")
        style_text(self._status_detail, "muted", 13,
                   extra="background:transparent;")
        self._status_detail.setWordWrap(True)
        lay.addWidget(self._status_detail)
        row = QHBoxLayout()
        self._check_btn = QPushButton("Check for updates")
        self._check_btn.setObjectName("launcher-btn")
        self._check_btn.setCursor(Qt.PointingHandCursor)
        self._check_btn.clicked.connect(self.check_now)
        row.addWidget(self._check_btn, 1)
        self._update_btn = QPushButton("Update now")
        self._update_btn.setObjectName("launcher-primary")
        self._update_btn.setCursor(Qt.PointingHandCursor)
        self._update_btn.clicked.connect(self._start_update)
        row.addWidget(self._update_btn, 1)
        lay.addLayout(row)
        col.addWidget(card)

        card, lay = self._card("COMMUNITY")
        self._community_btns = {}
        for c in lc.COMMUNITY_CARDS:
            btn = QPushButton(f"{c['title']}\n{c['body']}"
                              .replace("&", "&&"))
            btn.setObjectName("launcher-btn")
            btn.setCursor(Qt.PointingHandCursor)
            btn.setToolTip(c["url"] or "Bundled with the game")
            btn.clicked.connect(
                lambda _c=False, card=c: self._open_card(card))
            lay.addWidget(btn)
            self._community_btns[c["key"]] = btn
        col.addWidget(card)

        latest = lc.latest_release(self._entries)
        if latest:
            card, lay = self._card(
                f"WHAT'S NEW IN {latest['version']}")
            body = latest["body"]
            if len(body) > 340:
                body = body[:340].rsplit(" ", 1)[0] + "…"
            lbl = QLabel(body)
            style_text(lbl, "muted", 13,
                       extra="background:transparent;")
            lbl.setWordWrap(True)
            lay.addWidget(lbl)
            btn = QPushButton("Read the full patch notes")
            btn.setObjectName("launcher-btn")
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(
                lambda: self._notes.verticalScrollBar().setValue(0))
            lay.addWidget(btn)
            col.addWidget(card)
        col.addStretch(1)
        return wrap

    def _open_card(self, card):
        if card["kind"] == "bundled":
            self._notes.verticalScrollBar().setValue(0)
            self._notes.setFocus()
        elif card["url"]:
            self.opener(card["url"])

    # ---------------------------------------------------------- notes
    def _notes_card(self):
        card, lay = self._card("PATCH NOTES")
        self._notes = QTextBrowser()
        self._notes.setObjectName("launcher-notes")
        self._notes.setOpenExternalLinks(True)
        self._notes.setHtml(self._notes_html())
        lay.addWidget(self._notes, 1)
        return card

    def _notes_html(self):
        if not self._entries:
            return ("<p>Patch notes aren't bundled with this build. "
                    f"Read them at <a href='{lc.RELEASES_URL}'>"
                    "the releases page</a>.</p>")
        current = updater.current_version()
        parts = []
        # Released versions first (what players actually got);
        # unreleased development notes after, clearly tagged.
        ordered = ([e for e in self._entries if not e["unreleased"]]
                   + [e for e in self._entries if e["unreleased"]])
        for e in ordered:
            tag = ""
            if e["version"] == current:
                tag = (" <span style='color:#7fb0ff'>"
                       "· you're on this version</span>")
            elif e["unreleased"]:
                tag = (" <span style='color:#e8b34b'>"
                       "· in development</span>")
            date = f" — {html.escape(e['date'])}" if e["date"] else ""
            note = (f" <span style='color:#9aa4b8'>"
                    f"({html.escape(e['note'])})</span>"
                    if e["note"] else "")
            body = html.escape(e["body"]).replace("\n", "<br>")
            parts.append(
                f"<h3 style='color:{HEADER_TEXT};margin:14px 0 4px'>"
                f"{html.escape(e['version'])}{date}{tag}{note}</h3>"
                f"<p style='color:{TOKENS['text_soft']};"
                f"margin:0 0 6px'>{body}</p>")
        return "".join(parts)

    # ---------------------------------------------------------- state
    def set_update_state(self, manifest=None, error=None,
                         checked=False):
        """Render an update state (also the film/test seam)."""
        self._manifest = manifest
        state = lc.classify_update_state(
            updater.current_version(), manifest, error, checked)
        self._state = state
        self._status_head.setText(state["headline"])
        self._status_detail.setText(state["detail"])
        self._update_btn.setEnabled(state["can_update"])
        self._update_btn.setText(
            f"Update to {state['new_version']}"
            if state["can_update"] else "Update now")
        return state

    def check_now(self):
        self._check_btn.setEnabled(False)
        self._status_head.setText("Checking for updates…")
        self._status_detail.setText(
            "Asking the update server. Patch notes and the game "
            "itself work offline either way.")

        def work():
            try:
                found = (self.checker(), None)
            except Exception as exc:  # offline: plain, non-blocking
                found = (None, exc)
            try:
                self._check_done.emit(*found)
            except RuntimeError:
                pass    # the launcher was closed while it looked
        threading.Thread(target=work, daemon=True).start()

    def _on_check_done(self, manifest, error):
        self._check_btn.setEnabled(True)
        self.set_update_state(manifest, error, checked=True)

    def _start_update(self):
        if not self._manifest:
            return
        from native_ui.update_dialog import UpdateDialog, UpdateFlow
        flow = UpdateFlow(UpdateDialog(self), self._manifest,
                          parent=self)
        self._flow = flow  # keep alive
        flow.prompt()

    def refresh(self):
        # Patch notes are bundled/static; only the version tag in
        # the header could move after an in-place update relaunch,
        # which rebuilds the window anyway.
        pass
