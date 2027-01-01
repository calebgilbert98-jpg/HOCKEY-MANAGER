"""Quick-fix queue, batch 9: saving and loading."""
import collections
import contextlib
import io
import os
import random
from datetime import date
from enum import Enum

import pytest

import save_load_system as sls


@pytest.fixture(scope="module")
def gm(tmp_path_factory):
    with contextlib.redirect_stdout(io.StringIO()):
        random.seed(3)
        from game_manager import GameManager
        gm = GameManager()
        gm.apply_startup_settings({
            "database_size": "Small", "fantasy_draft": False,
            "user_league": "NHL", "gm_name": "T",
            "playoff_format": "divisional"})
        gm.set_user_team("Carolina Hurricanes")
        gm.setup_new_game()
    return gm


@pytest.fixture
def sm(gm, tmp_path):
    sm = sls.GameSaveManager(gm)
    sm.save_directory = str(tmp_path)
    return sm


def _quiet(fn, *a, **kw):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*a, **kw)


def test_old_career_does_not_show_through(gm, sm):
    data = _quiet(sm.create_save_data)
    for key in ("trade_history", "news_stories", "deadline_clock",
                "career_data", "game_results"):
        data.pop(key, None)
    data["league"].pop("rights_news")
    gm.trade_history = ["old"]
    gm.news_stories = ["old"]
    gm.deadline_clock = {"old": 1}
    gm.league.rights_news = ["old"]
    gm.league.somebody_elses_flag = True
    assert _quiet(sm._restore_game_state, data)
    assert gm.trade_history == [] and gm.news_stories == []
    assert gm.deadline_clock == {} and gm.league.rights_news == []
    assert not hasattr(gm.league, "somebody_elses_flag")
    assert gm.league._game_manager is gm


def test_camp_stories_survive_a_save(gm, sm):
    gm.league.preseason_stories = [{"date": date(2026, 9, 20), "story": "S"}]
    path = os.path.join(sm.save_directory, "a.hm")
    assert _quiet(sm.save_game, "a.hm")
    gm.league.preseason_stories = []
    assert _quiet(sm.load_game, path, quiet=True), sm._last_load_error
    assert gm.league.preseason_stories[0]["story"] == "S"


def test_failed_load_puts_the_open_game_back(gm, sm, monkeypatch):
    assert _quiet(sm.save_game, "a.hm")
    gm.trade_history = ["mine"]
    before = _quiet(sm.create_save_data)
    real, calls = sm._restore_user_team, []

    def fail_once(name):
        calls.append(name)
        return real(name) if len(calls) > 1 else False
    monkeypatch.setattr(sm, "_restore_user_team", fail_once)
    assert not _quiet(sm.load_game,
                      os.path.join(sm.save_directory, "a.hm"), quiet=True)
    assert "previous game was restored" in sm._last_load_error
    after = _quiet(sm.create_save_data)
    assert after["integrity"] == before["integrity"]
    assert after["rng_state"] == before["rng_state"]
    assert gm.trade_history == ["mine"]


def test_enhanced_save_reports_a_crash_too(sm, monkeypatch):
    monkeypatch.setattr(sm, "create_save_data", lambda: 1 / 0)
    assert not _quiet(sm.save_enhanced_game, "b.hm")
    log = os.path.join(sm.save_directory, "save_crash_log.txt")
    assert "ZeroDivisionError" in open(log, encoding="utf-8").read()


def test_plain_copy_handles_odd_shapes():
    class K(str, Enum):
        A = "a"
    Pair = collections.namedtuple("Pair", "x y")
    out = sls._plain_data_graph({K.A: 1, "p": Pair(1, 2)})
    assert [type(k) for k in out] == [str, str]
    assert out["p"] == (1, 2) and type(out["p"]) is tuple
    deep = []
    for _ in range(200):
        deep = [deep]
    with pytest.raises(sls.SaveSerializationError):
        sls._plain_data_graph(deep)


