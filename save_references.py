"""Save-file names and the links between saved objects.

Mixed into GameSaveManager. Players and staff are saved by id, so once every
pool is restored this points reports, scout assignments, trade blocks and
renewal offers back at the real objects. It also keeps each career's own
files apart from every other career's.
"""
import os
from enum import Enum
from typing import Any, Dict, List


class SaveReferencesMixin:
    def _hold_world(self):
        """The open career's own objects, to swap back if a load fails.

        A load builds new clubs, players and lists, so the top level of
        each holder is all it changes. Nothing is serialized here: that
        cost seconds on every load, for a failure that rarely comes."""
        import random
        import gm_difficulty as _gmd
        gm = self.game_manager
        holders = {id(h): h for h in (
            gm, getattr(gm, 'game_manager', None), getattr(gm, 'app', None),
            getattr(gm, 'league', None),
            getattr(gm, 'database_manager', None),
            getattr(gm, 'media_system', None))
            if h is not None and hasattr(h, '__dict__')}
        def shallow(v):
            return v.copy() if type(v) in (dict, list, set) else v
        return ([(h, {k: (v, shallow(v)) for k, v in h.__dict__.items()})
                 for h in holders.values()],
                random.getstate(), _gmd.career_rules_dict())

    def _put_world_back(self, held) -> bool:
        import random
        import gm_difficulty as _gmd
        holders, rng, rules = held
        for holder, state in holders:
            holder.__dict__.clear()
            for name, (value, contents) in state.items():
                if type(value) in (dict, set):
                    value.clear()
                    value.update(contents)
                elif type(value) is list:
                    value[:] = contents
                holder.__dict__[name] = value
        random.setstate(rng)
        _gmd.set_career_rules(rules)
        if getattr(self.game_manager, "user_team", None) is None:
            return True   # no career was open: nothing more to set again
        # The load also changed settings that live outside these objects
        # (ledger, scoring rate, pick clock). Loading the old world from
        # its own data sets them all again.
        return self._restore_game_state(self.create_save_data())

    @staticmethod
    def _blank_league(league):
        """Every attribute back to a new league's, in place. The object is
        reused between careers, and whatever a save did not mention kept
        the value of the career that was open before."""
        import dataclasses
        keep = getattr(league, '_game_manager', None)
        league.__dict__.clear()
        for f in (dataclasses.fields(league)
                  if dataclasses.is_dataclass(league) else ()):
            if f.default_factory is not dataclasses.MISSING:
                setattr(league, f.name, f.default_factory())
            elif f.default is not dataclasses.MISSING:
                setattr(league, f.name, f.default)
        league._game_manager = keep

    #: What a save without the key means. The manager is reused between
    #: careers, so a missing key must clear the old career's value.
    _MISSING_MEANS = {
        'schedule': list, 'game_results': list, 'deadline_clock': dict,
        'league_history': dict, 'narrative_ledger': dict,
        'shot_charts': dict, 'player_stats_history': dict,
        'team_stats_history': dict, 'draft_classes': dict,
        'scout_region_assignments': dict, 'waiver_claims': list,
        'trade_history': list, 'contract_negotiations': dict,
        'inbox_messages': list, 'news_stories': list,
        'training_programs': dict, 'media_storylines': list,
        'recently_viewed_players': list, 'free_agents': list,
        '_fantasy_draft_captaincy_deferred': bool,
        'pending_fantasy_draft': bool, 'pending_sessions': dict,
    }

    def _serialize_scouting_reports(self) -> Dict[str, Any]:
        """Serialize the LIVE scouting reports (user_team.scouting_reports).

        All live writes — regional beats, pro beats, user assignments — go to
        user_team.scouting_reports; game_manager.scouting_reports is never
        written. Reports become pickle-free dicts with player/scout stored by
        id (see ScoutingReport.to_dict)."""
        try:
            return self._reports_of(getattr(self.game_manager, 'user_team',
                                            None))
        except Exception as e:
            print(f"Error serializing scouting reports: {e}")
            return {}

    @staticmethod
    def _reports_of(team) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        for pid, rep in (getattr(team, 'scouting_reports', None)
                         or {}).items():
            try:
                out[str(pid)] = rep.to_dict()
            except Exception:
                continue
        return out

    def _serialize_club_reports(self) -> Dict[str, Dict[str, Any]]:
        """Reports of the other clubs people run, by club name."""
        from scouting import human_clubs
        own = getattr(self.game_manager, 'user_team', None)
        rows = {t.team_name: self._reports_of(t)
                for t in human_clubs(self.game_manager) if t is not own}
        return {name: reports for name, reports in rows.items() if reports}

    def _serialize_media_storylines(self) -> List[Dict[str, Any]]:
        """Serialize active media storylines (Bucket 1: cross-season bleed).

        Storylines were never persisted — every save/load wiped the narrative
        state. Now serialized as plain dicts; restored on load with old-save
        default of empty list."""
        try:
            media = getattr(self.game_manager, 'media_system', None)
            if media is None:
                # Try app-level media system
                app = getattr(self.game_manager, 'app', None)
                media = getattr(app, 'media_system', None) if app else None
            if media is None:
                return []
            storylines = getattr(media, 'storylines', []) or []
            out = []
            for s in storylines:
                try:
                    # Only persist active storylines (resolved ones are done)
                    if hasattr(s, 'is_active'):
                        # We persist all — the load restores and is_active filters
                        pass
                    out.append({
                        'id': getattr(s, 'id', ''),
                        'type': (getattr(s, 'type').name if isinstance(getattr(s, 'type', None), Enum) else str(getattr(s, 'type', ''))),
                        'title': getattr(s, 'title', ''),
                        'description': getattr(s, 'description', ''),
                        'players_involved': list(getattr(s, 'players_involved', []) or []),
                        'intensity': int(getattr(s, 'intensity', 5)),
                        'duration_days': int(getattr(s, 'duration_days', 30)),
                        'created_date': getattr(s, 'created_date', None).isoformat() if hasattr(getattr(s, 'created_date', None), 'isoformat') else str(getattr(s, 'created_date', '')),
                        'last_mentioned': getattr(s, 'last_mentioned', None).isoformat() if hasattr(getattr(s, 'last_mentioned', None), 'isoformat') else str(getattr(s, 'last_mentioned', '')),
                        'resolution': getattr(s, 'resolution', None),
                    })
                except Exception:
                    continue
            return out
        except Exception:
            return []

    @staticmethod
    def _career_id(league) -> str:
        cid = str(getattr(league, 'career_id', '') or '')
        if not cid and league is not None:
            import uuid
            cid = uuid.uuid4().hex[:8]
            league.career_id = cid
        return cid

    def career_file_name(self, prefix: str, suffix: str = "") -> str:
        """A save name only the current career uses."""
        league = getattr(self.game_manager, 'league', None)
        return (f"{prefix}_{self._career_id(league)}"
                f"{'_' + suffix if suffix else ''}.hm")

    def unused_file_name(self, stem: str) -> str:
        """stem.hm, or stem_2.hm and so on when that file exists."""
        name, n = f"{stem}.hm", 1
        while os.path.exists(os.path.join(self.save_directory, name)):
            n += 1
            name = f"{stem}_{n}.hm"
        return name

    def _players_by_id(self) -> Dict[Any, Any]:
        """Every live player in the restored world. Clubs win an id clash."""
        gm = self.game_manager
        league = getattr(gm, 'league', None)
        rows = [getattr(league, name, None) for name in (
            'prospect_world_pool', 'draft_reentries', 'undrafted_pool',
            'draft_prospects', 'free_agents')]
        rows.append(getattr(gm, 'free_agents', None))
        for team in getattr(league, 'teams', None) or []:
            rows += [team.prospects, team.ahl_roster, team.roster]
        return {getattr(p, 'id', None): p
                for pool in rows for p in (pool or [])}

    def _separate_world_pool(self, league) -> int:
        """Junior world players never share an id with anyone else. The
        same kid listed twice leaves the world pool; a different player
        who was given a used id gets a fresh one. Returns repairs made."""
        pool = getattr(league, 'prospect_world_pool', None)
        if not isinstance(pool, list) or not pool:
            return 0
        import game_classes as _gc

        def who(p):
            return (getattr(p, 'first_name', ''), getattr(p, 'last_name', ''),
                    str(getattr(p, 'birth_date', '')))
        rows = [getattr(league, n, None) for n in (
            'free_agents', 'draft_prospects', 'undrafted_pool',
            'draft_reentries')]
        rows.append(getattr(self.game_manager, 'free_agents', None))
        for team in getattr(league, 'teams', None) or []:
            rows += [team.roster, team.ahl_roster, team.prospects]
        seen = {getattr(p, 'id', None): p for r in rows for p in (r or [])}
        keep, fixed = [], 0
        for p in pool:
            other = seen.get(p.id)
            if other is not None:
                fixed += 1
                if other is p or who(other) == who(p):
                    continue
                p.id = next(_gc.player_id_counter)
            seen[p.id] = p
            keep.append(p)
        pool[:] = keep
        return fixed

    def _relink_references(self, save_data: Dict[str, Any]) -> None:
        """Point saved references at the restored players and staff. Runs
        once every pool is back."""
        gm = self.game_manager
        league = getattr(gm, 'league', None)
        user_team = getattr(gm, 'user_team', None)
        self._reseed_player_id_counter()
        self._separate_world_pool(league)
        players = self._players_by_id()
        teams = list(getattr(league, 'teams', None) or [])
        staff = {getattr(s, 'id', None): s for t in teams
                 for s in (getattr(t, 'staff', None) or [])}
        for name in ('free_agent_staff', 'overseas_staff'):
            for s in getattr(league, name, None) or []:
                staff.setdefault(getattr(s, 'id', None), s)
        try:
            clubs = save_data.get('club_scouting_reports') or {}
            for team in teams:
                if team is not user_team and clubs.get(team.team_name):
                    self._restore_scouting_reports(
                        clubs[team.team_name], team)
            # A remote manager loads the host's save: their own reports are
            # under their club.
            self._restore_scouting_reports(
                clubs.get(getattr(user_team, 'team_name', None))
                or save_data.get('scouting_reports') or {}, user_team)
            from scouting import assignments_for
            gm.scouting_assignments = {}
            gm.club_scouting_assignments = {}
            club_of = {getattr(s, 'id', None): t for t in teams
                       for s in (getattr(t, 'staff', None) or [])}
            for pid, sid in save_data.get('scouting_assignments') or []:
                if pid in players and sid in club_of:
                    assignments_for(gm, club_of[sid])[
                        players[pid]] = staff[sid]
        except Exception as e:
            self._note_restore_warning(
                f"scouting work could not be restored: {e}")
        by_name = {t.team_name: t for t in teams}
        offers = [{'team': by_name.get(tn), 'staff': staff.get(sid)}
                  for tn, sid in ((save_data.get('league') or {}).get(
                      'staff_renewal_offers') or [])]
        league.staff_renewal_offers = [
            o for o in offers if o['team'] is not None
            and o['staff'] in (getattr(o['team'], 'staff', None) or [])]
        # Trade blocks and coach lists are saved as copies of the objects.
        # Swap each copy for the real one, or the block and the roster
        # hold two different versions of the same man.
        try:
            for t in teams:
                block = getattr(t, 'trade_block', None)
                if isinstance(block, list):
                    block[:] = [
                        players.get(getattr(p, 'id', None), p)
                        if hasattr(p, 'contract') else p for p in block
                        if not hasattr(p, 'contract')
                        or getattr(p, 'id', None) in players]
                coaches = getattr(t, 'coaching_staff', None)
                if isinstance(coaches, list):
                    coaches[:] = [staff.get(getattr(c, 'id', None), c)
                                  for c in coaches]
            import dressing_room as _dr
            for entry in getattr(_dr, 'COACH_CAROUSEL', None) or []:
                for key, val in list(entry.items()):
                    sid = getattr(val, 'id', None)
                    if sid is not None and sid in staff:
                        entry[key] = staff[sid]
        except Exception as e:
            self._note_restore_warning(
                f"trade block or coach list could not be relinked: {e}")

    def _restore_scouting_reports(self, data: Any, user_team) -> None:
        """Rebuild a club's scouting_reports from plain dicts.

        Re-links player/scout by id against the freshly restored league (which
        rebuilds Player/Staff objects, so pickled live refs would identity-split).
        Entries whose player or scout no longer exists are dropped."""
        try:
            from game_classes import ScoutingReport
            if user_team is None:
                return
            # Index every player the restored league knows about.
            players = self._players_by_id()
            staff_by_id = {getattr(s, 'id', None): s
                           for s in getattr(user_team, 'staff', None) or []}
            restored: Dict[Any, Any] = {}
            for pid_key, rep_data in (data or {}).items():
                if not isinstance(rep_data, dict):
                    continue
                player = players.get(rep_data.get('player_id'))
                scout = staff_by_id.get(rep_data.get('scout_id'))
                if player is None or scout is None:
                    continue
                rep = ScoutingReport.from_dict_with_refs(rep_data, player, scout)
                if rep is None:
                    continue
                # Key by the live player id so lookups match report.player.id.
                restored[getattr(player, 'id', pid_key)] = rep
            user_team.scouting_reports = restored
        except Exception as e:
            print(f"Error restoring scouting reports: {e}")

    def _restore_media_storylines(self, data: Any) -> None:
        """Rebuild media_system.storylines from plain dicts.

        Restores MediaStoryline objects; old saves lack the key and start
        with an empty list. Never raises."""
        try:
            if not isinstance(data, list):
                return
            from media_system import MediaStoryline, StorylineType
            from datetime import date
            media = getattr(self.game_manager, 'media_system', None)
            if media is None:
                app = getattr(self.game_manager, 'app', None)
                media = getattr(app, 'media_system', None) if app else None
            if media is None:
                return
            restored = []
            for d in data:
                try:
                    if not isinstance(d, dict):
                        continue
                    # Parse type enum
                    type_name = d.get('type', '')
                    try:
                        stype = StorylineType[type_name] if type_name else StorylineType.BREAKOUT
                    except (KeyError, AttributeError):
                        stype = StorylineType.BREAKOUT
                    # Parse dates
                    def _parse_date(v):
                        try:
                            if hasattr(v, 'year'):
                                return v
                            return date.fromisoformat(str(v)[:10])
                        except Exception:
                            return date.today()
                    sl = MediaStoryline(
                        id=str(d.get('id', '')),
                        type=stype,
                        title=str(d.get('title', '')),
                        description=str(d.get('description', '')),
                        players_involved=list(d.get('players_involved', []) or []),
                        intensity=int(d.get('intensity', 5)),
                        duration_days=int(d.get('duration_days', 30)),
                        created_date=_parse_date(d.get('created_date')),
                        last_mentioned=_parse_date(d.get('last_mentioned')),
                        resolution=d.get('resolution'),
                    )
                    restored.append(sl)
                except Exception:
                    continue
            media.storylines = restored
        except Exception:
            pass

    def _prune_autosaves(self):
        # This career's own autosaves only: another career's are its
        # safety net, not clutter.
        self.prune_career_files(
            self.save_directory,
            self.career_file_name("autosave")[:-3] + "_",
            self.AUTOSAVE_KEEP)

    def prune_career_files(self, folder, prefix, keep):
        """Keep the newest `keep` saves named prefix*.hm in folder."""
        try:
            files = [os.path.join(folder, f) for f in os.listdir(folder)
                     if f.startswith(prefix) and f.endswith(".hm")]
            files.sort(key=os.path.getmtime, reverse=True)
            for stale in files[keep:]:
                try:
                    os.remove(stale)
                    from save_load_system import save_metadata_sidecar_path
                    side = save_metadata_sidecar_path(stale)
                    if os.path.exists(side):
                        os.remove(side)
                except OSError as e:
                    print(f"Could not remove old save {stale}: {e}")
        except Exception as e:
            print(f"Save prune failed: {e}")
