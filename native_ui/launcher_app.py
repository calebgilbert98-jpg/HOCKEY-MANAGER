"""Puck Dynasty launcher -- the Battle.net-style front door.

One window, no wizard: hero art, one huge Play / Install / Update
button, what's-new + patch-note cards, community cards, version and
settings. Same binary serves every role:

  PuckDynastySetup.exe        first run -> Install state
  PuckDynasty.exe --launcher  installed -> Play / Update state
  PuckDynasty.exe --game      straight into the game (Play target)

Design bar (Caleb 2026-12-30): a new game, not a 2005 installer.
Dynasty Navy family matching the approved hub (#1d3f7d tiles,
#3d7bff royal, #b9d4fa header text), large type, generous spacing,
cards with subtle borders, custom chrome -- no grey bevels, no
Next/Back, no default Qt dialog look anywhere.
"""
import os
import subprocess
import sys
import threading

from PySide6.QtCore import Qt, QTimer, Signal, QObject
from PySide6.QtGui import (QColor, QFont, QLinearGradient, QPainter,
                           QPainterPath, QPixmap)
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout,
                               QLabel, QMenu, QProgressBar, QPushButton,
                               QScrollArea, QVBoxLayout, QWidget,
                               QMessageBox)

from native_ui import launcher_content, launcher_core, updater

NAVY = "#1d3f7d"
ROYAL = "#3d7bff"
ICE = "#b9d4fa"
BG = "#070d1a"
PANEL = "#0e1729"
PANEL2 = "#12203c"
BORDER = "rgba(127,176,255,0.22)"
TEXT = "#eef4ff"
MUTED = "#9db4d8"
FAINT = "#6f87ad"

FONT = "'Segoe UI', 'Noto Sans', sans-serif"


def _fmt_size(n):
    if not n:
        return ""
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit in ("B", "KB") \
                else f"{n:.1f} {unit}"
        n /= 1024.0


def _logo_pixmap(size):
    try:
        from native_ui.app_icon import logo_path
        path = logo_path()
    except Exception:
        path = None
    if not path:
        return None
    pm = QPixmap(path)
    if pm.isNull():
        return None
    # Circular crop: the logo art is a ring on black; a disc reads
    # as an app icon, a black square reads as a sticker.
    scaled = pm.scaled(size, size, Qt.KeepAspectRatioByExpanding,
                       Qt.SmoothTransformation)
    x = (scaled.width() - size) // 2
    y = (scaled.height() - size) // 2
    scaled = scaled.copy(x, y, size, size)
    out = QPixmap(size, size)
    out.fill(Qt.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.Antialiasing)
    clip = QPainterPath()
    inset = max(2, int(size * 0.055))  # inside the art's black corners
    clip.addEllipse(inset, inset, size - 2 * inset, size - 2 * inset)
    p.setClipPath(clip)
    p.drawPixmap(0, 0, scaled)
    p.end()
    return out


class _Signals(QObject):
    progress = Signal(int, int, float)   # done, total, bytes/sec
    status = Signal(str)
    finished = Signal(str)               # installed version
    failed = Signal(str)
    manifest = Signal(object)            # dict or None
    check_failed = Signal(str)