def test_a_save_too_big_to_read_is_refused(monkeypatch):
    from multiplayer import snapshot
    blob = sls.encode_save_bytes({"x": "y" * 5000})
    assert snapshot.unpacked_size(blob) > 5000
    monkeypatch.setattr(snapshot, "MAX_DECOMPRESSED", 1000)
    with pytest.raises(sls.SaveSerializationError, match="larger than"):
        sls.encode_save_bytes({"x": "y" * 5000})


def test_rename_and_delete_take_the_details_along(tmp_path):
    a = tmp_path / "a.hm"
    for name in ("a.hm", "a.hm.meta.json", "taken.hm"):
        (tmp_path / name).write_text("x")
    for bad in ("../b", "x/y", "x\\y", "", ".."):
        with pytest.raises(ValueError):
            sls.rename_save(str(a), bad)
    with pytest.raises(FileExistsError):
        sls.rename_save(str(a), "taken")
    new = sls.rename_save(str(a), "b")
    assert sorted(os.listdir(tmp_path)) == [
        "b.hm", "b.hm.meta.json", "taken.hm"]
    sls.delete_save(new)
    assert os.listdir(tmp_path) == ["taken.hm"]


def _offer_game(gm):
    return gm, next(p for p in gm.user_team.roster
                    if p.contract.years_remaining == 1)


@pytest.fixture
def screen(gm, monkeypatch):
    from types import SimpleNamespace as NS
    from PySide6.QtWidgets import QApplication
    import native_ui.screens.contract_negotiation as cn
    app = QApplication.instance() or QApplication([])
    said = []
    for kind in ("information", "warning"):
        monkeypatch.setattr(cn.modal, kind,
                            lambda *a, **k: said.append(a[1:3]))
    scr = cn.ContractNegotiationScreen(
        gm, NS(show_screen=lambda *a: said.append(("go", a[0])),
               game=gm, styleSheet=lambda: ""))
    scr.said, scr.app = said, app
    return scr


def test_negotiation_screen_shows_the_counter(gm, screen, monkeypatch):
    """A standard offer's counter comes by mail; the screen missed it."""
    from types import SimpleNamespace as NS
    _gm, p = _offer_game(gm)
    seen = {}

    def answer(player, extension=False, notify="popup"):
        seen.update(clause=player.offered_clause_kind, ext=extension)
        gm.user_team.inbox.messages.append(NS(
            action_type="contract_counter", action_done=False,
            action_data={"player_id": p.id, "asking_price": 4_000_000,
                         "years": 3}))
        return False
    monkeypatch.setattr(gm, "handle_contract_offer", answer)
    monkeypatch.setattr(gm, "_validate_contract_terms",
                        lambda *a, **k: (True, ""))
    import native_ui.screens.contracts as c
    monkeypatch.setattr(c, "_extension_window", lambda *a: (True, ""))
    pay = p.contract.salary
    screen.set_negotiation(p, is_extension=True)
    screen._clause_combo.setCurrentIndex(
        screen._clause_combo.findData("ntc"))
    screen._on_counter()
    assert seen == {"clause": "ntc", "ext": True}
    assert screen.said[-1][0] == "Counter-Offer"
    assert "$4.00M × 3 years" == screen._demand_label.text()
    assert p.contract.salary == pay
    assert not hasattr(p, "offered_signing_bonus")
    screen._player = p
    c.negotiate_walk(gm, p.id)
    assert gm.user_team.inbox.messages[-1].action_done


def test_entry_level_term_is_locked_and_reads_salary(gm, screen,
                                                     monkeypatch):
    kid = next(p for p in gm.user_team.prospects if p.age < 22)
    monkeypatch.setattr(gm, "handle_elc_offer", lambda *a, **k: {
        "verdict": "counter", "note": "",
        "counter": {"salary": 950_000, "signing_bonus": 90_000}})
    screen.set_negotiation(kid, is_elc=True)
    assert not screen._years_slider.isEnabled()
    screen._on_counter()
    assert screen._demand_label.text().startswith("$0.95M")


def test_expired_deal_counts_as_expiring():
    from types import SimpleNamespace as NS
    from native_ui.screens.contract_negotiation import _expiring
    row = [_expiring(NS(contract=NS(years_remaining=y))) for y in (0, 1, 2)]
    assert row == [True, True, False]
    assert not _expiring(NS(contract=None))
