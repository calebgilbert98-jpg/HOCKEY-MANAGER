"""PD-10/PD-11 real-cursor proof film driver (lane A).

Non-fantasy career: setup Advanced -> Composite ratings toggled ON then
OFF (ends OFF), fantasy unchecked, Start Career, hub Space advance
(date must change), roster -> player profile (no Composite Ratings),
Esc back to hub. Real cursor glide + QTest clicks/keys under Xvfb,
recorded by x11grab wrapper. Assertions -> verdict.json, exit !=0 on fail.
"""
import sys, os, time, json
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
os.chdir(REPO)
import qa_common
qa_common.private_user_data()
from PySide6.QtWidgets import *
from PySide6.QtCore import Qt, QPoint, QTimer
from PySide6.QtGui import QCursor
from PySide6.QtTest import QTest
app = QApplication(sys.argv)
from native_ui.main_window import MainWindow
from game_manager import GameManager
game = GameManager()
win = MainWindow(game=game); win.resize(1600, 1000); win.move(0, 0); win.show(); win.activateWindow(); win.setFocus(Qt.OtherFocusReason)
OUT = qa_common.out_dir('pd091011')
T0 = time.time(); segments = []; verdict = {'checks': {}, 'facts': {}}
logf = open(f'{OUT}/log.txt', 'w')
def say(*a):
    s = ' '.join(str(x) for x in a)
    print(f'[{time.time()-T0:7.1f}]', s, flush=True)
    logf.write(f'[{time.time()-T0:7.1f}] {s}\n'); logf.flush()
def seg(name, caption):
    segments.append({'t': round(time.time()-T0, 2), 'name': name, 'caption': caption})
    say('SEGMENT', name, caption)
def check(name, ok, fact=''):
    verdict['checks'][name] = bool(ok)
    if fact: verdict['facts'][name] = str(fact)
    say('CHECK', name, 'PASS' if ok else 'FAIL', fact)
def pump(s):
    end = time.time() + s
    while time.time() < end:
        app.processEvents(); time.sleep(0.03)
def shot(n):
    app.processEvents(); win.grab().save(f'{OUT}/{n}.png'); say('shot', n, win._current_screen)
def glide(target, dur=0.5):
    start = QCursor.pos(); steps = 20
    for i in range(1, steps+1):
        t = i/steps; e = t*t*(3-2*t)
        QCursor.setPos(QPoint(int(start.x()+(target.x()-start.x())*e),
                              int(start.y()+(target.y()-start.y())*e)))
        app.processEvents(); time.sleep(dur/steps)
def visible(w):
    c = w.mapToGlobal(w.rect().center())
    return w.isVisible() and 0 < c.x() < 1600 and 0 < c.y() < 1000
def click_widget(w, label='', pos=None):
    p = pos or w.rect().center()
    glide(w.mapToGlobal(p)); pump(0.25)
    QTest.mouseClick(w, Qt.LeftButton, pos=p); app.processEvents()
    say('clicked', label or getattr(w, 'text', lambda: type(w).__name__)())
def _scope():
    roots=[win.stack.currentWidget()]
    try: roots.append(win.topbar)
    except Exception: pass
    out=[]
    for r in roots:
        if r is not None: out += r.findChildren(QPushButton)
    return out
def click_text(t, exact=False):
    for b in _scope():
        if visible(b) and b.isEnabled() and ((b.text() == t) if exact else t.lower() in b.text().lower()):
            click_widget(b, b.text()[:60]); return b
    say('NOT FOUND', t); return None
def click_tab(name):
    for tb in win.stack.currentWidget().findChildren(QTabBar):
        if tb.isVisible():
            for i in range(tb.count()):
                if name.lower() in tb.tabText(i).lower():
                    r = tb.tabRect(i); glide(tb.mapToGlobal(r.center())); pump(0.25)
                    QTest.mouseClick(tb, Qt.LeftButton, pos=r.center())
                    app.processEvents(); say('tab', tb.tabText(i)); return True
    say('TAB NOT FOUND', name); return False
