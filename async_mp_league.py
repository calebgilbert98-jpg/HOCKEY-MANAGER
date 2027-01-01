# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Async multiplayer league foundations: inbox, host resolution, no softlock.

Pure logic module (no tkinter, no sockets, stdlib only). This is the rules
core an async (play-by-mail style) league sits on: GMs submit moves whenever
they are online, the host resolves a round at the deadline, and the league
can ALWAYS advance -- a missing GM can never softlock everyone else.

Model:
  * A league has teams, each owned by a GM (or nobody), one host GM, a
    player-ownership map, and a waiver-priority order.
  * Play proceeds in rounds. While a round is OPEN, GMs drop submissions
    (lines / trade / waiver_claim) into the inbox. Every submission carries
    a caller-supplied timestamp and a per-team version number; the module
    never reads the wall clock, so resolution is fully deterministic and
    replayable from the inbox alone.
  * The HOST (and only the host -- or an acting host, see below) resolves
    the round in the published RESOLUTION_ORDER. After resolution the round
    is LOCKED; once results are recorded it is SIMMED and late submissions
    are rejected, never queued into a round that already happened.

Conflict rules (published, deterministic):
  * Trades: processed in submission order (timestamp, then inbox sequence).
    The FIRST valid trade wins. A trade is valid only if both teams still
    own every player they are sending and the partner has consented
    (``partner_accepted`` in the payload, or a matching trade submission
    from the partner naming the same players). A later trade touching a
    player who already moved is rejected ``player_already_moved`` and names
    the winning submission. Nobody can trade a player they do not own.
  * Waiver claims: one winner per player -- earliest in waiver priority,
    then earliest timestamp, then team_id. Losers are rejected with the
    winner named. A claim on a player who is not actually available
    (owned, and not on the waiver wire) is rejected.
  * Lines: only the highest version per team counts; older versions are
    superseded. Lines naming players the team no longer owns after trades
    fall back to the team's default lines instead of blocking the sim.

No-softlock guarantees:
  * Deadline timeout: at/after the deadline the host may resolve with
    whoever showed up. Teams with no lines get their default lines
    auto-submitted (source ``auto_default``); they never block the round.
  * Missing GM -> AI caretaker: a GM silent past ``caretaker_after``
    seconds (or missing ``caretaker_missed_rounds`` deadlines) is replaced
    by a caretaker that submits default lines and makes NO trades/claims
    (conservative: it protects the roster, it does not rebuild it). The
    human reclaims the team simply by submitting again.
  * Missing host -> acting host: if the host is silent past the deadline,
    authority passes deterministically to the next present GM (sorted by
    gm_id), so a vanished host cannot freeze the league either.
  * ``resolve_round`` therefore always succeeds once the deadline passes
    (or immediately, if the host forces it), even with an empty inbox,
    and always leaves every team with legal lines: ``can_sim`` is True.

Story digest: ``build_digest`` turns round results + the resolution report
into a deterministic headline/bullets recap (blowout, nail-biter, shutout,
upset, trades, waiver wins, caretaker notes) for the league inbox.

