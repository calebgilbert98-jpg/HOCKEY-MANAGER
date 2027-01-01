# 09 Multiplayer

Authoritative-host LAN multiplayer (Radmin/ZeroTier/Hamachi). One machine hosts the canonical `GameManager`; clients connect over TCP, prove a shared pairing code, claim one NHL club each, and send *intents* (`ACTION` frames). The host validates and applies every intent on its own main thread, advances days only when every human GM is ready, and pushes the whole save as a signed data-only snapshot (`STATE_SYNC`) that each client restores wholesale. Transport and trust live in `multiplayer/` (no game imports except `async_bridge`); the game-side handlers live in `game_manager_mp.py` (`MultiplayerMixin`, mixed into `GameManager`) plus dispatch/event code in `game_manager.py` 12560-13060; the only production UI is `native_ui/screens/multiplayer.py` (plus `async_mp.py` for the play-by-mail layer). Many designed pieces (acting-host promotion, draft clocks, setup-wizard MP) have no live native caller; section 7 lists them. Commit df58b438 (v0.26.107). PR #50 (buyout window) and PR #51 (`media_fine_answer` verb, branch `claude/c-mp-remote-decisions`, commit b3e8b11a) are open and NOT on this commit.

## 1. Map

| Path | Lines | Role | Key classes / functions |
|---|---|---|---|
| `multiplayer/__init__.py` | 68 | `PROTOCOL_VERSION=1`, join-secret helpers | `join_secret_from_ui`, `generate_join_secret` (12 urlsafe chars) |
| `multiplayer/protocol.py` | 744 | Framing, message types, `SUPPORTED_ACTIONS`, build pin, HMAC proofs, payload constructors | `encode_message:335`, `MessageReader:348`, `_SafeUnpickler:304`, `build_pin_mismatch:487`, `hello:527`, `welcome:559`, `client_proof/host_proof:603/608`, `advance_status:664` |
| `multiplayer/net_host.py` | 2157 | Host server: accept/peer/heartbeat/snapshot/discovery threads, lobby, claims, ready set, responder auth, reservations, handoff | `MultiplayerHost:144`, `_dispatch:1510`, `_on_hello:1654`, `_restore_rejoin:1810`, `_on_claim_team:1892`, `_on_action:1973`, `resolve_action:1401`, `_request_snapshot:810`, `_snapshot_worker:994`, `announce_day:1064`, `_advance_status_payload:1122`, `_drop_peer:2103` |
| `multiplayer/net_client.py` | 1126 | Client: connect/handshake, recv thread, latest-only snapshot decoder thread, fallback file, handoff tracking, rediscovery | `get_machine_token:90`, `MultiplayerClient:122`, `connect:246`, `poll_events:532`, `send_action:562`, `_dispatch:740`, `_on_host_handoff:963`, `_decode_and_queue_sync:1055` |
| `multiplayer/snapshot.py` | 1074 | PDSS envelope (json-graph+zlib, HMAC-SHA256), class allowlist, restricted legacy unpickler, token/RNG strip | `encode_snapshot:616`, `_decode_envelope:766`, `decode_snapshot:931`, `decode_snapshot_local:948`, `legacy_bytes:925` (now PDSS, unsigned), `strip_mp_tokens:998`, `ALLOWED_OBJECT_MODULES:119` |
| `multiplayer/fog_redact.py` | 902 | PD-25 per-viewer belief views. DEFAULT OFF (`PUCK_MP_FOG_REDACT`) | `redact_save_data:430`, `promotion_guard:770`, `sealed_audit:799` |
| `multiplayer/acting_host.py` | 474 | Host-death survival: lineage/epoch, signed handoff bundles, UDP/TCP discovery | `make_handoff:100`, `decode_handoff:136`, `persist_handoff:155`, `load_handoff:181`, `promotion_plan:194`, `discover_host:324`, `probe_endpoints:447` |
| `multiplayer/async_bridge.py` | 490 | Wire <-> `AsyncMPLeague` trust boundary (play-by-mail) | `AsyncHostSession:172` (`submit:283`, `resolve:399`, `finish_round:455`), `sanitize_submission:113`, `gm_id_for_team:57` |
| `multiplayer/spectator.py` | 197 | Signed PBP batch ring + client dedupe/gap | `SpectatorFeed:86`, `SpectatorReceiver:160` |
| `async_mp_league.py` | 1079 | Pure async-league rules core (inbox, rounds, first-valid-trade, waivers by priority, caretakers, acting host, digest) | `AsyncMPLeague:224`, `resolve_round:586`, `_validate_trade:850`, `refresh_caretakers:575`, `build_digest:1006` |
| `game_manager_mp.py` | 3926 | `MultiplayerMixin`: ~92 `_mp_*` host handlers + client UI callbacks | see handler table 2.5 |
| `game_manager.py` | 12560-13060 | Dispatch + host/client event handling | `_apply_management_action:12572`, `_apply_morale_action:12619`, `_apply_multiplayer_action:12692`, `_apply_multiplayer_snapshot:12758`, `_handle_client_event:12814`, `_handle_host_event:12865`, `_apply_rivalry_action:13009`; MP init fields 261-277; day gate 4515-4527; end-of-day broadcast 5224-5237 |
| `mp_routes.py` | 94 | Tk-free `_mp_route(app, action, params)` used by GameManager inbox decisions | `_mp_route:44` |
| `native_ui/screens/base.py` | 2233-2253 | `BaseScreen._mp_route` (raises on send failure) | |
| `native_ui/screens/multiplayer.py` | 1249 | The live MP UI: Host/Join dialogs, lobby, claim, ready, event pump, promote, host rulings | `_on_host:580`, `_on_join:670`, `_on_ready_toggle:769`, `_on_start:785`, `_teardown_session:828`, `_pump_mp_events:884`, `_poll:964`, `_on_mp_notify:991`, `_promote_to_host:1110` |
| `native_ui/screens/async_mp.py` | ~500 | Async league host/client screen; wraps `_handle_host_event` to catch `async_submit` | `canonical_provider:55`, `apply_resolution:123`, `_install_handlers:291` |
| `native_ui/screens/setup.py` | 1750-2103 | New-game wizard "Multiplayer" tab. Non-functional (see trap T9) | `_mp_start_hosted_game:1890`, `_mp_join_clicked:1944`, `_mp_apply_snapshot:2041` |
| `save_load_system.py` | 323, 1219-1245, 2215, 2354, 5031, 5248 | `decode_save_bytes`, `create_save_data(strip_mp_tokens)`, `state_provider_blob`, team `is_human_managed`/`mp_gm_token` (de)serialize | |
| tests | | `tests/test_mp_inbox_oneshot_guards.py`, `test_exploit_lane1_fixes.py`, `test_pd29_pd30_provenance_bundle.py`, `test_pd25_fog_redact.py`, `test_pd25_fog_derived.py`, `test_p789_mp_lobby.py`, `test_mp_human_*`; `qa_mp_snapshot_trust.py`; `mp_adversarial/` (not in CI) | |

## 2. How it works

### 2.1 Threads and the one rule
- Host threads: `mp-accept` (`_accept_loop:1432`), one `mp-peer-<sid>` per socket (`_peer_loop:1468` -> `_dispatch`), `mp-heartbeat` (`_heartbeat_loop:1456`: PING every 15 s, drop after 45 s of no inbound bytes), `mp-discovery` (UDP on the TCP port number), `mp-snapshot` (one worker at a time).
- Client threads: `mp-client-recv` (`_recv_loop:711`), `mp-client-snapshot` decoder (`_decoder_loop:1035`).
- Rule: network threads never touch game objects. They push `(kind, payload)` tuples onto `host.events` / `client.events` (`queue.Queue`). The UI thread drains them: `MultiplayerScreen._pump_mp_events` every 250 ms (`multiplayer.py:333-335`) calls `game._handle_host_event` or `game._handle_client_event` for each event. `AsyncMpScreen._pump` does the same every 1.5 s (`async_mp.py:285-287`). Screens are cached forever in `MainWindow._screens`, so once the MP screen has been opened its timers run regardless of which screen is visible; if it was never built, nothing drains the queues.
- Snapshot rule: while `host.snapshot_busy` is True nobody may mutate game objects. Only client actions (`_handle_host_event` defers them to `_mp_deferred_actions`) and the ready gate (`_mp_gate_pending`) honour it. See T14.