def find_checkbox(substr):
    for c in win.stack.currentWidget().findChildren(QCheckBox):
        if substr.lower() in c.text().lower():
            return c
    return None
def visible_labels():
    cur=win.stack.currentWidget(); return [l.text() for l in cur.findChildren(QLabel) if l.isVisible() and l.text().strip()]
_seen_dialogs=set()
def dismiss_dialogs():
    for w in app.topLevelWidgets():
        if isinstance(w, QDialog) and w.isVisible():
            if w.windowTitle() not in _seen_dialogs:
                _seen_dialogs.add(w.windowTitle()); say('dialog', w.windowTitle(), [b.text() for b in w.findChildren(QPushButton)]); shot('dialog_' + str(int(time.time()-T0)))
            for b in w.findChildren(QPushButton):
                if b.isVisible() and b.text().strip() in ('OK', 'Close', 'Continue', 'Got it'):
                    click_widget(b, 'dialog ' + b.text()); pump(0.6); return True
    return False

# Modal watchdog: success/info dialogs exec() and block the driver;
# a QTimer still fires inside the modal loop. Click OK/Close for real.
def _watchdog():
    for w in app.topLevelWidgets():
        if isinstance(w, QDialog) and w.isVisible():
            for b in w.findChildren(QPushButton):
                if b.isVisible() and b.text().strip() in ('OK', 'Close', 'Got it'):
                    say('watchdog dismiss', w.windowTitle(), b.text())
                    QTest.mouseClick(b, Qt.LeftButton)
                    return
_wd = QTimer(); _wd.timeout.connect(_watchdog); _wd.start(700)