Everything round-trips through ``to_dict``/``from_dict`` as plain JSON-able
data. Deterministic: no randomness, no wall clock; all times are inputs.
"""

import copy
from dataclasses import dataclass, field
from typing import Optional

import async_trade_assets as _assets

SUBMISSION_KINDS = ("lines", "trade", "waiver_claim")
ROUND_STATES = ("open", "locked", "simmed")

# The host-authority resolution order. Published so every GM can predict
# exactly how a round will be settled before they submit.
RESOLUTION_ORDER = (
    "lock_inbox",          # freeze submissions; nothing new is accepted
    "caretakers_and_timeouts",  # absent GMs -> caretaker / default lines
    "trades_first_valid_wins",  # submission order; first valid trade wins
    "waiver_claims_by_priority",  # waiver priority, then timestamp
    "lines_latest_version",     # highest version; invalid -> default lines
    "sim_ready",           # every team has legal lines; round can sim
)


# ---------------------------------------------------------------------------
# Submissions
# ---------------------------------------------------------------------------

@dataclass
class Submission:
    """One GM move in the inbox.

    Payloads by kind:
      lines:        {"lines": [[player_id, ...], ...]} (any JSON-able shape)
      trade:        {"partner_team": id, "give": [player_id...],
                     "get": [player_id...], "give_picks": [pick_id...],
                     "get_picks": [pick_id...],
                     "retention_give": {player_id: pct},
                     "retention_get": {player_id: pct},
                     "pick_protection": {pick_id: protection},
                     "partner_accepted": bool}
                     (give/get cover roster, AHL, prospects and
                     unsigned rights; see async_trade_assets)
      waiver_claim: {"player_id": id}
    """
    submission_id: str
    team_id: str
    gm_id: str
    kind: str
    payload: dict
    submitted_at: float           # caller-supplied timestamp (any epoch)
    version: int = 1              # per (team, kind) client version
    round_id: int = 1
    source: str = "gm"            # gm | auto_default | caretaker
    status: str = "pending"       # pending|accepted|rejected|superseded
    reason: str = ""              # machine-readable reject/supersede reason
    detail: str = ""              # human-readable explanation
    host_decision: str = ""       # "" | approved | rejected (host inbox)
    host_note: str = ""           # host's note on that decision

    def __post_init__(self):
        if self.kind not in SUBMISSION_KINDS:
            raise ValueError(f"kind must be one of {SUBMISSION_KINDS}")
        self.payload = copy.deepcopy(self.payload or {})

    def to_dict(self):
        return {"submission_id": self.submission_id, "team_id": self.team_id,
                "gm_id": self.gm_id, "kind": self.kind,
                "payload": copy.deepcopy(self.payload),
                "submitted_at": self.submitted_at, "version": self.version,
                "round_id": self.round_id, "source": self.source,
                "status": self.status, "reason": self.reason,
                "detail": self.detail,
                "host_decision": self.host_decision,
                "host_note": self.host_note}

    @classmethod
    def from_dict(cls, d):
        return cls(submission_id=d["submission_id"], team_id=d["team_id"],
                   gm_id=d["gm_id"], kind=d["kind"],
                   payload=copy.deepcopy(d.get("payload", {})),
                   submitted_at=d["submitted_at"],
                   version=d.get("version", 1),
                   round_id=d.get("round_id", 1),
                   source=d.get("source", "gm"),
                   status=d.get("status", "pending"),
                   reason=d.get("reason", ""), detail=d.get("detail", ""),
                   host_decision=d.get("host_decision", ""),
                   host_note=d.get("host_note", ""))


@dataclass
class ResolutionReport:
    """What the host did with a round, in RESOLUTION_ORDER sequence."""
    round_id: int
    resolved_by: str
    resolved_at: float
    forced: bool = False
    accepted: list = field(default_factory=list)    # submission_ids
    rejected: list = field(default_factory=list)    # {id, reason, detail}
    superseded: list = field(default_factory=list)  # submission_ids
    auto_submitted: list = field(default_factory=list)  # submission_ids
    caretaker_teams: list = field(default_factory=list)
    final_lines: dict = field(default_factory=dict)  # team_id -> lines payload
    # submission_id -> cap/retention projection for accepted trades.
    # Host apply-plan data: stripped from per-GM summaries (another
    # club's cap sheet is not broadcast).
    trade_projections: dict = field(default_factory=dict)
    can_sim: bool = True
    order: tuple = RESOLUTION_ORDER

    def to_dict(self):
        return {"round_id": self.round_id, "resolved_by": self.resolved_by,
                "resolved_at": self.resolved_at, "forced": self.forced,
                "accepted": list(self.accepted),
                "rejected": copy.deepcopy(self.rejected),
                "superseded": list(self.superseded),
                "auto_submitted": list(self.auto_submitted),
                "caretaker_teams": list(self.caretaker_teams),
                "final_lines": copy.deepcopy(self.final_lines),
                "trade_projections": copy.deepcopy(self.trade_projections),
                "can_sim": self.can_sim, "order": list(self.order)}

    @classmethod
    def from_dict(cls, d):
        return cls(round_id=d["round_id"], resolved_by=d["resolved_by"],
                   resolved_at=d["resolved_at"], forced=d.get("forced", False),
                   accepted=list(d.get("accepted", [])),
                   rejected=copy.deepcopy(d.get("rejected", [])),
                   superseded=list(d.get("superseded", [])),
                   auto_submitted=list(d.get("auto_submitted", [])),
                   caretaker_teams=list(d.get("caretaker_teams", [])),
                   final_lines=copy.deepcopy(d.get("final_lines", {})),
                   trade_projections=copy.deepcopy(
                       d.get("trade_projections", {})),
                   can_sim=d.get("can_sim", True),
                   order=tuple(d.get("order", RESOLUTION_ORDER)))


@dataclass
class StoryDigest:
    """Deterministic recap of a simmed round for the league inbox."""
    round_id: int
    headline: str
    bullets: list = field(default_factory=list)

    def render_text(self):
        lines = [f"Round {self.round_id} digest: {self.headline}"]
        lines += [f"  - {b}" for b in self.bullets]
        return "\n".join(lines) + "\n"

    def to_dict(self):
        return {"round_id": self.round_id, "headline": self.headline,
                "bullets": list(self.bullets)}

    @classmethod
    def from_dict(cls, d):
        return cls(round_id=d["round_id"], headline=d["headline"],
                   bullets=list(d.get("bullets", [])))


# ---------------------------------------------------------------------------
# League
# ---------------------------------------------------------------------------

class AsyncMPLeague:
    """Host-authoritative async league. See module docstring for the rules."""

    def __init__(self, league_id, host_gm_id, teams, player_owners=None,
                 waiver_priority=None, default_lines=None, waiver_wire=(),
                 deadline=None, caretaker_after=7 * 24 * 3600,
                 caretaker_missed_rounds=2, round_id=1,
                 pick_owners=None, player_info=None, pick_info=None,
                 team_cap=None):
        """teams: {team_id: gm_id or None}. player_owners: {player_id: team_id}.
        waiver_priority: team_ids, earliest = highest priority (defaults to
        sorted team_ids). default_lines: {team_id: lines payload} used for
        timeouts/caretakers. deadline: timestamp the open round closes."""
        self.league_id = league_id
        self.host_gm_id = host_gm_id
        self.teams = dict(teams)
        self.player_owners = dict(player_owners or {})
        self.waiver_priority = list(waiver_priority or sorted(self.teams))
        self.default_lines = copy.deepcopy(default_lines or {})
        self.waiver_wire = list(waiver_wire)
        # Canonical asset/cap snapshot for trade+waiver validation
        # (async_trade_assets shapes). Empty = legacy bare core: basic
        # player-ownership trades still resolve, picks/retention fail
        # closed as unverifiable rather than moving on trust.
        self.pick_owners = dict(pick_owners or {})
        self.player_info = copy.deepcopy(player_info or {})
        self.pick_info = copy.deepcopy(pick_info or {})
        self.team_cap = copy.deepcopy(team_cap or {})
        self.deadline = deadline
        self.caretaker_after = caretaker_after
        self.caretaker_missed_rounds = caretaker_missed_rounds
        self.round_id = round_id
        self.round_state = "open"
        self.inbox = []               # list[Submission], current round
        self.archive = []             # list[Submission], past rounds
        self.seq = 0                  # deterministic submission counter
        self.last_seen = {}           # gm_id -> timestamp
        self.missed_rounds = {t: 0 for t in self.teams}
        self.caretaker_teams = set()  # team_ids currently AI-run
        self.results = []             # last simmed round's game results
        self.last_report = None       # ResolutionReport or None
        self.last_digest = None       # StoryDigest or None (persisted)

    # -- helpers ------------------------------------------------------------
    def _next_id(self):
        self.seq += 1
        return f"sub-{self.seq:04d}"

    def team_of_gm(self, gm_id):
        for team_id in sorted(self.teams):
            if self.teams[team_id] == gm_id:
                return team_id
        return None

    def roster(self, team_id):
        return sorted(p for p, t in self.player_owners.items() if t == team_id)

    def _default_lines_for(self, team_id):
        if team_id in self.default_lines:
            return copy.deepcopy(self.default_lines[team_id])
        # No configured default: dress the whole roster in id order. Always
        # legal, always available -- this is the floor of the no-softlock
        # guarantee.
        return {"lines": [self.roster(team_id)]}

    # -- inbox --------------------------------------------------------------
    def submit(self, team_id, gm_id, kind, payload, submitted_at, version=1):
        """Drop a submission in the inbox. Returns the Submission; check its
        status -- rejections (locked round, stale version, not your team)
        come back immediately as status='rejected' with a reason, and are
        still recorded so the GM can see what happened."""
        # Normalize asset payloads at the door (defense in depth: the
        # bridge already sanitized, direct callers get the same shape).
        # A malformed trade/claim is recorded rejected, never queued.
        malformed = ""
        if kind == "trade":
            try:
                accepted_flag = bool((payload or {}).get(
                    "partner_accepted"))
                payload = _assets.sanitize_trade_payload(payload)
                if accepted_flag:
                    # Only reachable by trusted in-process callers; the
                    # wire bridge strips this flag before submit().
                    payload["partner_accepted"] = True
            except ValueError as exc:
                malformed = str(exc)
        elif kind == "waiver_claim":
            try:
                payload = _assets.sanitize_waiver_payload(payload)
            except ValueError as exc:
                malformed = str(exc)
        sub = Submission(submission_id=self._next_id(), team_id=team_id,
                         gm_id=gm_id, kind=kind, payload=payload,
                         submitted_at=submitted_at, version=version,
                         round_id=self.round_id)
        self.inbox.append(sub)

        def reject(reason, detail):
            sub.status, sub.reason, sub.detail = "rejected", reason, detail
            return sub

        if self.round_state != "open":
            return reject("locked_after_sim" if self.round_state == "simmed"
                          else "round_locked",
                          f"Round {self.round_id} is {self.round_state}; "
                          "submissions are closed.")
        if team_id not in self.teams:
            return reject("unknown_team", f"No team {team_id!r} in this league.")
        if self.teams[team_id] != gm_id:
            return reject("not_your_team",
                          f"{gm_id} does not run {team_id}.")
        if malformed:
            return reject("malformed", malformed)
        if kind == "waiver_claim":
            pid = sub.payload.get("player_id")
            dupe = [o for o in self.inbox
                    if o is not sub and o.team_id == team_id
                    and o.kind == "waiver_claim"
                    and o.status == "pending"
                    and o.payload.get("player_id") == pid]
            if dupe:
                return reject(
                    "duplicate_claim",
                    f"{team_id} already has a pending claim on {pid} "
                    f"({dupe[0].submission_id}).")
        if kind == "lines":
            # Stale version: a newer lines submission already exists.
            newer = [s for s in self.inbox
                     if s is not sub and s.team_id == team_id
                     and s.kind == "lines" and s.status == "pending"
                     and s.version >= version]
            if newer:
                return reject("stale_version",
                              f"Lines version {version} is not newer than "
                              f"version {max(s.version for s in newer)} already in.")
            for old in self.inbox:
                if (old is not sub and old.team_id == team_id
                        and old.kind == "lines" and old.status == "pending"):
                    old.status = "superseded"
                    old.reason = "superseded_by_newer_version"
                    old.detail = f"Replaced by lines version {version}."
        # A returning human GM reclaims their team from the caretaker.
        self.last_seen[gm_id] = max(submitted_at, self.last_seen.get(gm_id, submitted_at))
        self.caretaker_teams.discard(team_id)
        return sub

    def pending(self, kind=None):
        return [s for s in self.inbox if s.status == "pending"
                and (kind is None or s.kind == kind)]

    def find_submission(self, submission_id, include_archive=False):
        for sub in self.inbox:
            if sub.submission_id == submission_id:
                return sub
        if include_archive:
            for sub in reversed(self.archive):
                if sub.submission_id == submission_id:
                    return sub
        return None

    # -- host inbox / partner consent / withdraw ---------------------------
    def host_decide(self, submission_id, approve, note=""):
        """Host inbox decision on one pending submission.

        Rejecting kills it at resolution (reason ``host_rejected``)
        even if it would otherwise be valid. Approving records the
        host's blessing; it does NOT override validity (ownership,
        first-valid-trade-wins) and does NOT substitute for a human
        partner's consent, even one an AI caretaker covers -- it only
        speaks for an AI partner club, where the host is the league
        office.
        Returns the Submission, or None if unknown/not pending."""
        sub = self.find_submission(submission_id)
        if sub is None or sub.status != "pending":
            return None
        sub.host_decision = "approved" if approve else "rejected"
        sub.host_note = str(note or "")[:200]
        return sub

    def consent_trade(self, submission_id, team_id, accept=True):
        """Partner GM answers a pending trade submission.

        Only the named partner team may consent/decline. Accept sets
        ``partner_accepted`` (the flag clients may never self-assert
        over the wire -- the transport strips it and routes consent
        through here). Decline rejects the submission immediately.
        Returns (ok, detail)."""
        sub = self.find_submission(submission_id)
        if sub is None or sub.kind != "trade":
            return False, "No such trade submission."
        if sub.status != "pending":
            return False, f"That trade is already {sub.status}."
        if sub.payload.get("partner_team") != team_id:
            return False, "Only the trade partner can answer this offer."
        if accept:
            sub.payload["partner_accepted"] = True
            return True, "Trade accepted; it resolves at the deadline."
        sub.status, sub.reason = "rejected", "partner_rejected"
        sub.detail = f"{team_id} declined the trade."
        return True, "Trade declined."

    def withdraw(self, submission_id, team_id):
        """A GM withdraws their own pending submission."""
        sub = self.find_submission(submission_id)
        if sub is None or sub.team_id != team_id:
            return False, "No such submission for your team."
        if sub.status != "pending":
            return False, f"That submission is already {sub.status}."
        sub.status, sub.reason = "rejected", "withdrawn"
        sub.detail = "Withdrawn by the submitting GM."
        return True, "Submission withdrawn."

    def sync_canonical(self, teams=None, player_owners=None,
                       waiver_wire=None, default_lines=None,
                       pick_owners=None, player_info=None, pick_info=None,
                       team_cap=None, waiver_priority=None):
        """Rebind the abstract league to canonical host state.

        Live play (claims, trades, call-ups) moves players outside
        the async inbox; the host re-syncs ownership/teams before
        validating a submission or resolving a round so decisions
        are made against current truth, and any apply failure from
        the previous round self-heals here. Inbox/history untouched."""
        if teams is not None:
            self.teams = dict(teams)
            for team_id in self.teams:
                self.missed_rounds.setdefault(team_id, 0)
            self.waiver_priority = [t for t in self.waiver_priority
                                    if t in self.teams] + \
                [t for t in sorted(self.teams)
                 if t not in self.waiver_priority]
        if player_owners is not None:
            self.player_owners = dict(player_owners)
        if waiver_wire is not None:
            self.waiver_wire = list(waiver_wire)
        if default_lines is not None:
            self.default_lines = copy.deepcopy(default_lines)
        if pick_owners is not None:
            self.pick_owners = dict(pick_owners)
        if player_info is not None:
            self.player_info = copy.deepcopy(player_info)
        if pick_info is not None:
            self.pick_info = copy.deepcopy(pick_info)
        if team_cap is not None:
            self.team_cap = copy.deepcopy(team_cap)
        if waiver_priority:
            # Canonical priority (standings-based, claim-demoted) wins
            # over the sorted-teams default; unknown clubs append.
            order = [t for t in waiver_priority if t in self.teams]
            order += [t for t in sorted(self.teams) if t not in order]
            self.waiver_priority = order

    def due(self, now):
        """True when the open round's deadline has passed."""
        return (self.round_state == "open" and self.deadline is not None
                and now >= self.deadline)

    def summary(self, for_team=None, now=None):
        """Plain-data round summary for transport/UI.

        ``for_team`` scopes private detail: that team's own
        submissions in full, plus trades awaiting ITS consent.
        Everyone sees counts, caretakers, deadline and the last
        digest/report headline -- never another GM's lines."""
        own = [s.to_dict() for s in self.inbox
               if for_team is not None and s.team_id == for_team]
        awaiting = []
        if for_team is not None:
            for s in self.pending("trade"):
                if s.payload.get("partner_team") == for_team \
                        and not s.payload.get("partner_accepted"):
                    awaiting.append(s.to_dict())
        counts = {}
        for s in self.inbox:
            if s.status == "pending":
                counts[s.team_id] = counts.get(s.team_id, 0) + 1
        return {
            "league_id": self.league_id,
            "round_id": self.round_id,
            "round_state": self.round_state,
            "deadline": self.deadline,
            "due": bool(now is not None and self.due(now)),
            "host_gm_id": self.host_gm_id,
            "teams": dict(self.teams),
            "pending_counts": counts,
            "caretaker_teams": sorted(self.caretaker_teams),
            "your_team": for_team,
            "your_submissions": own,
            "awaiting_your_consent": awaiting,
            # The wire and the priority order are public league facts;
            # who claimed whom is not (counts only, above). Cap data
            # is scoped to the requesting GM's own club.
            "waiver_wire": list(self.waiver_wire),
            "waiver_priority": list(self.waiver_priority),
            "your_cap": (copy.deepcopy(self.team_cap.get(for_team))
                         if for_team is not None else None),
            "last_digest": (self.last_digest.to_dict()
                            if self.last_digest else None),
            # Report without final_lines / trade_projections: another
            # GM's lines and cap sheet are private even after
            # resolution.
            "last_report": ({k: v for k, v in
                             self.last_report.to_dict().items()
                             if k not in ("final_lines",
                                          "trade_projections")}
                            if self.last_report else None),
            "resolution_order": list(RESOLUTION_ORDER),
        }

    # -- presence / caretakers / host authority -----------------------------
    def heartbeat(self, gm_id, now):
        """Presence ping (connect/reconnect/submit). A GM who is back
        reclaims their club from the caretaker immediately; their
        pending submissions were never touched while they were gone."""
        self.last_seen[gm_id] = max(now, self.last_seen.get(gm_id, now))
        team_id = self.team_of_gm(gm_id)
        if team_id is not None:
            self.caretaker_teams.discard(team_id)

    def note_absent(self, gm_id, now):
        """Mark a GM disconnected: caretaker-eligible at once, so the
        summary/digest are honest and resolution never waits on them.
        Pending submissions stand; only silence is recorded."""
        self.last_seen[gm_id] = min(
            self.last_seen.get(gm_id, now),
            now - self.caretaker_after - 1)
        team_id = self.team_of_gm(gm_id)
        if team_id is not None:
            self.caretaker_teams.add(team_id)

    def is_gm_absent(self, gm_id, now):
        seen = self.last_seen.get(gm_id)
        return seen is None or (now - seen) > self.caretaker_after

    def acting_host(self, now):
        """Who may resolve right now. The host, unless the host has gone
        silent past the deadline -- then the first present GM (sorted by
        gm_id) inherits authority so the league cannot freeze. If literally
        nobody is present, the host keeps authority on paper and the
        caretaker rules still let the round resolve when they return."""
        if self.deadline is None or now < self.deadline:
            return self.host_gm_id
        # Host authority absence is deadline-based, not caretaker-based:
        # caretaker_after defaults to 7 days, so a host who disconnects
        # (or dies and a successor promotes with this state restored)
        # froze resolution for a week past a 24h deadline. A host who
        # has not been seen since before the deadline has gone silent
        # past it; a host seen at/after the deadline keeps authority.
        _host_seen = self.last_seen.get(self.host_gm_id)
        if _host_seen is not None and _host_seen >= self.deadline:
            return self.host_gm_id
        for gm_id in sorted(g for g in self.teams.values() if g):
            if not self.is_gm_absent(gm_id, now):
                return gm_id
        return self.host_gm_id

    def refresh_caretakers(self, now):
        """Flag human clubs whose GM is absent (silent too long, or
        repeatedly missing deadlines) as AI-caretaker run. A club with
        no GM at all is simply an AI club: it gets default lines but is
        not listed as "AI caretaker running (GM absent)" in the digest."""
        for team_id in sorted(self.teams):
            gm_id = self.teams[team_id]
            if gm_id is None:
                continue
            if (self.is_gm_absent(gm_id, now)
                    or self.missed_rounds.get(team_id, 0) >= self.caretaker_missed_rounds):
                self.caretaker_teams.add(team_id)
        return sorted(self.caretaker_teams)

    # -- resolution -----------------------------------------------------------
    def resolve_round(self, resolved_by, now, force=False):
        """Host-authority resolution in RESOLUTION_ORDER. Always leaves the
        league simmable. Raises PermissionError if `resolved_by` is not the
        (acting) host, ValueError if the round is not open or the deadline
        has not passed and `force` is False."""
        if self.round_state != "open":
            raise ValueError(f"Round {self.round_id} is {self.round_state}, not open.")
        if resolved_by != self.acting_host(now):
            raise PermissionError(
                f"Only the host ({self.acting_host(now)}) may resolve the round.")
        if not force and self.deadline is not None and now < self.deadline:
            raise ValueError("Deadline has not passed; pass force=True to "
                             "resolve early.")
        report = ResolutionReport(round_id=self.round_id,
                                  resolved_by=resolved_by, resolved_at=now,
                                  forced=force)

        # 1. lock_inbox
        self.round_state = "locked"
        # Host inbox rejections land first: a vetoed submission never
        # reaches trade/waiver/lines validation.
        for sub in list(self.pending()):
            if sub.host_decision == "rejected":
                sub.status, sub.reason = "rejected", "host_rejected"
                sub.detail = ("Rejected by the host"
                              + (f": {sub.host_note}" if sub.host_note
                                 else "."))
                report.rejected.append({"id": sub.submission_id,
                                        "reason": sub.reason,
                                        "detail": sub.detail})

        # 2. caretakers_and_timeouts: absent GMs get a caretaker; any team
        #    with no pending lines gets default lines auto-submitted.
        self.refresh_caretakers(now)
        submitted_teams = {s.team_id for s in self.pending()}
        for team_id in sorted(self.teams):
            gm_id = self.teams[team_id]
            if gm_id is not None and team_id not in submitted_teams:
                self.missed_rounds[team_id] = self.missed_rounds.get(team_id, 0) + 1
            elif team_id in submitted_teams:
                self.missed_rounds[team_id] = 0
        self.refresh_caretakers(now)
        report.caretaker_teams = sorted(self.caretaker_teams)
        for team_id in sorted(self.teams):
            if not any(s.team_id == team_id for s in self.pending("lines")):
                source = "caretaker" if team_id in self.caretaker_teams else "auto_default"
                sub = Submission(
                    submission_id=self._next_id(), team_id=team_id,
                    gm_id=self.teams[team_id] or "AI_CARETAKER", kind="lines",
                    payload=self._default_lines_for(team_id),
                    submitted_at=now, version=0, round_id=self.round_id,
                    source=source)
                self.inbox.append(sub)
                report.auto_submitted.append(sub.submission_id)

        # 3. trades_first_valid_wins (submission order). Players,
        #    picks and rights all conflict the same way; cap/retention
        #    state folds forward so a later deal validates against
        #    post-trade truth, not round-start truth.
        trades = sorted(self.pending("trade"),
                        key=lambda s: (s.submitted_at, s.submission_id))
        moved_by = {}  # "player:id"/"pick:id" -> winning submission_id
        for sub in trades:
            if sub.status != "pending":  # mirror of an accepted deal
                continue
            ok, reason, detail, projection = self._validate_trade(
                sub, moved_by)
            if not ok:
                sub.status, sub.reason, sub.detail = "rejected", reason, detail
                report.rejected.append({"id": sub.submission_id,
                                        "reason": reason, "detail": detail})
                continue
            partner = sub.payload["partner_team"]
            for p in sub.payload.get("give", []):
                self.player_owners[p] = partner
                self._note_player_moved(p, sub.team_id, partner,
                                        sub.payload, projection)
            for p in sub.payload.get("get", []):
                self.player_owners[p] = sub.team_id
                self._note_player_moved(p, partner, sub.team_id,
                                        sub.payload, projection)
            for k in sub.payload.get("give_picks", []):
                self.pick_owners[k] = partner
                if k in self.pick_info:
                    self.pick_info[k]["current_team"] = partner
                    prot = (sub.payload.get("pick_protection")
                            or {}).get(k)
                    if prot:
                        self.pick_info[k]["protection"] = prot
            for k in sub.payload.get("get_picks", []):
                self.pick_owners[k] = sub.team_id
                if k in self.pick_info:
                    self.pick_info[k]["current_team"] = sub.team_id
                    prot = (sub.payload.get("pick_protection")
                            or {}).get(k)
                    if prot:
                        self.pick_info[k]["protection"] = prot
            for key in _assets.trade_asset_keys(sub.payload):
                moved_by[key] = sub.submission_id
            _assets.apply_trade_to_cap_state(
                self.team_cap, sub.payload, sub.team_id, projection)
            if projection:
                report.trade_projections[sub.submission_id] = projection
            sub.status = "accepted"
            report.accepted.append(sub.submission_id)
            # A matching partner submission is the same deal, not a rival.
            for other in trades:
                if (other is not sub and other.status == "pending"
                        and self._is_mirror_trade(sub, other)):
                    other.status = "accepted"
                    other.detail = f"Same deal as {sub.submission_id}."
                    report.accepted.append(other.submission_id)

        # 4. waiver_claims_by_priority. Eligibility first (wire, own
        #    player, roster room, cap room -- against post-trade cap
        #    state), then priority among the eligible. The winner's
        #    priority is spent (drops to the bottom), mirroring
        #    waiver_logic.note_waiver_claim, so a second claim in the
        #    same round ranks behind everyone who has not claimed.
        claims = self.pending("waiver_claim")
        by_player = {}
        for sub in claims:
            by_player.setdefault(sub.payload.get("player_id"), []).append(sub)
        for player_id in sorted(by_player, key=lambda p: str(p)):
            contenders = sorted(
                by_player[player_id],
                key=lambda s: (self._waiver_rank(s.team_id),
                               s.submitted_at, s.team_id, s.submission_id))
            eligible = []
            for sub in contenders:
                ok, reason, detail = _assets.validate_waiver_claim(
                    player_id, sub.team_id, waiver_wire=self.waiver_wire,
                    player_owners=self.player_owners,
                    player_info=self.player_info or None,
                    team_cap=self.team_cap or None)
                if ok:
                    eligible.append(sub)
                else:
                    sub.status, sub.reason, sub.detail = \
                        "rejected", reason, detail
                    report.rejected.append({"id": sub.submission_id,
                                            "reason": reason,
                                            "detail": detail})
            if not eligible:
                continue
            winner = eligible[0]
            self.waiver_wire.remove(player_id)
            self.player_owners[player_id] = winner.team_id
            if player_id in self.player_info:
                self.player_info[player_id]["team"] = winner.team_id
                self.player_info[player_id]["on_waivers"] = False
            _assets.apply_waiver_to_cap_state(
                self.team_cap, player_id, winner.team_id,
                self.player_info)
            if winner.team_id in self.waiver_priority:
                self.waiver_priority.remove(winner.team_id)
                self.waiver_priority.append(winner.team_id)
            winner.status = "accepted"
            winner.detail = (f"Claim granted to {winner.team_id} "
                             f"(waiver priority).")
            report.accepted.append(winner.submission_id)
            for sub in eligible[1:]:
                sub.status, sub.reason = "rejected", "waiver_priority"
                sub.detail = (f"{winner.team_id} had higher waiver priority "
                              f"for {player_id} ({winner.submission_id}).")
                report.rejected.append({"id": sub.submission_id,
                                        "reason": sub.reason,
                                        "detail": sub.detail})

        # 5. lines_latest_version (invalid lines -> default, never a block)
        for team_id in sorted(self.teams):
            lines_subs = [s for s in self.pending("lines")
                          if s.team_id == team_id]
            # submit() already superseded older versions; auto/caretaker
            # defaults (version 0) only exist when the GM sent nothing.
            chosen = max(lines_subs, key=lambda s: (s.version, s.submitted_at,
                                                    s.submission_id))
            named = self._players_in_lines(chosen.payload)
            strangers = sorted(p for p in named
                               if self.player_owners.get(p) != team_id)
            if strangers:
                chosen.status, chosen.reason = "rejected", "lines_not_owned"
                chosen.detail = (f"Lines name players {team_id} does not own: "
                                 f"{', '.join(strangers)}. Default lines used.")
                report.rejected.append({"id": chosen.submission_id,
                                        "reason": chosen.reason,
                                        "detail": chosen.detail})
                fallback = Submission(
                    submission_id=self._next_id(), team_id=team_id,
                    gm_id=self.teams[team_id] or "AI_CARETAKER", kind="lines",
                    payload=self._default_lines_for(team_id),
                    submitted_at=now, version=0, round_id=self.round_id,
                    source="auto_default")
                self.inbox.append(fallback)
                report.auto_submitted.append(fallback.submission_id)
                chosen = fallback
            chosen.status = "accepted"
            report.accepted.append(chosen.submission_id)
            report.final_lines[team_id] = copy.deepcopy(chosen.payload)
            for sub in lines_subs:
                if sub is not chosen and sub.status == "pending":
                    sub.status = "superseded"
                    sub.reason = "superseded_by_newer_version"

        report.superseded = [s.submission_id for s in self.inbox
                             if s.status == "superseded"]
        # 6. sim_ready: every team has legal lines by construction.
        report.can_sim = all(t in report.final_lines for t in self.teams)
        self.last_report = report
        return report

    def _waiver_rank(self, team_id):
        return (self.waiver_priority.index(team_id)
                if team_id in self.waiver_priority else len(self.waiver_priority))

    @staticmethod
    def _players_in_lines(payload):
        found = []

        def walk(node):
            if isinstance(node, str):
                found.append(node)
            elif isinstance(node, (list, tuple)):
                for item in node:
                    walk(item)
            elif isinstance(node, dict):
                for item in node.values():
                    walk(item)
        walk(payload.get("lines", []))
        return found

    @staticmethod
    def _is_mirror_trade(a, b):
        try:
            return _assets.is_mirror_trade(a.team_id, a.payload,
                                           b.team_id, b.payload)
        except ValueError:
            return False

    def _note_player_moved(self, player_id, from_team, to_team,
                           payload, projection):
        """Fold one accepted player move into the canonical snapshot:
        rights follow the prospect, retention history/amounts update
        so later validation in this round sees post-trade truth."""
        info = self.player_info.get(player_id)
        if info is None:
            return
        info["team"] = to_team
        if info.get("rights_team"):
            info["rights_team"] = to_team
        amount = (projection.get("retention_amounts") or {}).get(
            player_id, 0)
        if amount:
            info["retained_amount"] = int(
                info.get("retained_amount", 0) or 0) + amount
            info["cap_hit"] = max(
                0, int(info.get("cap_hit", 0) or 0) - amount)
            info["cap_charge"] = max(
                0, int(info.get("cap_charge", 0) or 0) - amount)
            prior = [str(t) for t in info.get("retained_by") or []]
            if from_team not in prior:
                prior.append(from_team)
            info["retained_by"] = prior

    def _validate_trade(self, sub, moved_by):
        """(ok, reason, detail, projection). Asset/cap/retention
        checks live in async_trade_assets; consent lives here."""
        partner = sub.payload.get("partner_team")
        if partner not in self.teams or partner == sub.team_id:
            return (False, "invalid_partner",
                    f"Trade partner {partner!r} is not another team.", {})
        if not _assets.trade_asset_keys(sub.payload):
            return False, "empty_trade", "Trade moves no assets.", {}
        for key in _assets.trade_asset_keys(sub.payload):
            if key in moved_by:
                kind, _, asset_id = key.partition(":")
                return (False, f"{kind}_already_moved",
                        f"{asset_id} already moved in {moved_by[key]}; "
                        f"first valid trade wins.", {})
        ok, reason, detail, projection = _assets.validate_trade(
            sub.payload, sub.team_id,
            player_owners=self.player_owners,
            pick_owners=self.pick_owners or None,
            player_info=self.player_info or None,
            pick_info=self.pick_info or None,
            team_cap=self.team_cap or None)
        if not ok:
            return ok, reason, detail, projection
        # Host approval speaks only for an AI partner (the host is the
        # league office for clubs no human runs). A human partner must
        # consent themselves, even while a caretaker covers an absent
        # GM: caretakers make no trades.
        host_speaks_for_partner = (
            sub.host_decision == "approved"
            and self.teams.get(partner) is None)
        consented = bool(sub.payload.get("partner_accepted")) \
            or host_speaks_for_partner or any(
                other is not sub and other.status == "pending"
                and self._is_mirror_trade(sub, other)
                for other in self.inbox if other.kind == "trade")
        if not consented:
            return (False, "partner_not_consented",
                    f"{partner} has not accepted this trade.", projection)
        return True, "", "", projection

    def preview_submission(self, sub):
        """Dry-run validation for the submit ack / UI cap meter.
        Returns (ok, reason, detail, projection); never mutates.
        Consent is reported separately by the caller -- a trade can
        be cap-legal and still be waiting on the partner."""
        if sub.kind == "trade":
            partner = sub.payload.get("partner_team")
            if partner not in self.teams or partner == sub.team_id:
                return (False, "invalid_partner",
                        f"Trade partner {partner!r} is not another "
                        f"team.", {})
            return _assets.validate_trade(
                sub.payload, sub.team_id,
                player_owners=self.player_owners,
                pick_owners=self.pick_owners or None,
                player_info=self.player_info or None,
                pick_info=self.pick_info or None,
                team_cap=self.team_cap or None)
        if sub.kind == "waiver_claim":
            ok, reason, detail = _assets.validate_waiver_claim(
                sub.payload.get("player_id"), sub.team_id,
                waiver_wire=self.waiver_wire,
                player_owners=self.player_owners,
                player_info=self.player_info or None,
                team_cap=self.team_cap or None)
            return ok, reason, detail, {}
        return True, "", "", {}

    # -- sim / next round -----------------------------------------------------
    def mark_simmed(self, results):
        """Record game results and lock the round for good. results: list of
        {home, away, home_goals, away_goals, home_rating?, away_rating?,
        star?}. Returns the StoryDigest for the round."""
        if self.round_state != "locked":
            raise ValueError("Resolve the round before simming it.")
        self.results = copy.deepcopy(list(results))
        self.round_state = "simmed"
        self.last_digest = build_digest(self.round_id, self.results,
                                        self.last_report)
        return self.last_digest

    def start_next_round(self, deadline=None):
        if self.round_state == "open":
            raise ValueError("Current round is still open.")
        self.archive.extend(self.inbox)
        self.inbox = []
        self.round_id += 1
        self.round_state = "open"
        self.deadline = deadline
        self.results = []
        self.last_report = None
        return self.round_id

    # -- serialization --------------------------------------------------------
    def to_dict(self):
        return {"league_id": self.league_id, "host_gm_id": self.host_gm_id,
                "teams": dict(self.teams),
                "player_owners": dict(self.player_owners),
                "waiver_priority": list(self.waiver_priority),
                "default_lines": copy.deepcopy(self.default_lines),
                "waiver_wire": list(self.waiver_wire),
                "pick_owners": dict(self.pick_owners),
                "player_info": copy.deepcopy(self.player_info),
                "pick_info": copy.deepcopy(self.pick_info),
                "team_cap": copy.deepcopy(self.team_cap),
                "deadline": self.deadline,
                "caretaker_after": self.caretaker_after,
                "caretaker_missed_rounds": self.caretaker_missed_rounds,
                "round_id": self.round_id, "round_state": self.round_state,
                "inbox": [s.to_dict() for s in self.inbox],
                "archive": [s.to_dict() for s in self.archive],
                "seq": self.seq, "last_seen": dict(self.last_seen),
                "missed_rounds": dict(self.missed_rounds),
                "caretaker_teams": sorted(self.caretaker_teams),
                "results": copy.deepcopy(self.results),
                "last_report": (self.last_report.to_dict()
                                if self.last_report else None),
                "last_digest": (self.last_digest.to_dict()
                                if self.last_digest else None)}

    @classmethod
    def from_dict(cls, d):
        league = cls(league_id=d["league_id"], host_gm_id=d["host_gm_id"],
                     teams=dict(d["teams"]),
                     player_owners=dict(d.get("player_owners", {})),
                     waiver_priority=list(d.get("waiver_priority", [])),
                     default_lines=copy.deepcopy(d.get("default_lines", {})),
                     waiver_wire=list(d.get("waiver_wire", [])),
                     deadline=d.get("deadline"),
                     caretaker_after=d.get("caretaker_after", 7 * 24 * 3600),
                     caretaker_missed_rounds=d.get("caretaker_missed_rounds", 2),
                     round_id=d.get("round_id", 1),
                     pick_owners=dict(d.get("pick_owners", {})),
                     player_info=copy.deepcopy(d.get("player_info", {})),
                     pick_info=copy.deepcopy(d.get("pick_info", {})),
                     team_cap=copy.deepcopy(d.get("team_cap", {})))
        league.round_state = d.get("round_state", "open")
        league.inbox = [Submission.from_dict(s) for s in d.get("inbox", [])]
        league.archive = [Submission.from_dict(s) for s in d.get("archive", [])]
        league.seq = d.get("seq", 0)
        league.last_seen = dict(d.get("last_seen", {}))
        league.missed_rounds = dict(d.get("missed_rounds", {}))
        league.caretaker_teams = set(d.get("caretaker_teams", []))
        league.results = copy.deepcopy(d.get("results", []))
        league.last_report = (ResolutionReport.from_dict(d["last_report"])
                              if d.get("last_report") else None)
        league.last_digest = (StoryDigest.from_dict(d["last_digest"])
                              if d.get("last_digest") else None)
        return league