### 2.2 Wire protocol (`protocol.py`)
- Frame: 4-byte big-endian length + pickle of a dict `{"type", "seq", "ts", ...}`. Decoded with `_SafeUnpickler` (builtins only). `MAX_MESSAGE_SIZE` 64 MB. `encode_message` refuses types not in `ALL_TYPES:201`; payload keys override header keys (`body.update(payload)`).
- `seq` is per-connection, sender-assigned. `_broadcast_peers` encodes once with `seq = max(peer.seq)+1` and sets every peer's counter to it. Client `send_action` pre-assigns `seq` and stores `_pending_actions[seq] = action` for ACK correlation; the host echoes it as `action_seq`.

| Type | Dir | Payload (key fields) | Host side | Client side -> event |
|---|---|---|---|---|
| HELLO | c->h | name, version, app_version, build_commit, auth_nonce, client_proof, known_lineage_id/epoch, snapshot_formats, capabilities (rejoin_token always "") | `_on_hello:1654` | — |
| WELCOME | h->c | session_id, game_date, teams_taken, teams, host_proof, lineage_id, host_epoch, host_team_id, game_started, endpoint_port, successor_order, app_version, build_commit, capabilities | sent by `_on_hello` | `_dispatch:748` -> "welcome" (consumed inside `connect()`) |
| REJOIN_TOKEN | c->h | rejoin_token | `_dispatch:1542` -> `_restore_rejoin` (only if peer has no team) | sent by `connect:368` after WELCOME verifies |
| CLAIM_TEAM | c->h | team_id | `_on_claim_team:1892` (rate 6 burst, 0.2/s) | `claim_team:559` |
| TEAM_CLAIMED | h->all | team_id, manager_name | | `:807` sets `self.team_id` when `manager_name == self.name` (T5) -> "team_claimed" |
| LOBBY_STATE | h->all | managers [{session_id,name,team_id,ready}], successor_order, lineage_id, host_epoch | `_lobby_payload:1648` | `client.managers` -> "lobby" |
| START_GAME | h->all | — | `start_game:1054` | "game_started" |
| ACTION | c->h | action, params, seq | `_on_action:1973` -> event "action" | `send_action:562` |
| ACTION_ACK / ACTION_REJECT | h->c | action_seq, result / reason | `resolve_action:1401` | "action_ack" / "action_rejected" (toast) |
| REQUEST_STATE | c->h | — | `_on_request_state:1636` (3 s cooldown) | `request_state:572` |
| STATE_SYNC | h->c | save_bytes (signed PDSS), game_date, label, snapshot_format | `_send_state_sync:2044`, `_broadcast_state_sync:2052` | decoder -> "state_sync" {save_bytes = locally re-encoded PDSS} |
| CONTINUE_DAY | h->all | game_date | `announce_day:1064` | "day_advanced" |
| CHECKPOINT_NOTICE | h->all | label, game_date | `notify_checkpoint:1154` | "checkpoint" |
| READY / UNREADY | c->h | — | `_on_ready_changed:1875` | `send_ready/unready:590/594` |
| ADVANCE_STATUS | h->all | ready, waiting, ready_count, needed_count, host_ready, all_ready, day_paused, next_phase | `broadcast_advance_status:1140` | "advance_status" |
| TRADE_OFFER | h->c | offer_id, from_team, from_manager, offer | `send_trade_offer:1311` (registers responder) | "trade_offer" |
| TRADE_RESPONSE | c->h | offer_id, decision | `_authorize_responder:1350` -> event "trade_response" | `send_trade_response:598` |
| NTC_WAIVER_REQUEST | h->c | waiver_id, player_id, player_name, clause, dest_team, context trade/waivers | `send_ntc_waiver_request:1329` | "ntc_waiver_request" |
| NTC_WAIVER_ANSWER | c->h | waiver_id, player_id, choice ask/remove/cancel (+approved bool back-compat) | authorize -> event "ntc_waiver_answer" | `send_ntc_waiver_answer:606` |
| DRAFT_CLOCK / FANTASY_DRAFT_CLOCK | h->c | clock_id, team_id, overall, round_num, prospects / available_ids, shortlist, board | `send_draft_clock:1377` / `send_fantasy_draft_clock:1387` (NO native caller, T11) | "draft_clock" / "fantasy_draft_clock" |
| DRAFT_UPDATE | h->all | draft entry/fantasy, overall, round_num, team_id, player_name | `broadcast_draft_update:1161` | "draft_update" |
| HOST_HANDOFF | h->c | envelope (signed bundle) | `broadcast_handoff:572` (on join/claim/leave/rejoin/start/every state sync) | `_on_host_handoff:963` persists to `saves/checkpoints/client_handoff.pdss` -> "host_handoff" |
| DISCOVERY_PROBE / REPLY | c->h / h->c | nonce, lineage_id / proof, epoch, tcp_port | `_dispatch:1512` (reply then close) | `acting_host.probe_endpoint:406` |
| ASYNC_SUBMIT | c->h | envelope | `_on_async_submit:1234` -> event "async_submit" (team stamped from peer) | `send_async_submit:628` |
| ASYNC_ACK / STATE / DIGEST | h->c | envelope | `send_async_ack:1284`, `send_async_state:1290`, `broadcast_async_digest:1296` | verified -> "async_ack"/"async_state"/"async_digest" |
| SPECTATOR_EVENT / SUBSCRIBE | h->all / c->h | envelope / since_seq | `broadcast_spectator_events:1169`, `_on_spectator_subscribe:1179` | "spectator_event" {feed_status, needs_resync} |
| CHAT, PING, PONG, ERROR, GOODBYE | both | text / — / message / reason | chat rate 10 burst 2/s, relayed to others | "chat", "error", GOODBYE -> "disconnected" |

Capabilities: `pd-snapshot-1`, `async-1`, `acting-host-1`, `spectator-1` (`protocol.py:188-192`).