pump(1.5)
seg('menu', 'PD-09/10/11 proof current head: non-fantasy, composites OFF, Space advance, Esc hub')
shot('00_menu'); pump(1.0)
click_text('NEW GAME'); pump(1.2)
seg('setup', 'Setup: fantasy draft OFF (non-fantasy career)')
shot('01_setup_team'); pump(0.8)
fantasy = find_checkbox('Fantasy draft')
check('fantasy_checkbox_found', fantasy is not None)
if fantasy is not None:
    say('fantasy checked =', fantasy.isChecked(), 'visible =', fantasy.isVisible())
    if fantasy.isChecked():
        click_widget(fantasy, 'Fantasy OFF', pos=QPoint(12, fantasy.height()//2)); pump(0.6)
    check('fantasy_off', not fantasy.isChecked())
# pick a club (real click on team grid)
team_btn = click_text('Boston Bruins') or click_text('Bruins')
pump(0.8); shot('02_team_picked')
seg('pd10-setup', 'PD-10: Advanced Setup offers no composite ratings')
click_tab('Advanced Setup'); pump(1.0)
# Settings keeps the switch; a new career never asks (Caleb, 2026-12-30).
check('setup_has_no_composite_checkbox',
      find_checkbox('Composite ratings') is None)
shot('03_advanced_setup')
click_tab('Choose Team'); pump(0.9)
if fantasy is not None:
    check('fantasy_still_off_after_tab_switch', not fantasy.isChecked(),
          f'checked={fantasy.isChecked()}')
shot('06_setup_ready'); pump(0.7)
seg('start', 'Start Career (non-fantasy)')
click_text('Start Career')
for i in range(240):
    pump(0.5)
    if win._current_screen == 'hub' and getattr(game, 'user_team', None):
        break
    if i % 20 == 0:
        say('waiting hub', win._current_screen, getattr(game, 'user_team', None))
pump(1.5)
check('hub_reached', win._current_screen == 'hub', win._current_screen)
ss = getattr(game, 'startup_settings', None) or {}
say('startup_settings', {k: ss.get(k) for k in ('show_composite_ratings', 'fantasy_draft')})
from native_ui.screens import settings as settings_store
check('composites_setting_off', settings_store.get_show_composite_ratings() is False)
check('startup_fantasy_false', not ss.get('fantasy_draft'), ss.get('fantasy_draft'))
check('no_pending_fantasy', not getattr(game, 'pending_fantasy_draft', None),
      getattr(game, 'pending_fantasy_draft', None))
from native_ui.screens.player_profile import composites_visible
check('composites_visible_false', composites_visible(game) is False)
seg('blockers', 'Clear Continue blockers: captains + coach meeting')
try:
    _lbl, _blk = game.get_continue_state()
    say('continue state', _lbl, [b.get('title') for b in _blk])
    verdict['facts']['blockers_initial'] = [b.get('title') for b in _blk]
except Exception as e:
    say('continue state FAIL', repr(e)); _blk = []
shot('07a_hub_blockers'); pump(1.0)
if click_text('Choose Captains'):
    pump(1.6); shot('07b_captains'); pump(0.8)
    for tbl in win.stack.currentWidget().findChildren(QTableWidget):
        if tbl.isVisible() and tbl.rowCount() >= 3:
            for r in range(3):
                idx = tbl.model().index(r, 0); rect = tbl.visualRect(idx)
                glide(tbl.viewport().mapToGlobal(rect.center())); pump(0.3)
                QTest.mouseClick(tbl.viewport(), Qt.LeftButton, pos=rect.center()); pump(0.7)
                say('candidate row', r)
            break
    shot('07c_captains_picked'); pump(0.8)
    click_text('Set captains'); pump(1.4); shot('07d_captains_set')
    win.activateWindow(); win.setFocus(Qt.OtherFocusReason); pump(0.4)
    QTest.keyClick(win, Qt.Key_Escape); pump(1.2)
    say('after captains Esc', win._current_screen)
    if win._current_screen != 'hub':
        click_text('HOME'); pump(1.2)
    say('back for meeting', win._current_screen); shot('07e_hub_after_captains'); pump(0.8)
if click_text('Open Season Meeting'):
    pump(1.6); shot('07f_meeting'); pump(0.8)
    for step in range(14):
        if win._current_screen != 'season_meeting':
            break
        btns = [b for b in _scope()
                if visible(b) and b.isEnabled()
                and b.mapToGlobal(b.rect().center()).y() > 90
                and b.text().strip() not in ('HOME', 'INBOX 2', 'SAVE', 'GAME', '?')]
        say('meeting step', step, [b.text()[:50] for b in btns][:6])
        if not btns:
            break
        btns=[b for b in btns if 'Club context' not in b.text()]
        pick = next((b for b in btns if 'Back to the hub' in b.text()), btns[0] if btns else None)
        if pick is None: break
        click_widget(pick, 'meeting: ' + pick.text()[:50]); pump(1.3)
        shot(f'07g_meeting_{step}')
    say('after meeting', win._current_screen)
    if win._current_screen != 'hub':
        win.activateWindow(); win.setFocus(Qt.OtherFocusReason)
        QTest.keyClick(win, Qt.Key_Escape); pump(1.2)
        if win._current_screen != 'hub':
            click_text('HOME'); pump(1.2)
try:
    _lbl, _blk = game.get_continue_state()
    say('continue state after clearing', _lbl, [b.get('title') for b in _blk])
    check('blockers_cleared', not _blk, [b.get('title') for b in _blk])
except Exception as e:
    say('continue state2 FAIL', repr(e))
shot('07h_hub_cleared'); pump(1.0)
date_before = getattr(game, 'current_date', None)
verdict['facts']['date_before_space'] = str(date_before)
say('date before Space', date_before, 'focus', type(app.focusWidget()).__name__,
    getattr(app.focusWidget(), 'text', lambda: '')())
shot('07_hub_before_space'); pump(1.2)
seg('pd11-space', f'PD-11: Space on hub advances day (was {date_before})')
glide(QPoint(800, 965), 0.6); pump(0.4)
QTest.mouseClick(win, Qt.LeftButton, pos=QPoint(800, 965)); pump(0.5)
win.activateWindow(); pump(0.3)
# The first-visit guide holds the keyboard until it is closed.
_card = win._welcome_card()
if _card is not None:
    click_widget(_card.gotit_btn, 'Got it'); pump(0.8)
win.activateWindow(); pump(0.3)
say('pre-Space active', win.isActiveWindow(), 'focus', type(app.focusWidget()).__name__,
    getattr(app.focusWidget(), 'text', lambda: '')())
QTest.keyClick(win, Qt.Key_Space)
say('Space pressed')
date_after = date_before
for i in range(160):
    pump(0.5)
    dismiss_dialogs()
    date_after = getattr(game, 'current_date', None)
    if date_after != date_before and not getattr(win, '_continue_worker_in_flight', False):
        break
pump(1.5); dismiss_dialogs(); pump(0.8)
verdict['facts']['date_after_space'] = str(date_after)
say('date after Space', date_after, 'screen', win._current_screen)
check('space_advanced_date', date_after != date_before, f'{date_before} -> {date_after}')
shot('08_hub_after_space'); pump(1.2)
seg('pd10-profile', 'PD-10: roster player profile - no Composite Ratings panel')
win.activateWindow(); pump(0.4)
QTest.keyClick(win, Qt.Key_2); pump(1.6)
say('after key 2 screen', win._current_screen)
if win._current_screen != 'roster':
    win.show_screen('roster'); pump(1.6); say('roster fallback', win._current_screen)
shot('09_roster'); pump(0.9)
clicked_player = None
_names = [getattr(p, 'full_name', '') for p in (game.user_team.roster or [])]
for b in _scope():
    if visible(b) and b.mapToGlobal(b.rect().center()).y() > 90 and \
            any(n and n in b.text() for n in _names):
        clicked_player = b.text(); click_widget(b, 'player ' + b.text()[:40]); break
if clicked_player is None:
    for lab in win.stack.currentWidget().findChildren(QLabel):
        if lab.isVisible() and any(n and n in lab.text() for n in _names) \
                and lab.mapToGlobal(lab.rect().center()).y() > 300:
            clicked_player = lab.text(); click_widget(lab, 'player label ' + lab.text()[:40]); break
if clicked_player is None:
    for tbl in win.stack.currentWidget().findChildren(QTableWidget):
        if tbl.isVisible() and tbl.rowCount() > 5 and tbl.columnCount() > 2:
            for r in range(min(tbl.rowCount(), 6)):
                it = tbl.item(r, 1)
                txt = it.text() if it else ''
                if any(n and n in txt for n in _names):
                    rect = tbl.visualItemRect(it)
                    glide(tbl.viewport().mapToGlobal(rect.center())); pump(0.35)
                    QTest.mouseClick(tbl.viewport(), Qt.LeftButton, pos=rect.center())
                    clicked_player = txt; say('player cell', r, txt); break
            if clicked_player: break
if clicked_player is None:
    say('player not found; buttons', [b.text()[:40] for b in _scope() if visible(b)][:30])
pump(1.8)
say('profile screen', win._current_screen, 'player', clicked_player)
shot('10_profile_no_composites'); pump(1.4)
check('profile_opened', bool(clicked_player) and 'player' in str(win._current_screen),
      f'{clicked_player} on {win._current_screen}')
labels = visible_labels()
comp_labels = [t for t in labels if 'Composite Ratings' in t or 'Chance Creation' in t]
check('profile_no_composite_ratings', not comp_labels, comp_labels[:5])
check('profile_shows_attributes', any('ATTRIBUTES' in t.upper() for t in labels),
      [t[:50] for t in labels if 'ttribute' in t][:3])
_scout = click_tab('Scout Report')
check('scout_report_tab_found', _scout)
if _scout:
    pump(1.4); shot('11_profile_scouting')
    labels2 = visible_labels()
    comp2 = [t for t in labels2 if 'Composite Ratings' in t or 'Chance Creation' in t]
    check('scout_report_no_composite_ratings', not comp2, comp2[:5])
    pump(0.8)

seg('pd09-distribution', 'PD-09: personality/archetype/ambition populated + diverse league-wide')
from collections import Counter
_players=[]
for _t in (getattr(getattr(game,'league',None),'teams',None) or []):
    _players += list(getattr(_t,'roster',None) or [])
def _field(pl, names):
    for n in names:
        v=getattr(pl,n,None)
        if v: return str(v)
    return ''
import reputation_system as _rs
_pers=Counter(_rs.describe_attitude(pl) for pl in _players)
from native_ui.screens.fog_display import archetype_label as _al
_arch=Counter(str(_al(pl) or '') for pl in _players)
_amb=Counter(_field(pl,('ambition','ambition_label','ambition_type')) for pl in _players)
for _nm,_c in (('personality',_pers),('archetype',_arch),('ambition',_amb)):
    _pop=sum(v for k,v in _c.items() if k); _top=max([v for k,v in _c.items() if k],default=0)
    say('PD09',_nm,'players',len(_players),'populated',_pop,'distinct',len([k for k in _c if k]),'top_share',round(_top/max(_pop,1),3),_c.most_common(5))
    check(f'pd09_{_nm}_populated', _pop>=max(100,int(len(_players)*0.8)), f'{_pop}/{len(_players)}')
    check(f'pd09_{_nm}_diverse', len([k for k in _c if k])>=4 and _top/max(_pop,1)<0.55, _c.most_common(3))
check('personality_tab_found', click_tab('Personality')); pump(1.2); shot('10b_pd09_profile'); pump(1.0)
_lab=' | '.join(visible_labels())
check('pd09_profile_shows_identity', any(k and k in _lab for k in _arch) and any(k and k in _lab for k in _pers), _lab[:200])
seg('pd11-inbox-analytics', 'PD-11: inbox email + analytics screens')
click_text('INBOX'); pump(1.8); shot('11b_inbox'); say('inbox screen',win._current_screen)
check('pd11_inbox_opens', 'inbox' in str(win._current_screen), win._current_screen)
pump(0.8)
_ok=False
for _cand in ('analytics','team_analytics','stats','team_stats'):
    try:
        win.show_screen(_cand); pump(1.6)
        if win._current_screen==_cand: _ok=True; break
    except Exception as e: say('analytics cand fail',_cand,repr(e)[:80])
shot('11c_analytics'); say('analytics screen',win._current_screen)
check('pd11_analytics_opens', _ok, win._current_screen)
pump(0.8)

seg('pd11-esc', 'PD-11: Esc back to hub')
for i in range(4):
    glide(QPoint(800, 500), 0.35); pump(0.3)
    win.activateWindow(); pump(0.3)
    QTest.keyClick(win, Qt.Key_Escape); pump(1.2)
    say('Esc', i + 1, '->', win._current_screen)
    shot(f'12_esc_{i+1}')
    if win._current_screen == 'hub':
        break
check('esc_reached_hub', win._current_screen == 'hub', win._current_screen)
pump(1.5); shot('99_hub_final')
verdict['pass'] = all(verdict['checks'].values())
json.dump(segments, open(f'{OUT}/segments.json', 'w'), indent=1)
import subprocess
_build = open("VERSION").read().strip()
verdict['run'] = {
    'build': _build, 'date': time.strftime('%Y-%m-%d'),
    'commit': subprocess.run(
        ['git', 'rev-parse', '--short', 'HEAD'], capture_output=True,
        text=True, cwd=os.path.dirname(os.path.dirname(
            os.path.abspath(__file__)))).stdout.strip()}
json.dump(verdict, open(f'{OUT}/verdict.json', 'w'), indent=1, default=str)
say('VERDICT', 'PASS' if verdict['pass'] else 'FAIL', json.dumps(verdict['checks']))
sys.exit(0 if verdict['pass'] else 3)