# ---------------------------------------------------------------------------
# Story digest
# ---------------------------------------------------------------------------

def build_digest(round_id, results, report=None):
    """Deterministic recap from game results + (optional) resolution report.

    Picks, in order: biggest blowout, closest game, shutouts, upsets (when
    ratings are supplied), top star performance, then front-office news
    (accepted trades/claims, caretaker teams). Ties break on team names so
    the same round always reads the same way."""
    bullets = []
    games = []
    for r in results or []:
        home, away = r["home"], r["away"]
        hg, ag = int(r["home_goals"]), int(r["away_goals"])
        winner, loser = (home, away) if hg > ag else (away, home) if ag > hg else (None, None)
        games.append({**r, "home_goals": hg, "away_goals": ag,
                      "margin": abs(hg - ag), "total": hg + ag,
                      "winner": winner, "loser": loser})
    if not games:
        headline = "Quiet round: no games played."
    else:
        blowout = sorted(games, key=lambda g: (-g["margin"], -g["total"],
                                               g["home"], g["away"]))[0]
        if blowout["winner"] and blowout["margin"] >= 3:
            headline = (f"{blowout['winner']} rout {blowout['loser']} "
                        f"{max(blowout['home_goals'], blowout['away_goals'])}-"
                        f"{min(blowout['home_goals'], blowout['away_goals'])}.")
            bullets.append(f"Statement win: {headline}")
        else:
            headline = f"{len(games)} game(s) in the books."
        closest = sorted(games, key=lambda g: (g["margin"], g["home"], g["away"]))[0]
        if closest is not blowout or len(games) == 1:
            bullets.append(
                f"Nail-biter: {closest['away']} at {closest['home']} finished "
                f"{closest['away_goals']}-{closest['home_goals']}.")
        for g in sorted(games, key=lambda g: (g["home"], g["away"])):
            if g["home_goals"] == 0 or g["away_goals"] == 0:
                if g["winner"]:
                    bullets.append(f"Shutout: {g['winner']} blanked {g['loser']}.")
            hr, ar = g.get("home_rating"), g.get("away_rating")
            if hr is not None and ar is not None and g["winner"]:
                winner_rating = hr if g["winner"] == g["home"] else ar
                loser_rating = ar if g["winner"] == g["home"] else hr
                if winner_rating < loser_rating:
                    bullets.append(f"Upset: {g['winner']} ({winner_rating}) took down "
                                   f"{g['loser']} ({loser_rating}).")
        stars = sorted((g["star"] for g in games if g.get("star")), key=str)
        if stars:
            bullets.append(f"Star of the round: {stars[0]}.")
        total_goals = sum(g["total"] for g in games)
        bullets.append(f"{total_goals} goals across {len(games)} game(s) "
                       f"({total_goals / len(games):.1f} per game).")

    if report is not None:
        rep = report if isinstance(report, ResolutionReport) else ResolutionReport.from_dict(report)
        if rep.accepted:
            bullets.append(f"Front office: {len(rep.accepted)} move(s) approved "
                           f"by {rep.resolved_by}.")
        if rep.rejected:
            reasons = sorted({r["reason"] for r in rep.rejected})
            bullets.append(f"{len(rep.rejected)} move(s) rejected "
                           f"({', '.join(reasons)}).")
        if rep.caretaker_teams:
            bullets.append("AI caretaker running: "
                           + ", ".join(rep.caretaker_teams)
                           + " (GM absent; roster protected, no trades made).")
        if rep.auto_submitted:
            bullets.append(f"{len(rep.auto_submitted)} team(s) auto-submitted "
                           "default lines at the deadline.")
    # De-duplicate while preserving order (headline may repeat as a bullet).
    seen, unique = set(), []
    for b in bullets:
        if b not in seen:
            seen.add(b)
            unique.append(b)
    return StoryDigest(round_id=round_id, headline=headline, bullets=unique)