### 2.3 Handshake and trust
Host `_on_hello:1654`, gates in this order (each failure: `ERROR` + `peer.alive=False` + counted in `auth_rejections`, one `security_warning` event per host lifetime):
1. `version == PROTOCOL_VERSION` (1).
2. PD-29 build pin: `build_pin_mismatch(host.build_identity, hello)`. Same `app_version` required; real SHAs must match (prefix match >= 7 chars); pinned vs unpinned ("", "dev", "unknown") refused; dev vs dev accepted. Identity from `local_build_identity:436` (VERSION + BUILD/BUILD.json in `_MEIPASS`, code dir, exe dir, cwd, and each `..`).
3. `"pd-snapshot-1" in snapshot_formats`.
4. Split brain: same lineage and `known_host_epoch > host_epoch` -> refuse.
5. Pairing: `client_proof = HMAC(secret, "pd-hello:{nonce}:{name}")`. Client picks the nonce (replayable, prior review #4).
6. Accept: duplicate names suffixed " (2)" (`:1757-1764`, not atomic), `handshake_done=True`, WELCOME with `host_proof = HMAC(secret, "pd-welcome:{nonce}:{session_id}")`, LOBBY_STATE, a targeted snapshot if `_game_started`, event `manager_joined`, handoff refresh.

The secret: `MultiplayerHost.__init__` takes `join_secret` or env `PUCK_MP_JOIN_SECRET`; if neither, `generate_join_secret()` and `pairing_code_generated=True`. The MP screen never passes one, so hosts always generate a fresh code, shown in the status line and copy button (`multiplayer.py:648-661`). It keys every HMAC: snapshots, handoffs, discovery, spectator, async envelopes.

Client `connect:246`: refuses without a secret; opens socket (10 s), starts recv + decoder, sends HELLO with no token, then polls its own queue up to 10 s. On "welcome": stale-epoch check -> host proof check -> build pin -> commit lineage/epoch -> send REJOIN_TOKEN (`get_machine_token()`, `~/.puck-dynasty/mp_client_token`) -> resubscribe spectator if previously subscribed -> return the WELCOME payload. Events other than welcome/error received meanwhile go to `_connect_spill` and come out of the next `poll_events`. The "welcome" event itself is never delivered to the game layer.

### 2.4 Lobby, claim, leave, rejoin
Host side (`net_host`):
- `_on_claim_team:1892`: empty/too long id -> error; own team -> idempotent re-ack; `_game_started and peer.team_id` -> "club is locked" (late joiners without a club may still claim); `claimable = get_teams()` ids (MP screen passes every `game.league.teams` name); taken (includes `host_team_id`) -> error. Then `peer.team_id=team_id`, drop old ready vote, `_rejoin[token]=team_id`, broadcast TEAM_CLAIMED + LOBBY_STATE, events `team_claimed {session_id, name, team_id, previous_team_id, gm_token}` and `advance_changed`, handoff refresh. No reservation refusal ("good-faith multiplayer", Chris 2026-10-05): any club not held by a connected peer or the host is claimable, even one reserved for an absent GM.
- `_restore_rejoin:1810` (on REJOIN_TOKEN): look up `_rejoin[tok]` or `_rejoin_hashed[sha256(tok)]`; skip host's club; drop stale reservation for a non-claimable team; if the team is not currently held by a connected peer, assign it and emit the same broadcasts plus event `team_claimed {rejoin: True}`. If a dead peer still holds it (up to 45 s heartbeat), nothing happens and the client is not told (prior #15).
- `_drop_peer:2103` (recv EOF, send failure, heartbeat, GOODBYE, rejected HELLO): pop peer, GOODBYE, close; for handshaked peers event `manager_left {team_id}`, remove ready vote, `advance_changed`, lobby broadcast, handoff refresh. Reservation `_rejoin` is kept.

Game side (`GameManager._handle_host_event:12865`):
- `team_claimed` (12907): `team.is_human_managed = True`; if `gm_token`, clear that token from any other team and stamp `team.mp_gm_token`, `team.mp_gm_name`. `previous_team_id` is ignored (prior #6).
- `manager_left` (12933): `team.is_human_managed = False` (AI takes over at once, prior #3), drop `_mp_pending_ntc` entries for that team and `_mp_pending_offers` where it is proposer or partner.
- Host's own club: `host.host_team_id = game.user_team.team_name` (`multiplayer.py:637-641`); it is in `_teams_taken` so clients cannot claim it. Reservations are seeded from saved `team.mp_gm_token` (`multiplayer.py:628-635`).

Client side: `_apply_multiplayer_snapshot` re-points `user_team` at `mp_client.team_id` after each restore; with no team the client is a spectator (`_mp_spectator=True`, toast).

### 2.5 Actions: the host dispatch chain
`client.send_action(name, params)` (client refuses names not in `SUPPORTED_ACTIONS`) -> ACTION -> `net_host._on_action:1973`: token bucket 40 burst/20 per s; must have a team; `action in SUPPORTED_ACTIONS and isinstance(params, dict)`; if `params["team_id"]` present it must equal `peer.team_id`; `params.setdefault("team_id", peer.team_id)`; queue event `action {client_id, seq, action, params, manager}`. No dedupe, no game-started check.
-> `GameManager._handle_host_event("action")` (12866): if `mp_host.snapshot_busy` append to `_mp_deferred_actions` and return; else `_apply_multiplayer_action(action, params, manager)` -> result `(ok, detail)` or `(ok, detail, broadcast)` -> `mp_host.resolve_action(client_id, seq, ok, detail, broadcast)`: ACK + `broadcast_state_async("After action (...)")` when ok and broadcast, else REJECT.
-> `_apply_multiplayer_action:12692`: `team = _mp_find_team(params["team_id"])` (match on `team_name`); `set_lines`/`set_tactics` direct; 4 morale verbs -> `_apply_morale_action:12619` (needs a head coach); 2 rivalry verbs -> `_apply_rivalry_action:13009`; everything in the gate tuple (12714-12743) -> `_apply_management_action:12572` (name -> handler map; handler exceptions become `(False, "<action> failed: ...")`). `trade_response` and `ntc_waiver_answer` are in `SUPPORTED_ACTIONS` but fall through to "unsupported" (they have their own message types). 45 supported names, 43 routed.

Handler table (all in `game_manager_mp.py` unless noted; "claim" = inbox one-shot, see 2.8; "3-tuple" = returns broadcast flag):

| Action | Handler:line | Validates | Mutates | Native client route |
|---|---|---|---|---|
| set_lines | `_mp_set_lines:2988` | ids resolve on roster/AHL/prospects, goalie/skater slots, dupes | `team.lineup = flatten_lineup(nested)` | none (T7) |
| set_tactics | `_mp_set_tactics:3181` | module/key in `tactics.CATALOGS`, matchups 1-4 | `tx.set_team_system`, `team.line_matchups` | none |
| set_captaincy | `_mp_set_captaincy:2917` | 2 alts, roster, no goalies, unique; deposition derived from canonical letters | `captaincy_change.apply_letter_change` | none |
| set_trade_block | `_mp_set_trade_block:3251` | NHL roster only | `trade_market.get_trade_blocks(league)[team]` | none |
| sign_free_agent | `_mp_sign_free_agent:3387` | ELC branch via `handle_elc_offer(team=)`; buyout ban, `can_sign_player`, draft lock, `_validate_contract_terms`, 23-man, cap room, agent ask 70/90% | files a UFA bid `ufa_consideration.submit_ufa_offer(is_user=False)` (no instant signing) | none |
| release_player | `_mp_release_player:2409` | expired deals only | `team.remove_player`, FA pool | none |
| send_to_minors | `_mp_send_to_minors:2887` | waiver window, NHL roster; NMC -> consent flow | `_mp_demote_player:948` (exempt -> AHL quietly, else waivers) | none |
| call_up | `_mp_call_up:781` | in AHL, recall block, 23-man, cap | AHL -> roster | `GameManager.call_up_to_nhl:2892` |
| place_on_waivers | `_mp_place_on_waivers:2074` | not already, not injured, window; NMC -> consent | `_mp_apply_waiver_exposure:543` | none |
| claim_waivers | `_mp_claim_waivers:836` | on `waiver_list`, not own, healthy, 23-man, cap, no dup | `player.mp_claim_teams.append(team)` (resolved at noon by `process_waivers`, game_manager.py:3125-3175) | `waivers.py:264` (dead, T6) |
| buyout_player | `_mp_buyout_player:679` | with message_id: claim card `buyout_window` (buyout False = Keep); else June window | `buyout_window.execute_buyout`, ban stamp, FA pool | `GameManager.apply_buyout_decision:3410` |
| extend_contract | `_mp_extend_contract:1247` | final year only, terms, raise vs cap if expired, clause eligibility, one pending ext, player accepts | `apply_extension_terms`, clause restamp | `GameManager.accept_contract_counter:3250` |
| hire_staff | `_mp_hire_staff:1667` | source (FA/overseas/AHL poach), approach rules, 1-5 yrs, budget, random accept roll | `staff_market.hire_staff(force_accept=True)` | none |
| fire_staff | `_mp_fire_staff:1510` | on staff | severance, pool | none |
| assign_scout | `_mp_assign_scout:613` | is_scout | `scouting.set_scout_region` | none |
| set_practice | `_mp_set_practice:3101` | focus/intensity labels, daily gate | `gm.training_programs[pid]`, first session | none |
| start_practice_plan | `_mp_start_practice_plan:3588` | enums, total>0 | `engine.schedule_practice` | none |
| practice_session | `_mp_practice_session:2110` | enums, daily gate, can_practice | `execute_practice`, stamp | none |
| offer_sheet | `_mp_offer_sheet:1789` | real RFA on another club, terms, window, own picks, cap, 23-man, willingness | AI match decision (even for a human club, T4) then `apply_offer_sheet_matched` or `execute_offer_sheet` | none (`offer_sheets.py` only checks the window name) |
| offer_sheet_match | `_mp_offer_sheet_match:1906` | `_mp_inbox_decision_spent` | `rfa.apply_offer_sheet_match` inside `_mp_swapped_user_team` (crashes, T1) | `GameManager:3477` |
| offer_sheet_trade_alt | `_mp_offer_sheet_trade_alt:1937` | same | same (crashes, T1) | `GameManager:3507` |
| rfa_qualify | `_mp_rfa_qualify:2788` | claim card `rfa_qualifying` | `rfa.apply_qualifying_decision` (crashes after claim, T1) | `GameManager:3535` |
| staff_renew | `_mp_staff_renew:3533` | years 1/2/3/None, staffer owned, claim card `staff_renewal` (items_key offers) | `staff_renewals.apply_renewal_decision` | `GameManager:3562` |
| arbitration_walkaway | `_mp_arbitration_walkaway:559` | message type, player from message, claim single | accept sets salary/term, then `rfa.apply_walk_away` (crashes, T1) | `GameManager:3370` |
| answer_ai_offer | `_mp_answer_ai_offer:422` | negotiation awaiting_user + incoming, asset ownership both sides, inbox message if no user assets, deadline | `tn.accept/decline_negotiation` with `user_team` temporarily swapped by hand | none |
| propose_trade | `_mp_propose_trade:77` | partner, freeze, dupes, ownership, retention 1-50 on own outgoing, protection values | NTC waiver flow or `_mp_route_trade_offer:226` (3-tuple) | `trades.py:2313` (dead, T6) |
| team_talk | `_mp_team_talk:3639` | tone shape or option shape; message_id -> claim `talk_chosen` | `dressing_room`/`manager_career.apply_team_talk` | none |
| press_conference | `_mp_press_conference:2191` | stance shape or answers shape; message_id -> presser answered index; `_mp_press_budget_spend` 18 answers, morale 10/fan 15 per day | room morale, fan sentiment (no board) | none |
| draft_pick | `_mp_draft_pick:1038` | `_mp_draft_clock` state (never set natively) | registers `st["pick_id"]` only (3-tuple) | n/a |
| fantasy_draft_pick | `_mp_fantasy_draft_pick:1376` | `_mp_fantasy_clock` + dm (never set natively) | `dm.make_pick`, `assign_drafted_player` | n/a |
| return_to_junior | `_mp_return_to_junior:2725` | signed, CHL, age<20 | -> prospects, `playing_where` | none |
| set_offseason_program | `_mp_set_offseason_program:377` | `offseason_programs.apply_offseason_action` | team | `offseason_programs.py:219/247`, `development.py:1191/1223` |
| set_season_goal | `_mp_set_season_goal:372` | `season_goals.apply_season_goal_action` | team | `season_goals.py:214/429` |
| coach_checkin | `_mp_coach_checkin:905` | plain strings/lists | `coach_checkins.complete_checkin` | none |
| emergency_fill | `_mp_emergency_fill:1115` | shortfall | `roster_limits.summon_emergency_fillers` | none |
| owner_meeting | `_mp_owner_meeting:1992` | PD-21 120-day cooldown (non-host clubs) | roster morale +N | none |
| request_save | `_mp_request_save:2443` | none | `save_manager.save_game()` on host | none |
| advise_coach, unfeature_player, team_event, set_line_control | `game_manager._apply_morale_action:12619` | advice keys, roster, event names | reputation_system | `morale.py:344/503/737` |
| declare_rivalry, renounce_rivalry | `game_manager._apply_rivalry_action:13009` | target team | league rivalries | `morale.py` |

### 2.6 Snapshot pipeline (state broadcast and threading)
1. Trigger: `broadcast_state_async(label, pre_broadcast, checkpoint)` from `resolve_action` (each OK action), `start_game`, end of `_simulate_day_impl` (game_manager.py:5224-5237), `_mp_after_deadline_tick:176`. Targeted requests: `_on_request_state`, late join in `_on_hello`.
2. `_request_snapshot:810`: a broadcast clears the 5 s cache; a targeted request may be served from cache (fog off, not busy, fresh). Else if busy, merge into `_snapshot_pending` (`_queue_snapshot_locked:866`: label latest wins, pre_broadcast callbacks composed, two targets -> broadcast, checkpoint OR'd) and return False; else set `_snapshot_busy=True` and spawn `_snapshot_worker:994`.
3. Worker: run `pre_broadcast`; `_produce_snapshot_data:948`: with `save_data_provider` (preferred, unused in production) strip tokens from the dict; with legacy `state_provider` (what the MP screen wires, `multiplayer.py:599-603`: `game.save_manager.state_provider_blob()` = `encode_save_bytes(create_save_data(strip_mp_tokens=True))`) decode locally (`decode_snapshot_local`), `strip_mp_tokens` again (blanks `_TOKEN_KEYS` and `rng_seed`/`rng_state`, drops `rng_sha256`; fail-closed verify). `_encode_view` -> `SNAP.encode_snapshot(data, secret)` (fog on: `fog_redact.redact_save_data(stripped, peer.team_id)` per club). `_broadcast_state_sync` (one encode for all peers) + `broadcast_handoff`. Loop while a pending request exists (busy stays True); then clear busy and put `snapshot_done`.
4. Host main thread on `snapshot_done` (12888): replay `_mp_deferred_actions` (each OK replay starts a new snapshot, so the rest re-defer: one deferred action per snapshot cycle), then if `_mp_gate_pending` re-run the gate.
5. Client recv thread: STATE_SYNC -> `_pending_sync` slot (latest only) -> decoder thread `_decode_and_queue_sync:1055`: `decode_snapshot(bytes, secret)` (HMAC verify; `SnapshotTrustError` -> security_warning + error + `disconnect()`; other `SnapshotError` -> error) -> `legacy_bytes(data)` (unsigned local PDSS) -> `_write_fallback` to `saves/checkpoints/client_last_sync.hm` (cwd-relative) -> event `state_sync`. `poll_events` drops all but the newest `state_sync` in a batch.
6. `GameManager._apply_multiplayer_snapshot:12758`: `decode_save_bytes` -> `save_manager._restore_game_state(data)` (full replace; restores `user_team` to the HOST's club from `save_data["user_team"]`, and `is_user_team` flags on team objects) -> re-point `self.user_team` at the claimed club -> `_update_team_colors`, news rebuild, toast -> `_ui_notify("mp_state_synced", label)` -> main window `_notify_update_views`. On failure `_mp_snapshot_failed` -> error dialog + MP screen teardown.

### 2.7 Ready gate and day advance
- Votes: client `READY`/`UNREADY` -> `mark_ready/mark_unready` (`net_host:1088/1098`, `_ready[session_id]`; requires a team) -> `advance_changed`. Host vote: `game._mp_host_ready` (bool attribute, game_manager.py:268; shadows the mixin method `_mp_host_ready:73`), set only by the MP screen ready button (`_on_ready_toggle:769`).
- `_mp_evaluate_advance_gate:1136`: if busy -> `_mp_gate_pending=True`, broadcast status, return. Else `payload = host.broadcast_advance_status(self._mp_host_ready)`; `all_ready = host_ready and every active manager ready` (`_advance_status_payload:1122`; active = handshaked peers with a team; spectators never block; disconnected GMs stop blocking). If all ready -> `_mp_fire_authorized_advance:1464`.
- `_mp_fire_authorized_advance`: `_mp_advance_authorized=True`; `self.simulate_day()` synchronously on the UI thread (single-player uses a worker, main_window.py:7100-7125); finally: authorized False, `_mp_host_ready=False`, `_mp_gate_pending=False`, `reset_advance_cycle()` only if date or deadline clock moved, broadcast status.
- Inside `_simulate_day_impl:4513`: host without authorization -> `_mp_toggle_host_ready()` (only `_ui_notify("mp_host_ready_toggle")`, no vote, T13) and return; client -> toast "Only the host advances days" and return. Blockers rescind the host vote. Deadline-day 30-min tick -> `_mp_after_deadline_tick` (broadcast, no CONTINUE_DAY). Playoff day -> `_simulate_playoff_day` and early return BEFORE the MP block (T3). Normal day end: `host.announce_day(date)` (clears cache, resets ready set, CONTINUE_DAY) -> `notify_checkpoint` if `checkpoint_manager` (never set in native) -> `broadcast_state_async(label, pre)`.
- After `_simulate_day_impl` returns, `simulate_day:4368-4510` keeps mutating (draft class deal, pipeline tick, invariant gate, autosave) while the snapshot worker may be serializing (T14).

### 2.8 Inbox one-shot claims (remote-club decisions)
The host's `user_team` is the host's club, so SP inbox helpers would touch the wrong inbox. MP helpers scope to the acting club's canonical `team.inbox.messages`:
- `_mp_find_inbox_msg:1453` by `message.id`.
- `_mp_claim_inbox_single:1579`: message must exist, type match, not `action_done`; sets `action_done=True` on it and every duplicate (`_mp_inbox_copies:1567`, keyed by `self._inbox_identity`). Used by arbitration.
- `_mp_claim_inbox_card:1599`: multi-card messages (`action_data[items_key]`, default `cards`/`player_id`); records `action_data["decided"][key]=value` before the effect, marks done when all cards decided, mirrors to copies. Used by buyout (`buyout_window`), rfa_qualify (`rfa_qualifying`), staff_renew (`staff_renewal`, `offers`/`staff_id`).
- `_mp_inbox_decision_spent:1652`: refuse a spent named copy without claiming (offer-sheet match/trade-alt, where a cap-refused match must stay open).
- Presser/team talk claim inline (`presser_answered` list / `talk_chosen`).
- Claims are persisted (inbox rides saves) and are the only replay protection: the protocol itself never dedupes.

### 2.9 Trades and clause flows
- Client -> `propose_trade` -> `_mp_propose_trade:77` builds `proposal {proposer_team_id, partner_team_id, manager, players_out/in, picks_out/in, retention, pick_protection}`. Proposer's own NTC/NMC players (`te.trade_vetoes`) -> `_mp_begin_waiver_flow:193` stores `_mp_pending_ntc[waiver_id]={kind:"trade", proposal, vetoes, veto_idx, team_id, partner_id}` and `_mp_send_next_waiver:2866` sends NTC_WAIVER_REQUEST per veto. Answers -> `_mp_resolve_ntc_answer:2576`: cancel drops; remove strips the player; ask rolls `te.will_waive_ntc` and stamps `contract.ntc_waiver_for`. After the last veto -> `_mp_route_trade_offer`.
- `_mp_route_trade_offer:226` re-resolves assets, then: partner has a live peer -> human-to-human (`_mp_pending_offers[offer_id]`, `send_trade_offer`, returns `(True, "Offer sent", False)`); partner `is_user_team` -> `_mp_offer_to_host:3774` (popup_system messagebox, T2); else AI: partner clause players roll `will_waive_ntc`, then `te.ai_consider_trade(...)` and `_mp_execute_mp_trade:1161` on accept. A human club whose GM is offline takes the AI branch (prior #2).
- Partner answer -> `_mp_resolve_trade_response:2660`: pop offer, reject clears waivers; accept re-resolves partner players, auto-rolls the partner's clause players, `_mp_execute_mp_trade` -> freeze check, `te.execute_trade` (validates ownership again), chat line. No state broadcast follows (T12).
- NMC consent for demote/expose: `_mp_begin_consent_flow:642` (`kind` demote/expose), answered in `_mp_resolve_demote_answer:2460` / `_mp_resolve_expose_answer:2518`.
- `net_host._authorize_responder:1350` guarantees only the peer (session + team) a prompt was sent to can answer; registration is consumed by the first valid answer.

### 2.10 Async league, spectator, acting host, fog
- Async: host enables in `AsyncMpScreen` -> `get_or_create_session` (`AsyncHostSession`, state in `league.revolutionary_state["async_mp"]`). Clients `send_async_submit(kind, payload)` (lines/trade/waiver_claim/trade_accept/trade_reject/withdraw). Host `_on_async_submit` verifies the envelope, stamps team from the peer -> event `async_submit` -> (only if the async screen installed its wrapper) `session.submit` -> `send_async_ack`. Host resolves with `session.resolve(force=True)` -> `apply_resolution` moves players by hand -> `finish_round` -> `broadcast_async_digest`. `canonical_provider` counts a club as human only while its GM is connected.
- Spectator: `game_manager.py:11315-11342` publishes one signed batch per recorded game; client dedupes by `feed_seq`, gap -> `request_state` (`_mp_on_spectator_event:382`).
- Acting host: `broadcast_handoff` sends every peer a signed metadata bundle; the designated successor (sorted claimed team ids, host excluded) gets hashed reservations + ready teams + extra. Client persists it. `MultiplayerHost.from_handoff`, `load_handoff`, `discover_and_reconnect`, `watch_for_acting_host` have no production caller. The live promote path is: client "disconnected" -> `mp_client=None` -> `_mp_show_promote_card` -> MP screen dialog -> `GameManager._mp_promote_to_host:2371` (loads `saves/checkpoints/client_last_sync.hm`) -> `_ui_notify("mp_promote_to_host")` -> `MultiplayerScreen._promote_to_host:1110` builds a brand-new `MultiplayerHost` (new lineage, epoch 1, new pairing code).
- Fog redaction: off by rule (CLAUDE.md: stays off until Caleb or Chris rules). With it off every client receives full truth.

### 2.11 Client-side routing (how screens must call it)
On a client (`mp_client` set, `mp_host` None), any mutation of local game objects is wiped by the next `STATE_SYNC`. Screens must route intent instead:
- Screens: `BaseScreen._mp_route(action, params, team=None)` (base.py:2233). Returns False on host/SP (mutate locally), True when sent; raises on send failure (show the error, do not fall back). Fills `team_id` from `user_team`.
- Engine code (no Qt): `mp_routes._mp_route(app, action, params, on_sent=None)`: returns True when routed or when the send failed (consumed); spectators get a message and True. Pattern used by `GameManager` inbox decisions:
  ```python
  if self._mp_client_mode():
      from mp_routes import _mp_route as _route
      if _route(self, "rfa_qualify", {"message_id": ..., "player_id": ..., "qualify": q}):
          return True
  ```
- Do not test with `client.connected()` / `host.running()`: both are properties (T6).

## 3. Sequences

**A. Join and claim**
1. Host: MP screen Host -> `HostDialog` -> `MultiplayerHost(_state_provider, host_name, port, get_teams)`; `start()` binds port (rebind up to +20), spawns accept/heartbeat/discovery; seed reservations from `team.mp_gm_token`; `host_team_id = user_team.team_name`; `game.mp_host = host`; pairing code shown.
2. Client: Join -> `JoinDialog` (name, IP, code, port) -> `MultiplayerClient(name, join_secret=code)` -> `connect(ip, port)`.
3. Client sends HELLO(nonce, client_proof, build identity, no token).
4. Host peer thread `_on_hello`: version, build pin, snapshot format, epoch, proof; rename duplicates; WELCOME(host_proof, teams, teams_taken, lineage) + LOBBY_STATE; targeted snapshot if game started; event `manager_joined`; HOST_HANDOFF to all.
5. Client `connect()` verifies epoch, host proof, build pin; sends REJOIN_TOKEN(machine token); returns WELCOME; MP screen shows claim box and fills the team combo from WELCOME `teams` + live `client.managers`.
6. Host `_restore_rejoin`: token unknown -> nothing.
7. Client picks a club -> `claim_team(team_id)` -> CLAIM_TEAM.
8. Host `_on_claim_team`: validate, `peer.team_id`, `_rejoin[token]=team`, TEAM_CLAIMED + LOBBY_STATE to all, events `team_claimed`, `advance_changed`, handoff refresh.
9. Host UI pump: `team_claimed` -> `team.is_human_managed=True`, `mp_gm_token/name` stamped; `advance_changed` -> gate broadcast ADVANCE_STATUS.
10. Client recv: TEAM_CLAIMED with its own name -> `client.team_id` set.
11. Host clicks Start -> `host.start_game()`: `_game_started=True`, START_GAME, handoff, `broadcast_state_async("Game started")`.
12. Client: STATE_SYNC -> decoder -> `state_sync` event -> `_apply_multiplayer_snapshot` -> restore, `user_team = claimed club`.

**B. A client action** (e.g. `call_up`)
1. Client UI: `GameManager.call_up_to_nhl(player)` -> `_mp_client_mode()` -> `mp_routes._mp_route(self, "call_up", {"player_id": ...})` -> `client.send_action` (seq N stored in `_pending_actions`).
2. Host peer thread `_on_action`: rate, team, supported, own team -> event `action`.
3. Host UI pump `_handle_host_event("action")`: busy -> defer; else `_apply_multiplayer_action` -> `_apply_management_action` -> `_mp_call_up(params, team, manager)` -> mutates canonical team.
4. `resolve_action(client_id, N, ok, detail)`: ACK (`action_seq=N`) + `broadcast_state_async("After action (Recalled X.)")`; or REJECT with the reason.
5. Snapshot worker serializes, STATE_SYNC to all + handoff; `snapshot_done` -> deferred actions replayed, pending gate re-run.
6. Client: `action_ack` toast; `state_sync` -> restore; UI refresh shows the recall.

**C. A day advance**
1. Each client clicks Ready -> READY -> `mark_ready` -> `advance_changed`.
2. Host clicks Ready -> `game._mp_host_ready=True` -> `_mp_evaluate_advance_gate`.
3. Gate: not busy -> ADVANCE_STATUS broadcast; `all_ready` -> `_mp_fire_authorized_advance`.
4. `simulate_day()` on the UI thread with `_mp_advance_authorized=True`; `_simulate_day_impl` passes the MP gate and blockers, sims the day.
5. End of the try block: `announce_day(date)` (cache cleared, `_ready` cleared, CONTINUE_DAY), `broadcast_state_async("Day <date>")`.
6. `simulate_day` tail (pipeline tick, autosave...) runs while the worker may be serializing.
7. `_mp_fire_authorized_advance` finally: host vote cleared, cycle reset if the date moved, ADVANCE_STATUS(host_ready False).
8. Clients: `day_advanced` (`_mp_client_ready=False`, toast), `advance_status`, then `state_sync` -> restore.
9. Host and client ready buttons are not unchecked by any of this (T13).

**D. A trade between two humans** (designed path; the native Trades screen never reaches it, T6)
1. GM A (client) sends ACTION `propose_trade {partner_team_id: B, offer: {players_out, players_in, picks_out, picks_in, retention, pick_protection}}`.
2. Host `_mp_propose_trade`: validation; A's clause players -> NTC_WAIVER_REQUEST to A, one per veto; each NTC_WAIVER_ANSWER -> `_mp_resolve_ntc_answer`.
3. `_mp_route_trade_offer`: B has a live peer -> `_mp_pending_offers[oid]=proposal`; `send_trade_offer(B_session, oid, A, manager, serialized)` registers B as responder; A gets ACK "Offer sent" with no state broadcast.
4. Client B: TRADE_OFFER -> `trade_offer` -> `_mp_show_trade_offer` -> `_ui_notify("mp_trade_offer")` -> MP screen `_show_trade_offer_dialog` (Yes/No; `str(offer)` text) -> `game._mp_answer_trade_offer(oid, decision)` -> TRADE_RESPONSE.
5. Host `_authorize_responder` (session and team must match) -> event `trade_response` -> `_mp_resolve_trade_response`.
6. Accept: B's clause players auto-roll `will_waive_ntc`; `_mp_execute_mp_trade` -> `te.execute_trade`; chat "TRADE: ... Done deal." Reject: waivers cleared, chat line.
7. No STATE_SYNC is sent; clients see the moved players after the next action ACK or day advance.

**E. A disconnect and rejoin**
1. Client B's link drops. Host: recv EOF/error -> `_drop_peer` (or heartbeat after 45 s of silence) -> event `manager_left {team_id}`, ready vote removed, `advance_changed`, lobby broadcast, handoff refresh. `_rejoin[token]` kept.
2. Host UI: `manager_left` -> `team.is_human_managed=False`; B's pending NTC flows and offers dropped. Gate no longer waits for B; days can advance.
3. Client B: recv loop ends -> `disconnected` event -> `GameManager._handle_client_event` sets `mp_client=None` -> `_mp_show_promote_card` -> MP screen asks "Promote this client to host?". If the host vanished without a FIN the client may never notice (T15).
4. B answers No, clicks Disconnect, then Join again (new `MultiplayerClient`, same machine token).
5. Handshake as in A.3-A.5; REJOIN_TOKEN -> `_restore_rejoin`: token maps to B's club, the club is not held -> `peer.team_id` restored, TEAM_CLAIMED + LOBBY_STATE, events `team_claimed {rejoin: True, gm_token}`, `advance_changed`.
6. Host UI: `is_human_managed=True` again, token restamped. If the game started, the HELLO already queued a targeted snapshot, so B restores current state.
7. If B answered Yes in step 3: the client loads the fallback and becomes a new host with a new code and lineage; nobody else can find it (T10).

## 4. State

| Object.field | Defined | Written by | Saved? |
|---|---|---|---|
| `GameManager.mp_host`, `mp_client` | game_manager.py:261-262 | MP screen `_on_host/_on_join/_teardown_session`; `mp_client=None` on disconnect (12859) | no |
| `_mp_deferred_actions`, `_mp_gate_pending`, `_mp_advance_authorized`, `_mp_host_ready`, `_mp_client_ready`, `_mp_spectator`, `_mp_last_host_port` | 264-272 | handlers above | no |
| `_mp_pending_ntc {waiver_id: pend}`, `_mp_pending_offers {offer_id: proposal}` | 265-266 | trade/consent flows | no (lost on host restart) |
| `_mp_draft_clock`, `_mp_fantasy_clock`, `_mp_fantasy_dm`, `_mp_fantasy_view`, `_mp_draft_answer`, `_mp_fantasy_answer` | 275 (fantasy clock only) | legacy Tk only | no |
| `_mp_press_counts {(team, day): [n, morale, fan]}` | set lazily (2175) | press budget | no |
| `_mp_swapped_user_team = None` | 273 | never | shadows the mixin method (T1) |
| `Team.is_human_managed` | game_classes.py:4844 | `team_claimed`/`manager_left` handlers | yes (`_serialize_team:2215`, restore 5031) |
| `Team.mp_gm_token`, `mp_gm_name` | game_classes.py:4851-4852 | `team_claimed` | yes; token blanked in client-bound saves (2354-2356), restore 5248 |
| `Team.owner_meeting_cooldown_until` | exploit_rulings_pd21.py:261 | owner_meeting | yes (team dict) |
| `Player.mp_claim_teams`, `on_waivers`, `waiver_days`, `waiver_placed_by_human`, `last_practice_game_date`, `buyout_ban_*` | ad hoc | MP handlers | yes (generic `__dict__` in `_serialize_player:2388`) |
| Inbox `action_done`, `action_data["decided"/"talk_chosen"/"presser_answered"]` | EmailMessage | claim helpers | yes |
| `league.revolutionary_state["async_mp"]` | revolutionary_systems.py:400-410 | async screen `persist_session` | yes, and rides every STATE_SYNC to every client |
| `MultiplayerHost._peers, _ready, _rejoin, _rejoin_hashed, _rejoin_names, _trade_responders, _ntc_responders, _snapshot_*` | net_host.py:245-300 | host threads | no (reservations re-seeded from team tokens) |
| Client `team_id, session_id, managers, lineage_id, host_epoch, successor_order, handoff_bundle, _pending_actions` | net_client.py:163-212 | recv thread | no |
| Files: `~/.puck-dynasty/mp_client_token` (machine GM token, also host identity); `saves/checkpoints/client_last_sync.hm` and `client_handoff.pdss` (cwd-relative) | net_client.py:90, 82; acting_host.py:74 | client | local files |

## 5. Extension points

**Recipe: add a new MP action `foo_bar`** (model: PR #51 commit b3e8b11a, `media_fine_answer`)
1. `multiplayer/protocol.py` `SUPPORTED_ACTIONS` (219-293): add `"foo_bar",  # params: {team_id, ...}`. Both client `send_action` and host `_on_action` refuse unknown names.
2. `game_manager_mp.py`: add `def _mp_foo_bar(self, params, team, manager):` returning `(ok, detail)` or `(ok, detail, broadcast)`. Rules: resolve every id against `team` (`_mp_team_player`, `_mp_team_pick`, `_mp_find_inbox_msg`); never trust a player id in params when a canonical message names it; if it answers an inbox decision, claim first (`_mp_claim_inbox_single` / `_mp_claim_inbox_card`) and return False if the claim fails; validate everything before the first mutation; use `team`, never `self.user_team` (host's club); if reusing SP code that reads `app.user_team`, do it in a way that works on a real `GameManager` (see T1); no bare `except: pass` (`tests/test_item10_delete_debt.py`); no `popup_system`/Tk dialogs.
3. `game_manager.py` `_apply_management_action` map (12574-12609): `"foo_bar": self._mp_foo_bar,`.
4. `game_manager.py` `_apply_multiplayer_action` gate tuple (12714-12743): add `"foo_bar"`. Missing this step gives "unsupported action" even with steps 1-3 done (this happened to 11 verbs before, see the comments there).
5. Client route at the source of the action: in a screen `if self._mp_route("foo_bar", {...}): return`; in engine code `if self._mp_client_mode(): from mp_routes import _mp_route; if _mp_route(self, "foo_bar", {...}): return ...`. Without this the client mutates its snapshot.
6. If the decision appears in more than one club's inbox, make sure only the acting club's copy is actionable (PR #51 added `headlines.deliver(actionable_for=...)`).
7. Test: drive the handler on a host whose `user_team` is NOT the acting club, with replay, duplicate copy, forged message_id and wrong club; assert state. Build the host with `GameManager()` or at least set `g._mp_swapped_user_team = None` to match production (the `object.__new__` fixture in `test_mp_inbox_oneshot_guards.py` hides T1). Check `sorted(SUPPORTED_ACTIONS) - routed` stays `{trade_response, ntc_waiver_answer}`.
8. `game_manager.py` is a shared file: claim it in LANES.md; one open PR at a time.

**New wire message type**: constant + `ALL_TYPES` + constructor in protocol.py; host branch in `net_host._dispatch:1510` (after the handshake gate; push an event, do not touch game objects); client branch in `net_client._dispatch:740` pushing an event; game handling in `_handle_host_event` / `_handle_client_event`; UI via `_ui_notify("mp_<kind>", payload)` handled in `MultiplayerScreen._on_mp_notify:991` and `MainWindow._notify_mp_<kind>` (main_window.py:7658-7690). Advertise a capability if old peers must be detected.

**New host event kind**: put it on `self.events` in net_host; add a branch to `GameManager._handle_host_event`. Unhandled kinds are silently dropped (T16).

**New client-facing UI prompt**: see `_mp_show_trade_offer:3368` -> `_ui_notify("mp_trade_offer")` -> `_show_trade_offer_dialog:1028` -> callback `_mp_answer_trade_offer:3376`.

## 6. Invariants and rules
- Host is the only writer of truth; clients send intent only; network threads never touch game objects.
- AI systems must skip every human club (`game_classes.is_human_managed`: `is_user_team` or `is_human_managed`, not `_bulk_ai_run`). Guards: `tests/test_mp_human_compliance_guard.py`, `test_mp_human_compliance_exemption.py`, `test_mp_human_trade_market_guard.py`.
- Every remote decision executes exactly once; forged/spent/duplicate mutates nothing (gate G20). Guard: `tests/test_mp_inbox_oneshot_guards.py` (arbitration, RFA, offer sheets, staff, buyout Keep/Buy, press, team talk, AI offer).
- Exploit guards: `tests/test_exploit_lane1_fixes.py` (signing at ask is a bid, extension gates, release under contract blocked, buyout windows, `test_mp_propose_duplicate_rejected`, `test_mp_offer_sheet_real_rfa_and_term_gate`, press bounds, practice once per day, `test_claim_switch_locked_mid_game`, `test_claim_switch_allowed_in_lobby`).
- Build pin: `tests/test_pd29_pd30_provenance_bundle.py` (matrix, host rejects mismatch/old, client rejects mismatched WELCOME before sending the rejoin token).
- No unsigned or pickle snapshot from the network; tokens and RNG never leave the host: `qa_mp_snapshot_trust.py`, `snapshot.strip_mp_tokens` fail-closed, `save_load_system._assert_serialized_counts:1245`.
- Fog redact stays off (CLAUDE.md). Tests `test_pd25_fog_redact.py`, `test_pd25_fog_derived.py` cover the prototype.
- Lobby rows carry ready: `tests/test_p789_mp_lobby.py::test_host_lobby_rows_carry_ready`, `test_claim_combo_reads_live_taken_state`.
- Lane D owns `multiplayer/`, `game_manager_mp.py`, `mp_routes.py`, `async_mp_league.py`, `buyout_window.py`, parts of `headlines.py`/`media_engine.py`, `tests/test_c_*.py`. The MP screen, trades/waivers screens and `game_manager.py` belong to others or are shared.
- `mp_adversarial/` is not run by CI and its transport suite is stale (prior #26).

## 7. Known traps
New = found while writing this chapter (checked in code or by running it). "prior #n" = `/mnt/project-files/puck-dynasty/review/contracts_mp.md`, re-checked.

- **T1 (New, Critical)** `GameManager.__init__` sets `self._mp_swapped_user_team = None` (game_manager.py:273), which shadows the context-manager method `MultiplayerMixin._mp_swapped_user_team` (game_manager_mp.py:3906). On a real GameManager, `with self._mp_swapped_user_team(team):` raises `TypeError: 'NoneType' object is not callable` (confirmed). Affected: `rfa_qualify` (2810), `arbitration_walkaway` (602), `offer_sheet_match` (1920), `offer_sheet_trade_alt` (1949). `rfa_qualify` and `arbitration_walkaway` claim the inbox message first, so the decision is spent with no effect; arbitration "accept" has already written `contract.salary/years_remaining` (592-597) before the crash. `_apply_management_action` turns it into a reject toast. The one-shot test builds its host with `object.__new__(GameManager)` and never sees it. Fix: delete line 273.
- **T2 (New, High)** `_mp_offer_to_host:3774` asks the host with `popup_system.messagebox`. No popup manager is registered in the native UI, so it falls back to `import tkinter.messagebox`; tkinter is excluded from the native bundle (`puck_dynasty_native.spec:543`). The exception is caught and `accept=False`: every client trade offer to the host's club is auto-rejected ("You rejected the offer."). In a source run with Tk installed a raw Tk dialog would appear outside Qt.
- **T3 (New, High)** Playoff days never sync: `_simulate_day_impl` returns at 4597-4600 (`_simulate_playoff_day`) before the MP block at 5224. No `announce_day`, no CONTINUE_DAY, no STATE_SYNC for any playoff day; clients only refresh when some action is ACKed.
- **T4 (New, High)** `_mp_offer_sheet:1789` lets `rfa_system.ai_match_decision(original_team, ...)` (rfa_system.py:2219) match or decline on behalf of the player's club with no human check. A client can offer-sheet another human's (or the host's) RFA and the AI decides for that human; on decline the player moves immediately.
- **T5 (prior #5, High)** Client adopts a TEAM_CLAIMED by name (net_client.py:807-811) while the host renames duplicates. Re-confirmed: two clients named "Player", the first claims A, and both end up with `team_id == "A"`.
- **T6 (New, Critical)** `MultiplayerClient.connected` and `MultiplayerHost.running` are properties. `trades.py:2141/2143/2311` and `waivers.py:239` call `client.connected()` / `host.running()` inside `safe_call(..., False)`, so the TypeError makes them False. Results: `TradesScreen._mp_active()` is always False, so every proposal (host or client, human partner or not) goes through `_ai_propose` (SP negotiation): on a client it runs on the local snapshot and is wiped; on the host a human partner is answered by the AI brain. `waivers._is_mp_client` is always False, so a client's waiver claim sets the local flag and is lost. Fix: drop the parentheses.
- **T7 (New, High)** Most client screens never route. Only these reach the host from native: propose_trade (dead, T6), claim_waivers (dead, T6), call_up (`GameManager.call_up_to_nhl`), extend_contract (`accept_contract_counter`), the six inbox decisions in `GameManager` (3370-3590), morale + rivalry verbs (`morale.py`), set_offseason_program, set_season_goal. Lines, tactics, captaincy, trade block, FA signing, offer sheets, answering AI trade offers, release, demote, waivers placement, staff, scouting, practice, team talk, press, return to junior, emergency fill, owner meeting, request_save: no native caller sends them, so those screens edit the client's snapshot and the next sync wipes it. `morale.py` also falls back to a local mutation when the send fails.
- **T8 (prior #3, Critical)** `manager_left` sets `is_human_managed=False` on every disconnect (game_manager.py:12933-12937) while the reservation survives; the gate stops waiting. `headlines.human_teams` (headlines.py:1009) and `async_mp.canonical_provider` also count only connected GMs.
- **T9 (prior #7, High)** `setup.py` MP tab does not work: the join side builds `MultiplayerClient(name)` with no code (1958), so `connect` always refuses; `game.mp_host` is never set; host events are never drained; the lobby reads `m.get("team")` (1996) instead of `team_id`; the client disconnects right after its first snapshot (`_stop_mp` at 2081). Use the Multiplayer screen.
- **T10 (prior #8/#19, High)** Promotion builds a fresh host (multiplayer.py:1136-1165): new lineage, epoch 1, new pairing code not shown to anyone, reservations seeded from a fallback with tokens stripped, and `host_team_id`/`user_team` = the old host's club (the fallback's `user_team`). `from_handoff`, `load_handoff`, `discover_and_reconnect`, `watch_for_acting_host` are unused.
- **T11 (New, High)** No native code sends DRAFT_CLOCK or FANTASY_DRAFT_CLOCK (`send_draft_clock`/`send_fantasy_draft_clock` callers are only in `archive/legacy_tk_2026-12-29/main.py`; `fantasy_draft_view.py` is the Tk view and unreachable). `_mp_draft_clock`/`_mp_fantasy_clock` are never set, so `draft_pick`/`fantasy_draft_pick` always reject, and the native entry draft keys on `app.user_team` only (draft_night.py), so remote human clubs are drafted by the AI.
- **T12 (New, Medium)** `trade_response` and `ntc_waiver_answer` host events mutate state (`_mp_execute_mp_trade`, demotion, waiver exposure, AI-accepted trades after the last veto) but nothing broadcasts afterwards (game_manager.py:12903-12906). Call `self.mp_host.broadcast_state_async(...)` after a successful resolution.
- **T13 (New, Medium)** Ready UX: the host's Continue/Next Day in MP calls `_mp_toggle_host_ready` (game_manager_mp.py:69), which only notifies `mp_host_ready_toggle`; `MainWindow._notify_mp_host_ready_toggle` refreshes views. No vote is cast, nothing tells the host. The MP screen ready button is never unchecked after an advance (only `_teardown_session` resets it), so the next click sends "not ready". Clients never store ADVANCE_STATUS (`_poll:979` reads `client.advance_status`, which nothing sets), so the client ready label is always blank. `_mp_refresh_continue_ui` is a notify that the MP screen ignores (`mp_refresh: pass`).
- **T14 (prior #14 + New detail, Medium)** Snapshot-busy is honoured only by client actions and the gate. Besides host UI edits, `simulate_day` itself keeps mutating after requesting the broadcast: `_deal_due_draft_class`, `pipeline_advance_day`, invariant gate, autosave (game_manager.py:4368-4510). Clients can get a torn snapshot or miss the daily pipeline tick until the next sync.
- **T15 (New, Medium)** The client has no liveness timeout: `_recv_loop` treats recv timeouts as idle forever and the client never pings. A host that disappears without a FIN/RST (power cut, VPN drop) leaves the client "connected" with no `disconnected` event and no promote card.
- **T16 (New, Medium)** `_handle_host_event` has no branch for `error`, `security_warning` or `async_submit`. Snapshot failures ("state snapshot failed: ...") and auth/build rejections on the host are silently dropped, and async submissions are dropped unless the Async League screen has been opened (its wrapper is installed in `AsyncMpScreen._install_handlers`).
- **T17 (prior #11, Medium)** Deferred actions replay before the pending gate (12888-12898); each OK replay starts a snapshot, so the gate re-defers and the remaining deferred actions re-queue one per snapshot cycle. A steady action stream can starve the day advance.
- **T18 (prior #2/#9, Critical)** Offers to a human club whose GM is offline go to `ai_consider_trade` (game_manager_mp.py:256-344).
- **T19 (New, Medium)** Fantasy-draft start skips `host.start_game()`: in `_on_start:785-807` the "Yes" branch (798-800) returns after `_start_mp_fantasy_draft`, so `_game_started` stays False (no START_GAME, no initial sync, no mid-game claim lock, late joiners get no snapshot).
- **T20 (New, Low)** Client-side `is_user_team`: each restore sets `is_user_team=True` on the HOST's club object in the client's league; only `GameManager.user_team` is re-pointed. Code that finds "my club" by `is_user_team` on a client gets the host's club.
- **T21 (New, Low)** A disconnected client (`mp_client=None`, 12859) is treated as single-player: Continue sims days locally on the stale snapshot with a blank RNG seed.
- **T22 (New, Low)** `_mp_set_lines` resolves ids over roster, AHL roster and prospects (`_mp_team_player:363`), so AHL players and prospects can be dressed in the NHL lineup; a non-list unit value is iterated character by character (3087).
- **T23 (New, Low)** `_mp_hire_staff` rolls acceptance per request with no memory (1740-1760): a client can re-send until the staffer accepts (bounded only by the action token bucket).
- **T24 (New, Low)** `request_save` lets any client trigger `save_game()` on the host at will (2443).
- **T25 (New, Low)** Host rulings panel (`multiplayer.py:291-314`, `_on_ruling:1213`) is shown to clients and writes `host_rulings` into the client's snapshot.
- **T26 (New, Low)** `mp_routes` shows spectator/send-failure messages through `popup_system.messagebox`, which needs tkinter: in the bundle both messages are silent (`mp_routes.py:63-86`). Its outer `except` returns False (prior #40).
- **T27 (prior #13/#20/#21, Medium)** Fog off: every client gets other clubs' inboxes, exact ratings and the async inbox via `revolutionary_state["async_mp"]`. `refresh_caretakers` marks every AI club a caretaker; host approval speaks for caretaker partners, including absent humans (async_mp_league.py:575-583, 874-882). `apply_resolution` (async_mp.py:123) moves players by list edits, skipping `execute_trade`, cap, retention, clauses and picks.
- **T28 (prior #6, High)** `previous_team_id` on a lobby switch is never read, so the old club stays `is_human_managed=True` and saves that way.
- **T29 (prior #42, Low)** `_mp_host_ready` is a method in the mixin and a bool attribute on the instance; code that reads it on a bare mixin passes a truthy bound method as "host ready".
- **T30 (prior #4/#17, design)** Pairing proofs use a client-chosen nonce (replayable HELLO); one shared code signs everything, so any member can forge host-signed data. Trusted-LAN only.
- Other prior items still true and relevant: #12 async retry ids cleared per round; #15 quick reconnect blocked by a stale peer; #22 reconnect with a fresh identity to hold several clubs; #28 `_threads` never pruned; #29 status shows `cfg["port"]`, not the rebound port; #33 remote UFA bids filed `is_user=False`; #37 duplicate entries and mangled comments in `SUPPORTED_ACTIONS` (set_practice/request_save lines 260-264); #41 draft clock_id optional; #46 one `FogRedactError` aborts a fog broadcast for all peers; #50 legacy provider path serializes twice.

## 8. Where to look for X
- Add or rename an action: protocol.py:219, game_manager.py:12574 (map) and 12714 (gate), game_manager_mp.py handler, client route.
- Why an action was rejected: net_host.py:1973-2011 (transport), game_manager.py:12692 (unknown team/unsupported), the handler's return strings.
- Handshake refused: net_host.py:1654-1808 (host), net_client.py:316-387 (client), protocol.py:487 (build pin).
- Pairing code generation/display: net_host.py:194-200, multiplayer.py:648-661.
- Claim/lobby rules: net_host.py:1892-1971; game-side flags game_manager.py:12907-12931.
- Leave/rejoin: net_host.py:2103-2157, 1810-1873; game_manager.py:12933-12955; client token net_client.py:90.
- Ready gate: net_host.py:1079-1152, game_manager_mp.py:1136-1159 and 1464-1508, MP screen 769-783.
- Day-advance MP gate: game_manager.py:4515-4527; end-of-day broadcast 5224-5237; deadline tick game_manager_mp.py:176.
- Snapshot production/threading: net_host.py:744-1052; provider multiplayer.py:599-603; save_load_system.py:1219-1243.
- Snapshot format/trust/strip: snapshot.py:616, 766, 931, 998; allowlist 119-144.
- Client decode/fallback: net_client.py:1035-1126; restore game_manager.py:12758-12812.
- Trade routing: game_manager_mp.py:77 (propose), 226 (route), 1161 (execute), 2660 (response), 3774 (to host), 3872 (wire shape).
- NTC/NMC prompts: game_manager_mp.py:193, 642, 2460, 2518, 2576, 2866; responder auth net_host.py:1350.
- Inbox one-shot helpers: game_manager_mp.py:1547-1665.
- Client UI dialogs for MP prompts: multiplayer.py:991-1108.
- Event pump: multiplayer.py:884-911 (and async_mp.py:317-329).
- Async league: async_bridge.py:172-490, async_mp_league.py:586 (resolve), async_mp.py:55-190.
- Spectator publish: game_manager.py:11315-11342; client render game_manager_mp.py:382.
- Acting host/handoff: net_host.py:548-682, acting_host.py, net_client.py:389-487 and 963-1013; live promote game_manager_mp.py:2371, multiplayer.py:1110.
- Fog prototype: fog_redact.py:430; flag net_host.py:205-212.
- Human-managed predicate: game_classes.py:4794.
- Setup wizard MP tab (broken): setup.py:1750-2103.
