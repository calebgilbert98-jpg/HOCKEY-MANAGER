"""Rivalries on its own page: the same view as Morale's tab."""
from .base import BaseScreen
from .morale import MoraleScreen
from .rivalries_tab import RivalriesTabMixin
from .systems_common import systems_nav_bar


class SystemsRivalryScreen(RivalriesTabMixin, BaseScreen):
    """Your bad blood and the league's."""

    title = "Rivalry"

    _resolve = MoraleScreen._resolve
    _mp_send = MoraleScreen._mp_send
    _head_coach = staticmethod(MoraleScreen._head_coach)

    def _build_body(self):
        self._layout.addLayout(systems_nav_bar(self))
        self._layout.addWidget(self._make_rivalries_tab(), 1)
        self.refresh()

    def refresh(self):
        if hasattr(self, "_league_feuds"):
            self._load_rivalries()
