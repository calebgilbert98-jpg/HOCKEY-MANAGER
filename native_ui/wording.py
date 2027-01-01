"""Headings in ordinary letters.

Screens wrote their headings in capitals. When every line shouts nothing
stands out, so headings are set in sentence case and the short forms
hockey people know stay as they are.
"""
import re

_KEEP = {w.lower(): w for w in (
    "NHL AHL ECHL KHL OVR POT GM AGM PP PK IR LTIR UFA RFA ELC NMC NTC GP TOI "
    "AI CSV LW RW LD RD OT PIM SV GAA CF FF xG PDO CBA QO MP TBD C G D A W L "
    "SHL NL DEL CZE PTS U20 U23 II III IV AAV VS").split()}
_KEEP.update({"vs": "vs", "a": "a", "stanley": "Stanley", "cup": "Cup",
              "vezina": "Vezina", "hart": "Hart", "norris": "Norris",
              "calder": "Calder", "european": "European"})
_WORD = re.compile(r"[A-Za-z][A-Za-z0-9']*")


def sentence(text):
    """`TEAM LEADERS` -> `Team leaders`; `NHL ROSTER` -> `NHL roster`.
    Text that isn't all capitals only gets its first letter."""
    text = str(text)
    if text != text.upper() or not any(c.isalpha() for c in text):
        return text[:1].upper() + text[1:]
    first = True

    def word(m):
        nonlocal first
        w = m.group(0)
        out = _KEEP.get(w.lower(), w.lower())
        if first and out == out.lower():
            out = out[:1].upper() + out[1:]
        first = False
        return out
    return _WORD.sub(word, text)
