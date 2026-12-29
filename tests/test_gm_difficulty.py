"""GM difficulty whole-game: ordering, Normal identity, old-save default."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from gm_difficulty import params, resolve, stamp, LEVELS

def test_ordering():
    p = [params(l) for l in LEVELS]
    assert [x.temp_scale for x in p] == sorted((x.temp_scale for x in p), reverse=True)
    assert [x.toughness for x in p] == sorted(x.toughness for x in p)
    assert [x.overpay for x in p] == sorted((x.overpay for x in p), reverse=True)
    assert [x.claim_bar for x in p] == sorted(x.claim_bar for x in p)
    assert p[0].noise > 0 and all(x.noise == 0 for x in p[1:])

def test_normal_identity_and_old_save():
    n = params("Normal")
    assert (n.temp_scale, n.noise, n.toughness, n.overpay, n.claim_bar) == (1,0,1,1,1)
    class Old: pass
    assert resolve(Old()) == "Normal"
    assert resolve(None) == "Normal"
    assert resolve({"gm_difficulty": "elite"}) == "Elite"
    assert resolve({"gm_difficulty": "bogus"}) == "Normal"

def test_stamp_and_resolve_team():
    class T: pass
    class L: pass
    lg = L(); lg.teams = [T(), T()]
    assert stamp(lg, "Hard") == "Hard"
    assert resolve(lg.teams[0]) == "Hard" and resolve(lg) == "Hard"

if __name__ == "__main__":
    test_ordering(); test_normal_identity_and_old_save(); test_stamp_and_resolve_team()
    print("gm difficulty OK")
