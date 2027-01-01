"""A prospect must still be draftable after his career is reloaded."""
from datetime import date

import draft_generator as dg
import save_load_system as sls
from game_classes import PlayerPosition


def _saver_and_kid():
    return (sls.GameSaveManager.__new__(sls.GameSaveManager),
            dg.create_prospect(age=18, position=PlayerPosition.CENTER,
                               potential="A", draft_year=2027))


def _load(saver, player):
    row = sls.decode_save_bytes(sls.encode_save_bytes(
        {"p": saver._serialize_player(player)}))["p"]
    return saver._restore_player(row)


def test_prospect_is_draftable_after_every_load():
    saver, kid = _saver_and_kid()
    born = kid.birth_date
    for _ in range(3):
        kid = _load(saver, kid)
        assert kid.birth_date == born
        assert dg.is_draft_eligible(kid.birth_date, kid.nationality, 2027)


def test_save_already_holding_a_real_date_is_repaired():
    saver, kid = _saver_and_kid()
    born, kid.birth_date = kid.birth_date, date.fromisoformat(kid.birth_date)
    assert _load(saver, kid).birth_date == born