class _Hero(QWidget):
    """Full-bleed hero: navy gradient, rink lines, light streaks."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(300)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        grad = QLinearGradient(0, 0, w, h)
        grad.setColorAt(0.0, QColor("#0a1730"))
        grad.setColorAt(0.55, QColor(NAVY))
        grad.setColorAt(1.0, QColor("#0a1226"))
        p.fillRect(0, 0, w, h, grad)
        # Ice sheen diagonal.
        sheen = QLinearGradient(0, h, w, 0)
        sheen.setColorAt(0.0, QColor(61, 123, 255, 0))
        sheen.setColorAt(0.7, QColor(127, 176, 255, 46))
        sheen.setColorAt(1.0, QColor(185, 212, 250, 0))
        p.fillRect(0, 0, w, h, sheen)
        # Rink markings, faint: centre circle + blue lines + red line.
        cx, cy = int(w * 0.72), int(h * 0.52)
        p.setPen(QColor(185, 212, 250, 52))
        for r in (150, 96):
            p.drawEllipse(cx - r, cy - r, r * 2, r * 2)
        p.setBrush(QColor(185, 212, 250, 70))
        p.setPen(Qt.NoPen)
        p.drawEllipse(cx - 5, cy - 5, 10, 10)
        p.setBrush(Qt.NoBrush)
        for frac, col in ((0.58, QColor(61, 123, 255, 90)),
                          (0.86, QColor(61, 123, 255, 90)),
                          (0.72, QColor(239, 68, 68, 80))):
            p.setPen(col)
            x = int(w * frac)
            p.drawLine(x, 0, x, h)
        # Bottom fade into page background.
        fade = QLinearGradient(0, h - 90, 0, h)
        fade.setColorAt(0.0, QColor(7, 13, 26, 0))
        fade.setColorAt(1.0, QColor(BG))
        p.fillRect(0, h - 90, w, 90, fade)
        p.end()


def _label(text, size=14, color=TEXT, weight=400, spacing=0):
    lab = QLabel(text)
    lab.setWordWrap(True)
    lab.setStyleSheet(
        f"color:{color}; font-family:{FONT}; font-size:{size}px;"
        f" font-weight:{weight}; letter-spacing:{spacing}px;"
        " background:transparent; border:none;")
    return lab


def _card():
    card = QFrame()
    card.setStyleSheet(
        f"QFrame {{ background:{PANEL}; border:1px solid {BORDER};"
        " border-radius:16px; }")
    return card


class LauncherWindow(QWidget):
    def __init__(self, target=None, demo=False, demo_state=None):
        super().__init__()
        self.demo = demo
        self.target = target or launcher_core.default_install_dir()
        self.control = launcher_core.DownloadControl()
        self.signals = _Signals()
        self.manifest = None
        self.installed = launcher_core.detect_install(self.target)
        initial = "installed" if self.installed else "not_installed"
        if demo_state:
            initial = demo_state
            if demo_state in ("installed", "update_ready"):
                self.installed = {"version": updater.current_version(),
                                  "exe": os.path.join(
                                      self.target, "PuckDynasty.exe"),
                                  "dir": self.target}
            if demo_state == "update_ready":
                # Derived, never hardcoded: a stale demo version
                # once advertised an older build as the update.
                major, minor, patch = updater.parse_version(
                    updater.current_version())
                self.manifest = {
                    "version": f"{major}.{minor}.{patch + 1}",
                    "size": 61_000_000}
        self.state = launcher_core.LauncherState(initial)
        self.entries = launcher_content.load_patch_notes()
        self._drag = None
        self._build()
        self._wire()
        self._render_state()
        if not demo:
            QTimer.singleShot(400, self._check_updates)

    # ---------- construction ----------
    def _build(self):
        self.setWindowTitle("Puck Dynasty")
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Window)
        self.resize(1280, 820)
        self.setMinimumSize(1040, 680)
        self.setStyleSheet(f"background:{BG};")
        try:
            from native_ui.app_icon import app_icon
            icon = app_icon()
            if icon is not None:
                self.setWindowIcon(icon)
        except Exception:
            pass

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._topbar())

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setStyleSheet(
            "QScrollArea{background:transparent;border:none;}"
            "QScrollBar:vertical{background:transparent;width:10px;}"
            "QScrollBar::handle:vertical{background:#24406e;"
            "border-radius:5px;min-height:40px;}"
            "QScrollBar::add-line:vertical,"
            "QScrollBar::sub-line:vertical{height:0;}")
        page = QWidget()
        page.setStyleSheet(f"background:{BG};")
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 36)
        lay.setSpacing(0)
        lay.addWidget(self._hero())
        lay.addWidget(self._action_bar())
        lay.addWidget(self._content())
        scroll.setWidget(page)
        self.scroll = scroll
        root.addWidget(scroll, 1)

    def _topbar(self):
        bar = QWidget()
        bar.setFixedHeight(58)
        bar.setStyleSheet(
            f"background:#0a1428; border-bottom:1px solid {BORDER};")
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(22, 0, 14, 0)
        lay.setSpacing(18)
        logo = QLabel()
        logo.setStyleSheet("background:transparent;border:none;")
        pm = _logo_pixmap(36)
        logo.setFixedSize(36, 36)
        if pm:
            logo.setPixmap(pm)
        lay.addWidget(logo)
        lay.addWidget(_label("PUCK DYNASTY", 16, TEXT, 800, 2))
        self.nav_buttons = {}
        for key, text in (("home", "Home"),
                          ("notes", "Patch Notes"),
                          ("community", "Community")):
            btn = QPushButton(text)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setStyleSheet(self._nav_style(key == "home"))
            btn.clicked.connect(
                lambda _c=False, k=key: self._nav(k))
            self.nav_buttons[key] = btn
            lay.addWidget(btn)
        lay.addStretch(1)
        if self.demo:
            pill = _label("DEMO", 11, "#0a1428", 800, 1)
            pill.setFixedHeight(24)
            pill.setAlignment(Qt.AlignCenter)
            pill.setStyleSheet(
                pill.styleSheet() +
                "background:#e8b34b; border-radius:9px; padding:0 10px;")
            lay.addWidget(pill)
        self.version_pill = _label("", 12, ICE, 700)
        lay.addWidget(self.version_pill)
        gear = QPushButton("⚙")
        gear.setCursor(Qt.PointingHandCursor)
        gear.setFixedSize(38, 38)
        gear.setStyleSheet(
            f"QPushButton{{background:transparent;color:{MUTED};"
            "border:none;font-size:19px;border-radius:10px;}"
            f"QPushButton:hover{{background:{PANEL2};color:{TEXT};}}")
        gear.clicked.connect(self._settings_menu)
        lay.addWidget(gear)
        for glyph, slot in (("—", self.showMinimized),
                            ("✕", self.close)):
            btn = QPushButton(glyph)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setFixedSize(42, 38)
            btn.setStyleSheet(
                f"QPushButton{{background:transparent;color:{MUTED};"
                "border:none;font-size:15px;border-radius:10px;}"
                f"QPushButton:hover{{background:{PANEL2};color:{TEXT};}}")
            btn.clicked.connect(slot)
            lay.addWidget(btn)
        self._topbar_widget = bar
        return bar

    @staticmethod
    def _nav_style(active):
        return (
            f"QPushButton{{background:{PANEL2 if active else 'transparent'};"
            f"color:{TEXT if active else MUTED};border:none;"
            f"font-family:{FONT};font-size:14px;font-weight:700;"
            "padding:8px 16px;border-radius:10px;}"
            f"QPushButton:hover{{color:{TEXT};background:{PANEL2};}}")

    def _nav(self, key):
        for k, btn in self.nav_buttons.items():
            btn.setStyleSheet(self._nav_style(k == key))
        target = {"home": 0, "notes": self.notes_anchor,
                  "community": self.community_anchor}[key]
        bar = self.scroll.verticalScrollBar()
        if key == "home":
            bar.setValue(0)
        else:
            bar.setValue(max(0, target.y() - 24))

    def _hero(self):
        hero = _Hero()
        lay = QHBoxLayout(hero)
        lay.setContentsMargins(56, 44, 56, 64)
        lay.setSpacing(32)
        left = QVBoxLayout()
        left.setSpacing(14)
        left.addStretch(1)
        left.addWidget(_label("HOCKEY MANAGER", 13, ICE, 800, 5))
        title = _label("Build your\ndynasty.", 58, TEXT, 900)
        title.setStyleSheet(title.styleSheet() + "line-height:1.02;")
        left.addWidget(title)
        left.addWidget(_label(
            "Run the front office. Draft, trade, develop and coach "
            "your club through every season — your careers live on "
            "your PC and survive every update.", 16, MUTED))
        left.addStretch(1)
        lay.addLayout(left, 1)
        logo = QLabel()
        logo.setStyleSheet("background:transparent;border:none;")
        pm = _logo_pixmap(248)
        if pm:
            logo.setPixmap(pm)
        logo.setAlignment(Qt.AlignCenter)
        lay.addWidget(logo)
        return hero

    def _action_bar(self):
        wrap = QWidget()
        wrap.setStyleSheet("background:transparent;")
        outer = QVBoxLayout(wrap)
        outer.setContentsMargins(56, 0, 56, 0)
        card = _card()
        card.setStyleSheet(
            f"QFrame{{background:{PANEL2};border:1px solid {BORDER};"
            "border-radius:18px;}")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(26, 22, 26, 22)
        lay.setSpacing(14)
        row = QHBoxLayout()
        row.setSpacing(20)
        self.primary = QPushButton("PLAY")
        self.primary.setCursor(Qt.PointingHandCursor)
        self.primary.setFixedSize(300, 64)
        self.primary.setStyleSheet(
            "QPushButton{background:qlineargradient(x1:0,y1:0,x2:1,y2:0,"
            f"stop:0 {ROYAL},stop:1 #2563eb);color:white;border:none;"
            f"font-family:{FONT};font-size:21px;font-weight:900;"
            "letter-spacing:3px;border-radius:14px;}"
            "QPushButton:hover{background:qlineargradient(x1:0,y1:0,"
            "x2:1,y2:0,stop:0 #5b93ff,stop:1 #2f6ef0);}"
            "QPushButton:disabled{background:#24406e;color:#8fb0dd;}")
        self.primary.clicked.connect(self._primary_clicked)
        row.addWidget(self.primary)
        meta = QVBoxLayout()
        meta.setSpacing(4)
        self.status_head = _label("", 17, TEXT, 800)
        self.status_detail = _label("", 13, MUTED)
        meta.addWidget(self.status_head)
        meta.addWidget(self.status_detail)
        row.addLayout(meta, 1)
        self.secondary = QPushButton("Check for updates")
        self.secondary.setCursor(Qt.PointingHandCursor)
        self.secondary.setFixedHeight(46)
        self.secondary.setStyleSheet(
            f"QPushButton{{background:transparent;color:{ICE};"
            f"border:1px solid {BORDER};font-family:{FONT};"
            "font-size:14px;font-weight:700;padding:0 20px;"
            "border-radius:12px;}"
            f"QPushButton:hover{{background:{PANEL};color:{TEXT};}}")
        self.secondary.clicked.connect(self._check_updates)
        row.addWidget(self.secondary)
        lay.addLayout(row)

        self.progress_row = QWidget()
        prow = QHBoxLayout(self.progress_row)
        prow.setContentsMargins(0, 0, 0, 0)
        prow.setSpacing(14)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setValue(0)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(10)
        self.bar.setStyleSheet(
            "QProgressBar{background:#0a1428;border:none;"
            "border-radius:5px;}"
            "QProgressBar::chunk{background:qlineargradient("
            f"x1:0,y1:0,x2:1,y2:0,stop:0 {ROYAL},stop:1 #7fb0ff);"
            "border-radius:5px;}")
        prow.addWidget(self.bar, 1)
        self.progress_text = _label("", 13, ICE, 700)
        self.progress_text.setWordWrap(False)
        self.progress_text.setMinimumWidth(300)
        self.progress_text.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        prow.addWidget(self.progress_text)
        self.pause_btn = QPushButton("Pause")
        self.cancel_btn = QPushButton("Cancel")
        for btn in (self.pause_btn, self.cancel_btn):
            btn.setCursor(Qt.PointingHandCursor)
            btn.setStyleSheet(
                f"QPushButton{{background:transparent;color:{MUTED};"
                f"border:1px solid {BORDER};font-family:{FONT};"
                "font-size:13px;font-weight:700;padding:7px 16px;"
                "border-radius:10px;}"
                f"QPushButton:hover{{color:{TEXT};}}")
            prow.addWidget(btn)
        self.pause_btn.clicked.connect(self._toggle_pause)
        self.cancel_btn.clicked.connect(self.control.cancel)
        self.progress_row.hide()
        lay.addWidget(self.progress_row)
        outer.addWidget(card)
        return wrap

    def _content(self):
        wrap = QWidget()
        lay = QVBoxLayout(wrap)
        lay.setContentsMargins(56, 30, 56, 0)
        lay.setSpacing(26)

        latest = launcher_content.latest_release(self.entries)
        lay.addWidget(_label("WHAT'S NEW", 13, ICE, 800, 4))
        if latest:
            lay.addWidget(self._note_card(latest, featured=True))

        self.notes_anchor = _label("PATCH NOTES", 13, ICE, 800, 4)
        lay.addWidget(self.notes_anchor)
        shown = 0
        for entry in self.entries:
            if entry.get("unreleased"):
                continue
            if latest and entry is latest:
                continue
            lay.addWidget(self._note_card(entry))
            shown += 1
            if shown >= 4:
                break

        self.community_anchor = _label("COMMUNITY", 13, ICE, 800, 4)
        lay.addWidget(self.community_anchor)
        grid = QHBoxLayout()
        grid.setSpacing(18)
        for card_data in launcher_content.COMMUNITY_CARDS:
            grid.addWidget(self._community_card(card_data), 1)
        lay.addLayout(grid)
        lay.addWidget(_label("FIRST RUN & UPDATES", 13, ICE, 800, 4))
        trust = _card()
        tlay = QVBoxLayout(trust)
        tlay.setContentsMargins(26, 22, 26, 22)
        tlay.setSpacing(8)
        tlay.addWidget(_label(launcher_content.SMARTSCREEN_TITLE,
                              16, TEXT, 800))
        tlay.addWidget(_label(launcher_content.SMARTSCREEN_GUIDANCE,
                              13, MUTED))
        tlay.addWidget(_label(launcher_content.VERIFY_GUIDANCE,
                              13, MUTED))
        tlay.addWidget(_label(
            launcher_content.UPDATE_ROLLBACK_GUIDANCE, 13, MUTED))
        lay.addWidget(trust)
        lay.addWidget(_label(
            "Your saved careers and settings live outside the game "
            "folder and are kept through installs, updates and "
            "uninstalls.", 12, FAINT))
        return wrap

    def _note_card(self, entry, featured=False):
        card = _card()
        lay = QVBoxLayout(card)
        lay.setContentsMargins(26, 22, 26, 22)
        lay.setSpacing(8)
        head = QHBoxLayout()
        head.addWidget(_label(
            f"Version {entry['version']}",
            21 if featured else 17, TEXT, 900))
        head.addStretch(1)
        if entry.get("date"):
            head.addWidget(_label(entry["date"], 12, FAINT, 700))
        lay.addLayout(head)
        body = " ".join((entry.get("body") or "").split())
        # Changelog bodies are semicolon dev-speak; bullets scan
        # like player-facing patch notes without inventing prose.
        parts = [p.strip(" .") for p in body.split(";") if p.strip()]
        if len(parts) > 1:
            shown = parts[:5 if featured else 3]
            text = "\n".join(f"•  {p[0].upper() + p[1:]}"
                             for p in shown)
            if len(parts) > len(shown):
                text += f"\n•  …and {len(parts) - len(shown)} more fixes"
        else:
            text = body
            limit = 520 if featured else 300
            if len(text) > limit:
                text = text[:limit].rsplit(" ", 1)[0] + "…"
        lay.addWidget(_label(text or "No notes recorded.",
                             14, MUTED))
        return card

    def _community_card(self, data):
        card = _card()
        lay = QVBoxLayout(card)
        lay.setContentsMargins(22, 20, 22, 20)
        lay.setSpacing(8)
        lay.addWidget(_label(data["title"], 16, TEXT, 800))
        lay.addWidget(_label(data["body"], 13, MUTED))
        lay.addStretch(1)
        link = QPushButton("Open  →" if data["url"] else "Read above  ↑")
        link.setCursor(Qt.PointingHandCursor)
        link.setStyleSheet(
            f"QPushButton{{background:transparent;color:{ROYAL};"
            f"border:none;text-align:left;font-family:{FONT};"
            "font-size:14px;font-weight:800;padding:0;}"
            f"QPushButton:hover{{color:{ICE};}}")
        if data["url"]:
            link.clicked.connect(
                lambda _c=False, u=data["url"]: self._open_url(u))
        else:
            link.clicked.connect(lambda: self._nav("notes"))
        lay.addWidget(link)
        return card

    # ---------- behaviour ----------
    def _wire(self):
        self.signals.progress.connect(self._on_progress)
        self.signals.status.connect(
            lambda s: self.status_detail.setText(s))
        self.signals.finished.connect(self._on_installed)
        self.signals.failed.connect(self._on_failed)
        self.signals.manifest.connect(self._on_manifest)
        self.signals.check_failed.connect(self._on_check_failed)

    def _render_state(self):
        st = self.state.state
        version = (self.installed or {}).get("version") \
            or updater.current_version()
        self.version_pill.setText(f"v{version}")
        self.progress_row.setVisible(st in ("installing", "updating"))
        self.secondary.setVisible(st in ("installed", "update_ready"))
        if st == "not_installed":
            self.primary.setText("INSTALL")
            self.primary.setEnabled(True)
            size = _fmt_size((self.manifest or {}).get("size"))
            self.status_head.setText("Ready to install")
            self.status_detail.setText(
                f"Puck Dynasty {version}"
                + (f"  •  {size} download" if size else "")
                + f"\nInstalls to {self.target} — no admin needed. "
                "The download is verified before anything is "
                "installed, and your careers are kept separate "
                "from the game folder.")
        elif st == "installing":
            self.primary.setText("INSTALLING…")
            self.primary.setEnabled(False)
            self.status_head.setText("Installing Puck Dynasty")
        elif st == "updating":
            self.primary.setText("UPDATING…")
            self.primary.setEnabled(False)
            self.status_head.setText("Updating Puck Dynasty")
        elif st == "update_ready":
            new = (self.manifest or {}).get("version", "")
            self.primary.setText("UPDATE")
            self.primary.setEnabled(True)
            self.status_head.setText(f"Update ready — version {new}")
            self.status_detail.setText(
                f"You're on {version}. The download is checked "
                "before anything is installed, your saved careers "
                "and settings are kept, and this version is backed "
                "up first — if the update doesn't finish, it comes "
                "back automatically.")
        elif st == "error":
            self.primary.setText("TRY AGAIN")
            self.primary.setEnabled(True)
            self.status_head.setText("Something didn't finish")
            self.status_detail.setText(self.state.error or "")
        else:  # installed
            self.primary.setText("▶  PLAY")
            self.primary.setEnabled(True)
            self.status_head.setText("Ready to play")
            self.status_detail.setText(
                f"Puck Dynasty {version}  •  {self.target}")

    def _primary_clicked(self):
        st = self.state.state
        if st == "installed":
            self._play()
        elif st == "error":
            self.state.go(self.state.retry_state())
            self._render_state()
            self._primary_clicked()
        elif st in ("not_installed", "update_ready"):
            self._start_install()

    def _play(self):
        if self.demo:
            self.status_detail.setText(
                "Demo: this is where the game launches "
                "(PuckDynasty.exe --game).")
            return
        exe = (self.installed or {}).get("exe") or os.path.join(
            self.target, "PuckDynasty.exe")
        try:
            subprocess.Popen([exe, "--game"], cwd=self.target,
                             close_fds=True)
            self.close()
        except OSError as e:
            self.state.fail(f"Couldn't start the game: {e}")
            self._render_state()

    def _check_updates(self):
        if self.demo:
            self.status_detail.setText(
                "Demo: update check is simulated in this film.")
            return
        if self.state.state in ("installing", "updating"):
            return
        self.status_detail.setText("Checking for updates…")

        def work():
            try:
                if self.installed:
                    manifest = updater.check_for_update(
                        self.installed["version"])
                else:
                    manifest = launcher_core.fetch_latest_manifest()
                self.signals.manifest.emit(manifest)
            except Exception as e:
                self.signals.check_failed.emit(str(e))
        threading.Thread(target=work, daemon=True).start()

    def _on_manifest(self, manifest):
        if manifest:
            self.manifest = manifest
            if self.installed and self.state.state == "installed":
                self.state.go("update_ready")
        elif self.installed:
            self.status_detail.setText(
                "You're up to date — latest version installed.")
            return
        self._render_state()

    def _on_check_failed(self, _msg):
        # Offline is plain, never dressed up as up-to-date.
        if self.state.state == "installed":
            self.status_detail.setText(
                "Couldn't check for updates — you're offline. "
                "The game works fully offline.")
        elif self.state.state == "not_installed":
            self.status_detail.setText(
                "Couldn't reach the download server. Check your "
                "connection, then press Install to retry.")

    def _start_install(self):
        updating = self.state.state == "update_ready"
        self.state.go("updating" if updating else "installing")
        self.control = launcher_core.DownloadControl()
        self.bar.setValue(0)
        self.progress_text.setText("")
        self.pause_btn.setText("Pause")
        self._render_state()
        threading.Thread(target=self._install_worker,
                         daemon=True).start()

    def _install_worker(self):
        try:
            if self.demo:
                version = self._demo_install()
            else:
                manifest = self.manifest or \
                    launcher_core.fetch_latest_manifest()
                self.manifest = manifest
                self.signals.status.emit(
                    f"Downloading version {manifest['version']}…")
                # One fixed place, so Try Again resumes a broken download.
                cache = os.path.join(updater.user_data_dir(), "downloads")
                os.makedirs(cache, exist_ok=True)
                dest = os.path.join(cache, os.path.basename(
                    f"{manifest['version']}-"
                    f"{manifest.get('payload_name') or 'payload.zip'}"))
                launcher_core.download_payload(
                    manifest["payload_url"], dest,
                    progress=lambda d, t, s: self.signals.progress
                    .emit(d, t, s),
                    control=self.control)
                self.signals.status.emit(
                    "Verifying download and installing…")
                version = launcher_core.install_payload(
                    dest, self.target,
                    expected_sha=manifest.get("sha256"),
                    progress=lambda d, t, s: self.signals.progress
                    .emit(d, t, 0),
                    control=self.control)
                plan = launcher_core.plan_install(
                    self.target, manifest,
                    desktop=_windows_folder("Desktop"),
                    start_menu=_windows_folder("Programs"))
                try:
                    os.remove(dest)
                except OSError as e:
                    print(f"[launcher] download not removed: {e}")
                # The game is installed: a missing shortcut is no failure.
                for step, arg in (
                        (launcher_core.apply_shortcuts_windows,
                         plan["shortcuts"]),
                        (launcher_core.apply_uninstall_entry_windows,
                         plan["uninstall"])):
                    try:
                        step(arg)
                    except Exception as e:
                        print(f"[launcher] {step.__name__} failed: {e}")
            self.signals.finished.emit(version)
        except launcher_core.InstallCancelled:
            self.signals.failed.emit(
                "Cancelled — nothing was changed.")
        except Exception as e:
            self.signals.failed.emit(
                f"That didn't finish ({e}). Your previous version "
                "and your saved careers are untouched — press "
                "Try Again when you're ready.")

    def _demo_install(self):
        """Honest fixture: real zip, real hash verify, real install
        into a temp target; only the network leg is simulated."""
        import tempfile, time, zipfile
        self.signals.status.emit(
            "Demo download (local fixture, labelled)…")
        total = 61_000_000
        done = 0
        while done < total:
            self.control.checkpoint()
            done = min(total, done + 4_200_000)
            self.signals.progress.emit(done, total, 42_000_000)
            time.sleep(0.12)
        self.signals.status.emit("Verifying and installing…")
        tmp = tempfile.mkdtemp(prefix="pd-demo-")
        payload = os.path.join(tmp, "PuckDynasty-demo-update.zip")
        with zipfile.ZipFile(payload, "w") as z:
            z.writestr("PuckDynasty.exe", "demo")
            z.writestr("VERSION", updater.current_version())
        return launcher_core.install_payload(
            payload, self.target,
            expected_sha=updater.sha256(payload),
            control=self.control)

    def _on_progress(self, done, total, speed):
        if total:
            self.bar.setValue(int(done * 1000 / total))
            pct = done * 100 // total
            text = f"{pct}%  •  {_fmt_size(done)} of {_fmt_size(total)}"
            if speed:
                text += f"  •  {_fmt_size(speed)}/s"
            self.progress_text.setText(text)

    def _on_installed(self, version):
        self.installed = {"version": version,
                          "exe": os.path.join(self.target,
                                              "PuckDynasty.exe"),
                          "dir": self.target}
        self.state.go("installed")
        self._render_state()
        self.status_detail.setText(
            f"Installed version {version} — you're up to date. "
            "Your careers and settings are kept, and the previous "
            "version stays backed up in case you ever need to "
            "roll back.")

    def _on_failed(self, message):
        self.state.fail(message)
        self._render_state()

    def _toggle_pause(self):
        if self.control.paused:
            self.control.resume()
            self.pause_btn.setText("Pause")
        else:
            self.control.pause()
            self.pause_btn.setText("Resume")

    def _open_url(self, url):
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        QDesktopServices.openUrl(QUrl(url))

    def _settings_menu(self):
        menu = QMenu(self)
        menu.setStyleSheet(
            f"QMenu{{background:{PANEL2};color:{TEXT};"
            f"border:1px solid {BORDER};border-radius:12px;"
            f"font-family:{FONT};font-size:14px;padding:8px;}}"
            f"QMenu::item{{padding:9px 18px;border-radius:8px;}}"
            f"QMenu::item:selected{{background:{NAVY};}}")
        menu.addAction("Check for updates", self._check_updates)
        menu.addAction("Patch notes", lambda: self._nav("notes"))
        menu.addAction("Open install folder", self._open_folder)
        menu.addSeparator()
        menu.addAction("Repair / reinstall", self._repair)
        menu.addAction("Uninstall…", self._uninstall)
        btn = self.sender()
        menu.exec(btn.mapToGlobal(btn.rect().bottomLeft()))

    def _open_folder(self):
        if os.path.isdir(self.target):
            self._open_url("file:///" + self.target.replace("\\", "/"))

    def _repair(self):
        if self.state.state in ("installing", "updating"):
            return
        if self.state.state != "not_installed":
            self.state.go("not_installed")
        self.manifest = None
        self._render_state()
        self._start_install()

    def _uninstall(self):
        self.status_head.setText("Uninstall")
        self.status_detail.setText(
            "Uninstall removes the game and its shortcuts. Your saved "
            "careers and settings are kept.")
        if self.demo or self.state.state in ("installing", "updating"):
            return
        if QMessageBox.question(
                self, "Uninstall Puck Dynasty",
                f"Remove the game from {self.target}?\n\nYour saved "
                "careers and settings are kept.") != QMessageBox.Yes:
            return
        try:
            launcher_core.uninstall(
                self.target,
                launcher_core.plan_shortcuts(
                    self.target, _windows_folder("Desktop"),
                    _windows_folder("Programs")),
                wait_for_pid=os.getpid())
        except OSError as e:
            self.status_detail.setText(f"Nothing was removed. {e}")
            return
        self.status_head.setText("Uninstalled")
        self.status_detail.setText(
            "The game is removed once this window closes. Your careers are "
            "still on this computer.")
        QTimer.singleShot(2500, self.close)

    # Frameless drag by top bar.
    def mousePressEvent(self, event):
        if event.position().y() < 58:
            self._drag = (event.globalPosition().toPoint()
                          - self.frameGeometry().topLeft())

    def mouseMoveEvent(self, event):
        if self._drag is not None and event.buttons() & Qt.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag)

    def mouseReleaseEvent(self, _event):
        self._drag = None


def _windows_folder(name):
    if sys.platform != "win32":
        return None
    base = os.environ.get("USERPROFILE", "")
    if name == "Desktop":
        return os.path.join(base, "Desktop")
    return os.path.join(os.environ.get("APPDATA", base),
                        "Microsoft", "Windows", "Start Menu",
                        "Programs")


def run_launcher(argv=None, demo=False, demo_state=None, target=None):
    argv = list(argv if argv is not None else sys.argv)
    app = QApplication.instance() or QApplication(argv)
    app.setApplicationName("Puck Dynasty")
    try:
        from native_ui.app_icon import apply_app_identity
        apply_app_identity(app)
    except Exception:
        pass
    win = LauncherWindow(target=target, demo=demo,
                         demo_state=demo_state)
    win.show()
    if "--uninstall" in argv[1:]:
        QTimer.singleShot(0, win._uninstall)
    return app.exec()
