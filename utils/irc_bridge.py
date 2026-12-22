"""
IRC Bridge — connects Luna to IRC.
Multi-channel: maps any Discord channel ↔ any IRC channel, N pairs.
Runs in a background thread.  Messages flow both ways:
  IRC → Discord  and  Discord → IRC

Discord commands (~prefix) are suppressed from IRC relay.
"""

from utils.leak_guard import line_leak, talk_block
from utils.mood import Mood
from utils.nickrules import is_minor
import asyncio
import unicodedata
import os
import pathlib
import random
import json
import re
from fnmatch import fnmatch
import socket
import ssl
import threading
import time
from collections import deque
from typing import Dict, List, Optional, Set, Tuple

import config
from utils.relay_state import (
    RELAY_TO_DISCORD,
    RELAY_TO_STARALIGN,
    relay_state,
)
from utils.staralign_relay import relay_to_staralign
from utils.host import Host
from utils.autovoice import AutoVoice, make_clip, post_bytes, tidy as tidy_voice
from utils.serenade import Serenade
from utils.disrupters import DisrupterWatch
from utils.identity import IdentityIndex
from utils.style import style as style_line, plain as plain_text

_RECONNECT_DELAY_MIN = 15    # initial reconnect delay (seconds)
_RECONNECT_DELAY_MAX = 120   # cap for exponential backoff
# When the server will not even let us finish connecting, the address is the
# problem and no amount of retrying changes it. Wait a long time instead.
# Once we conclude the address is refused we no longer WAIT it out (the address
# cannot recover for this runner) — we retry a few times quickly to be sure, then
# EXIT so a fresh runner is drawn. So the "refused" delay is short now, not 30
# minutes; the old long backoff just kept the bot absent for the whole job.
_REFUSED_RETRY = 20                  # seconds between confirming retries before we give up
_REFUSALS_BEFORE_SLOWDOWN = 3        # a couple of flukes are not a block
# After this many consecutive refusals AT THE DOOR, give up on this IP and EXIT,
# so the GitHub job ends and the next scheduled run draws a FRESH runner with a
# fresh address. Sitting here backing off cannot fix an IP block — the address
# is fixed for the life of the runner — so a bot that only backs off stays
# absent from the room for the whole job (up to 6 hours) while looking healthy.
# Dracula already exits on refusal; Luna did not, and that is why she vanished
# after today's restarts landed on blocked addresses.
_REFUSALS_BEFORE_EXIT = 5


def _refused_at_the_door(exc) -> bool:
    """Does this failure mean the SERVER would not have us, rather than a glitch?

    The observed shape is an immediate TLS EOF: the handshake is closed rather
    than answered. Connection refused and timeouts count too — all of them mean
    nothing we send next will be read.
    """
    text = f"{type(exc).__name__}: {exc}".lower()
    return any(
        sign in text
        for sign in (
            "closed (eof)", "eof occurred", "connection refused", "connection reset",
            "timed out", "unreachable", "z-lined", "k-lined", "g-lined", "banned",
        )
    )
_SOCKET_TIMEOUT      = 30    # detect dead connections fast
_SEND_DELAY          = 0.5   # seconds between outbound IRC messages (rate-limit)

# Reasons a server gives for cutting us off that mean WE sent too much. RecvQ is
# its buffer of what we have already written to it, so an immediate reconnect is
# the same burst arriving at the same queue.
_FLOOD_COMPLAINT     = re.compile(r"recvq|sendq|excess\s*flood|flooding|too\s*fast|throttl", re.I)
_FLOOD_MAX_WAIT      = 300.0  # seconds; past this the bot has been offline longer than useful

_NICK_RECLAIM_SECS = 60      # how often to check we still hold our own nick
_MEMORY_COOLDOWN = 8         # seconds between one person's history commands
_AWAY_NOTE = ("Vikram runs this room and is not here right now; the person is talking about him. "
              "Answer them like his old friend would: he is away for now, and keep them company — "
              "chat, ask them something. Never say when he will be back unless you know.")
_RECENT_LINES = 25           # live tail kept per room for grounding the AI
# Phase 3: per-user memory of what people have said in #batcave recently,
# used to inject "you remember X said Y" into AI replies. Smaller than the
# live tail per room, longer-lived.
_MEMORY_MAX_PER_USER = max(1, int(os.getenv("MEMORY_MAX_PER_USER") or 10))
# No floor: a test sets 2s, production sets days; both are the operator's call.
_MEMORY_TTL_SEC = max(1, int(int(os.getenv("MEMORY_TTL_MS") or (7 * 24 * 60 * 60 * 1000)) / 1000))
_MEMORY_MIN_LEN = max(1, int(os.getenv("MEMORY_MIN_LEN") or 15))
# Phase 2: inter-bot teamwork via #batcave-trust. Heartbeat interval and the
# silence threshold after which the partner is treated as down.
_TRUST_HB_SEC = max(60, int(int(os.getenv("TRUST_HB_MS") or 180000) / 1000))
_PARTNER_SILENT_SEC = max(_TRUST_HB_SEC * 2, 6 * 60)
# Following the community's rooms. Luna leaves a room herself once it has been
# quiet this long — but she does NOT rejoin on a timer, because join/part
# cycling is the exact abuse signature this network kills bots for. Coming back
# is event-driven: an INVITE, or an op's .follow. Auto-leave is safe; auto-
# rejoin-on-a-clock is not, and that tension is the owner's own #1 priority
# ("i dont wanna be banned cause of fast nick changes").
_FOLLOW_IDLE = max(10, int(os.getenv("FOLLOW_IDLE_MIN", "45"))) * 60

# Dracula keeps the trust list in ChanServ FLAGS on its own channel, and that is
# the ONLY place it lives. Luna had a separate list in a secret, read once at
# startup — so ",trust add hazel" meant nothing to her, and seconds later she
# kicked hazel out of the room. Two lists for one idea is how that happens; this
# reads the same one Dracula writes.
TRUST_CHANNEL = os.getenv("IRC_TRUST_CHANNEL", "#batcave-trust")

# How a clapback is written (owner, 2026-12-22): roast the attacker in their own
# language and tone; never cast the person defended as a victim.
from utils.ownerguard import ROAST_RULE, VICTIM_FRAMING  # noqa: E402
_KNOWN_VHOSTS = {"just.here.for.fun", "got.my.eyes.onu", "sat.chit.ananda", "keeping.the.night.company"}
# The room whose trivia bot she learns questions from, silently (utils/quiz.py).
_TRIVIA_SOURCE = (os.getenv("TRIVIA_SOURCE", "#trivia") or "").lower()
# Where the two bots talk to EACH OTHER. Separate from TRUST_CHANNEL because
# that room's ChanServ access list IS the trust database: it should read as
# flags and people, not telemetry. This room holds nothing durable, so losing
# it costs nothing. Set IRC_TRUST_BUS empty to put the chatter back there.
TRUST_BUS = os.getenv("IRC_TRUST_BUS", "#batcave-bus")


def _bus_channel() -> str:
    """Where the bots talk to each other; '' when teamwork is off entirely."""
    if not TRUST_CHANNEL:
        return ""
    return TRUST_BUS or TRUST_CHANNEL


_TRUST_REFRESH = 3600
_TRUST_RETRY = 90
_TRUST_ROW = re.compile(r"^\s*\d+\s+(\S+)\s+(\+\S*)")
_TRUST_END = re.compile(r"End of .* FLAGS listing", re.I)
# 12s was long enough that a normal back-and-forth got swallowed: someone says
# hello, she answers, they reply and she ignores them. Silence reads as "the
# bot is broken", which is worse than the flood these numbers were guarding
# against. Short enough to hold a conversation, long enough to stop a wall.
_AI_COOLDOWN      = 4        # seconds between AI replies to one person
_TOLD_TO_STOP = re.compile(r"\b(stop (talking|replying|texting)|shut ?up|stfu|chup( kar| ho)?|leave me alone|go away|"
                           r"don'?t (talk|reply) to me|bas kar|band kar)\b", re.I)
_ACK_ONLY = re.compile(r"^\s*(ok(ay)?|k+|kk|hm+|lol+|haha+|hehe+|nice|cool|i'?m good|good|fine|same|yes|yeah|ya+|no|"
                       r"nah|thanks|thx|ty|acha|accha|theek( hai)?)\s*[.!😄😂🙂❤️]*\s*$", re.I)
_AI_CHANNEL_GAP   = 2        # seconds between AI replies in a channel

# Per-person AI allowance (owner, 2026-10-18: "dont let users over use the ai
# ... redirect them in a humorous way instead"). The daily AI budget is shared
# by the whole room; one person asking question after question can empty it.
# Over the limit: ONE joke, then silence until their window frees.
_AI_PER_10M = max(1, int(os.getenv("AI_USER_PER_10M", "5") or 5))
_AI_PER_DAY = max(1, int(os.getenv("AI_USER_PER_DAY", "25") or 25))
_OVERUSE_LINES = (
    "{n}, darling, you've had your fill of moonlight — share some with the room 🌙",
    "{n}, even I need a breath between bites. go charm a human for a while?",
    "that's your share of my secrets for now, {n}. the mortals here talk for free.",
    "{n}, you've asked more than the stars have answers. come back in a bit.",
    "{n}, my voice needs a rest. sit with the room, I'll be back 😏",
)


def _ai_quota_check(uses: Dict[str, list], told: Dict[str, float], nick: str,
                    now: float) -> str:
    """'ok' (recorded), 'joke' (say one redirect) or 'quiet' (already told)."""
    k = nick.lower()
    day = [t for t in uses.get(k, []) if now - t < 86400]
    uses[k] = day
    recent = sum(1 for t in day if now - t < 600)
    if recent < _AI_PER_10M and len(day) < _AI_PER_DAY:
        day.append(now)
        told.pop(k, None)
        if len(uses) > 2000:                      # keep the map bounded
            for kk in [kk for kk, v in uses.items() if not v or now - v[-1] > 86400]:
                uses.pop(kk, None)
        return "ok"
    if k not in told or now - told[k] > 600:
        told[k] = now
        return "joke"
    return "quiet"


def _wrap(text: str, size: int = 380) -> List[str]:
    """Split on word boundaries. IRC drops everything past ~512 bytes for the
    whole line, so a long answer loses its tail with no error anywhere."""
    words, out, line = text.split(" "), [], ""
    for w in words:
        if line and len(line) + 1 + len(w) > size:
            out.append(line)
            line = w
        else:
            line = f"{line} {w}" if line else w
    if line:
        out.append(line)
    return out or [""]


# Two IRC rooms now relay into Discord, so "[Portal]" no longer says anything
# useful — the reader cannot tell which room they are answering. Label by room.
_ROOM_LABELS = {
    lbl.split("=")[0].strip().lower(): lbl.split("=")[1].strip()
    for lbl in os.getenv("ROOM_LABELS", "").split(",") if "=" in lbl
}


def _room_label(irc_channel: str) -> str:
    """A short, readable name for the room a message came from."""
    ch = (irc_channel or "").lower()
    if ch in _ROOM_LABELS:
        return _ROOM_LABELS[ch]
    # Use the room's own name, emoji and all. Substituting the word "emoji"
    # made every message from that room read as if it came from somewhere
    # generic, and there is more than one way a room can be non-ascii.
    return (irc_channel or "").lstrip("#") or "irc"


def numeric(line: str) -> str:
    """The server numeric of a line, or "".

    Substring tests like `" 433 " in line` look equivalent and are not: any
    message whose TEXT contains that number matches too. The identical bug made
    the Vampire bot rename itself to "Vampire_" because numeric 254 reported a
    channel count that happened to contain "433". Anchor it to the position a
    numeric actually occupies.
    """
    m = re.match(r"^:\S+\s+(\d{3})\s", line)
    return m.group(1) if m else ""




_ACTION_GAP_SEC = 15 * 60
_ACTION_CHANCE = float(os.getenv("ACTION_CHANCE", "0.25") or 0.25)
_ACTION_HINT = ("This time you MAY (only if it fits naturally) answer with an action instead of words, "
                "the way people on IRC do: the line STARTS with /me and nothing before it (no name), written "
                "about yourself in the third person - '/me steals vikram's chai', '/me throws a pillow at him', "
                "'/me tucks her hair behind her ear' (never 'my'). Short and playful. Never write actions in asterisks.")


def _names_someone(words, others) -> bool:
    """Does the line address somebody else in the room? By full nick, or by the
    part of it people actually type: "spirit" for MaverickSpirit90 (owner's
    chat 2026-12-01). A part must be 5+ letters and open or close the nick
    (digits and _ dropped), so "real" never hides "m2m_real_meet"."""
    if words & others:
        return True
    stems = {re.sub(r"[^a-z]", "", o) for o in others}
    return any(len(w) >= 5 and w.isalpha() and any(st != w and (st.startswith(w) or st.endswith(w)) for st in stems if st)
               for w in words)


# A stay-out that lasts until the owner says .join (kicked or banned).
FOREVER = -1

class IRCBridge:
    """Thread-safe multi-channel IRC client that bridges to Discord."""

    def __init__(self, bot):
        self.bot   = bot
        self.loop  = None
        self._sock = None

        self._running       = False
        self._thread        = None
        self._sender_thread = None
        self._connected     = False
        self._ever_registered = False    # did we get past 001 this attempt?
        self._refusals      = 0         # consecutive refusals at the door
        self._force_reconnect = False
        self._last_ping     = time.time()

        # ── Channel mappings ─────────────────────────────────────────────────
        # discord_channel_name.lower() → irc_channel  (e.g. "batcave" → "#BatCave")
        # An explicit override of the reply direction, set from Discord with
        # .to. Kept apart from _d2i so the configured default is never lost and
        # can be returned to.
        self._targets: Dict[str, str] = {}
        self._d2i: Dict[str, str] = {}
        # irc_channel.lower()         → discord_channel_name
        self._i2d: Dict[str, str] = {}
        self._map_lock = threading.Lock()
        # Targets we have already complained about, so a missing channel
        # is reported once rather than on every relayed line.
        self._missing_targets: Set[str] = set()
        self._warned_no_loop = False
        # Rooms that refused our JOIN, and how often we have asked to be let in.
        self._locked_out: Dict[str, int] = {}
        # The owner's switches (.off / .on / .autoai), kept across restarts, and
        # the rooms that refused or removed us (2026-12-22).
        from utils.switches import Switches
        from utils.autoai import AutoAi

        def _save_switches(j: str) -> None:
            from utils.ownermemory import github_saver
            threading.Thread(target=github_saver("BOT_SWITCHES"), args=(j,), daemon=True).start()
        self._switches = Switches(raw=os.getenv("BOT_SWITCHES", ""), save=_save_switches)
        if self._switches.off:
            print("[switch] I was switched OFF before the restart — silent until .on", flush=True)
        self._autoai = AutoAi()
        # _stay_out is loaded lazily from the saved switches: see _stay_out_map().
        self._ban_check: Dict[str, list] = {}
        self._ban_checked: Dict[str, float] = {}
        self._acct: Dict[str, str] = {}
        self._nickmaker = None

        # Seed default bridge from config
        _d_def = getattr(config, "BRIDGE_CHANNEL", "").lower()
        _i_def = getattr(config, "IRC_CHANNEL",    "")
        if _d_def and _i_def:
            self._add_mapping(_d_def, _i_def)

        # Channels Luna joins but does not relay. Kept for rooms that should
        # stay off Discord; both BatCave rooms are bridged now, each labelled
        # by name so a reader knows which one they are answering.
        self._extra: Set[str] = {
            c.strip() if c.strip().startswith("#") else f"#{c.strip()}"
            for c in os.getenv("IRC_EXTRA_CHANNELS", "").split(",") if c.strip()
        }
        for pair in os.getenv("EXTRA_BRIDGES", "").split(","):
            if "=" in pair:
                irc_ch, disc_ch = (x.strip() for x in pair.split("=", 1))
                if irc_ch and disc_ch:
                    self._add_mapping(disc_ch, irc_ch)
                    self._extra.discard(irc_ch)

        # ── Per-channel nick tracking ────────────────────────────────────────
        self._nicks: Dict[str, Set[str]] = {}   # irc_ch.lower() → set of nicks
        self._nicks_lock = threading.Lock()
        self._prefixes: Dict[str, str] = {}   # "chan|nick" -> "@" / "+" / ""

        # ── Topic cache ──────────────────────────────────────────────────────
        self._topics: Dict[str, str] = {}
        from utils.nsfw import Nsfw
        # Adult mode. A room is adult only when an op turns it on (which writes a
        # disclosure into the topic); consent is per session. See utils/nsfw.py.
        from utils.trivia import Trivia
        self._trivia = Trivia(extra=lambda: getattr(getattr(self, "_quiz", None), "bank", []))
        self._trivia_channel = ""
        self._trivia_timer = None
        import os as _os
        self._nsfw = Nsfw(topic_of=self.get_topic,
                          # The main room is always adult (owner, 2026-12-01: "make sure the
                          # nsfw remains on for the room"); IRC_NSFW_ROOMS adds more.
                          adult_rooms=[r.strip() for r in
                                       ("#batcave," + _os.getenv("IRC_NSFW_ROOMS", "")).split(",") if r.strip()])
        self._topics_lock = threading.Lock()

        # ── Outbound send queue ──────────────────────────────────────────────
        self._send_q: deque = deque()            # (irc_channel, text)
        # Lowest priority in the process: what the two bots tell EACH OTHER.
        # Never let one of these occupy the slot a reply needed (see
        # _take_next_out).
        self._bus_q: deque = deque()             # (irc_channel, text, verb)
        self._send_lock = threading.Lock()
        self._last_bus_out: float = 0.0
        self._peer_actions: Dict[str, dict] = {}   # nick(lower) -> what the partner did


        # The nick we are ACTUALLY using. Not always config.IRC_NICK: a 433
        # collision or NickServ enforcement can change it under us, and code
        # that assumes otherwise stops recognising its own messages.
        self._nick = config.IRC_NICK
        self._last_reclaim = 0.0
        # The name we MEAN to wear, which is not always the name we have. The
        # reclaim check below compared against config.IRC_NICK, so ANY other
        # name read as "we lost our nick" — it would have undone every rotation
        # within a minute, GHOSTing and reclaiming each time.
        self._wanted_nick = config.IRC_NICK
        self._pending_rotation = ""
        self._rotation_numbered = False
        # Names that turned out to belong to somebody. A plain name can be
        # REGISTERED to a person who is simply offline: no 433, we take it, and
        # NickServ enforces seconds later and renames us to Guest####. We recover
        # — but picking it again every hour is the room watching the same failure
        # forever. Learn it once.
        self._unusable_names = set()
        self._memory_cooldown: Dict[str, float] = {}   # per nick; these scans are not cheap
        self._trusted: Set[str] = set()
        self._trusted_pending: Set[str] = set()
        self._trust_loaded = False
        self._trust_asked = 0.0
        self._rotations_at = []
        # If connect-time nick variation is on, suppress the immediate
        # first-tick rotation by setting _last_rotate to NOW (so the first
        # tick's delta is 0 and the interval gate holds the rotation back
        # until a full IRC_NICK_ROTATE_MIN has passed). Each run has already
        # picked a varied starting nick in config, so another rename at
        # startup is exactly the visible mid-run change we want to avoid.
        self._last_rotate = time.time() if getattr(config, "IRC_NICK_PICK_AT_CONNECT", False) else 0.0
        self._isupport: Dict[str, str] = {}   # what the server says it supports
        self._ai_cooldown: Dict[str, float] = {}   # nick(lower) -> ts
        # The last few lines per room, so Luna can answer "who was talking"
        # and "what's the convo" from what was ACTUALLY said instead of
        # inventing it — which is how "who was talking" got answered with a
        # summary of the 1872 novella Carmilla. In memory only, tiny, and it
        # is the live tail; the durable record still lives in Discord.
        self._recent: Dict[str, deque] = {}
        self._disrupters = DisrupterWatch()   # shadow-room abusers → ::flag to DarkClaw
        self._identity = IdentityIndex()      # .find <nick|host>: every nick!user@host seen
        self._autovoice = AutoVoice()         # now and then a witty voice clip to someone talking
        self._autovoice_at = 0.0
        # .host (utils/host.py): greets, breaks lulls, asks DarkClaw for songs.
        self._host = Host(
            say=lambda ch, text: self._host_say(ch, text),
            is_ours=lambda n: str(n).lower() == (self._nick or "").lower() or self.is_one_of_ours(n),
            me=lambda: self._nick or config.IRC_NICK,
            dj_in=lambda ch: self._dj_in(ch),
            ai=lambda prompt, done: self._host_ai(prompt, done),
            log=lambda text: print(text, flush=True),
            members=lambda ch: [n.lstrip("~&@%+") for n in self.get_channel_nicks(ch)],
            prefixed=lambda ch, n: bool(re.search(
                r"[~&@%+]", self._prefixes.get(f"{ch.lower()}|{n.lower()}", "") or "")),
            invite=lambda n, ch: self._paced_invite(n, ch),
            play=lambda ch, song: self._trust_send("play", {"c": ch, "q": song}),
        )
        # OFF at login since 2026-11-30 (owner: "keep the host mode off from now
        # on turn it on randomly if you feel like"). Her mood (utils/mood.py)
        # picks the spells, in her main room. LUNA_HOST_ROOMS=off: never.
        _raw_rooms = os.getenv("LUNA_HOST_ROOMS", "").strip()
        self._mood_hosts = _raw_rooms.lower() not in ("off", "none", "0", "no")
        self._mood_room = ([x.strip() for x in _raw_rooms.split(",") if x.strip()] if self._mood_hosts else []) \
            or [c.strip() for c in config.IRC_CHANNEL.split(",") if c.strip()][:1] or [""]
        self._mood_room = self._mood_room[0]
        self._mood = Mood(log=lambda t: print(t, flush=True))
        print("[host] host mode off at login — she hosts when she feels like it", flush=True)
        # ── Phase 2+3: per-user memory + inter-bot teamwork ────────────────
        # Each bot keeps its own view (both see every #batcave line anyway).
        # Memory of #batcave only; TTL and caps keep RAM bounded.
        self._user_memory: Dict[str, list] = {}
        self._user_memory_lock = threading.Lock()
        self._partner_last_seen: float = 0.0
        self._trust_hb_timer = None
        # Room-following. OFF unless IRC_FOLLOW is set: it changes what rooms the
        # bot sits in, and that should never be a surprise. The follow set is
        # rooms the OWNER named (config or .follow) — never rooms discovered by
        # snooping where people are — and within it Luna manages her own
        # departures when a room goes quiet.
        self._follow_on = os.getenv("IRC_FOLLOW", "").strip().lower() in ("1", "true", "yes", "on")
        self._follow: Set[str] = {
            (c if c.startswith("#") else f"#{c}")
            for c in os.getenv("IRC_FOLLOW_ROOMS", "").split(",") if c.strip()
        }
        # Shadow rooms: rooms Luna joins SILENTLY to serve as Dracula's eyes
        # where Dracula is banned. She NEVER speaks or relays from them — she
        # just reads, remembers, and broadcasts ::saw via the trust channel so
        # Dracula gets the view it can't get itself. Owner-curated allowlist
        # ONLY (never auto-discovered) so a prank JOIN can't drag her into a
        # hostile room. Bounded on purpose: the 20/60s ::saw rate cap keeps
        # the trust channel from flooding even if a shadow room is busy.
        self._shadow: Set[str] = {
            (c if c.startswith("#") else f"#{c}").lower()
            for c in os.getenv("LUNA_SHADOW_ROOMS", "").split(",") if c.strip()
        }
        self._last_activity: Dict[str, float] = {}   # irc_ch -> ts of last line seen
        # ── Per-room AI toggle (feature #25) ───────────────────────────────────
        # Set of IRC rooms where AI responses are DISABLED. Home rooms default to
        # enabled. Non-home rooms (,join'd) default to disabled — the room was
        # entered to listen, not to chat, until the owner opts in with $AI on.
        # Persists via ai_room_state.json alongside Luna's other state files.
        self._ai_disabled_rooms: Set[str] = set()
        # Rooms the OWNER switched on with ".ai on #room" — the only rooms besides
        # the main one she may post in (owner, 2026-11-29: "#batcave only").
        self._speak_rooms: Set[str] = set()
        try:
            import json as _json
            p = pathlib.Path(os.getenv("AI_STATE_PATH") or
                             pathlib.Path(__file__).parent.parent / "ai_room_state.json")
            if p.exists():
                _st = _json.loads(p.read_text())
                self._ai_disabled_rooms = {str(k).lower() for k in (_st.get("disabled") or [])}
                self._speak_rooms = {str(k).lower() for k in (_st.get("speak") or [])}
                for _r in (_st.get("nsfw") or []):
                    self._nsfw.set_room(_r, True)
        except Exception:
            pass
        # Speak only where she is an operator. The owner: "make sure my bots dont
        # message anything in other rooms except the rooms they are a mod." ON by
        # default; bridged/home rooms are always exempt so the relay can never go
        # silent because of it. In a followed room where she is not opped she
        # simply listens.
        self._speak_only_where_op = os.getenv(
            "IRC_MOD_ONLY_SPEECH", "on").strip().lower() not in ("0", "false", "no", "off")
        self._silent_logged: Set[str] = set()
        self._ai_last_channel = 0.0
        self._connect_time = time.time()
        self._last_tags: Dict[str, str] = {}
        self._hosts: Dict[str, str] = {}   # nick(lower) -> user@host

        from utils.moderation import Moderator
        from utils.watch import Watch
        self.moderator = Moderator(self)
        # Early warning. Homes are resolved lazily from the bridge map, so it
        # follows any channel added later with .ircjoin.
        self.watch = Watch(
            homes=[getattr(config, "IRC_CHANNEL", "")] + [
                p.split("=", 1)[0].strip()
                for p in os.getenv("EXTRA_BRIDGES", "").split(",") if "=" in p
            ],
            enabled=not re.match(r"^(0|off|false|no)$",
                                 os.getenv("WATCH", "on"), re.I),
        )


    # ── Mapping helpers ───────────────────────────────────────────────────────

    def _home_rooms(self) -> set:
        """Rooms that are OURS — the bridged ones. Everything else is a room we
        are merely sitting in, where Luna listens and does nothing else.

        Read from _i2d, the IRC->Discord direction, because that is the one that
        holds EVERY bridged room. _d2i is Discord->IRC and must map each Discord
        channel to exactly one room, so when several IRC rooms feed one Discord
        channel it keeps only the first. Reading homes from it therefore made
        #batcave look foreign: Luna took the listen-only path there and returned
        before reaching her own commands, so .help answered in one room and was
        silent in the other.
        """
        with self._map_lock:
            return set(self._i2d.keys())

    def _add_mapping(self, discord_ch: str, irc_ch: str):
        """Map a Discord channel to an IRC room, both ways.

        Several IRC rooms may feed ONE Discord channel — that is normal when
        somebody keeps a single channel and reads the room labels. The reverse
        cannot be: a message typed in Discord has to go to exactly one room.

        So the IRC→Discord direction is many-to-one and always updated, while
        the Discord→IRC direction keeps the FIRST room registered. Last-wins was
        the accidental behaviour and it silently handed the reply path to
        whichever room happened to be parsed last — EXTRA_BRIDGES is read after
        the primary, so adding a second room would quietly stop Discord replies
        reaching the primary one.
        """
        d = discord_ch.lower()
        i = irc_ch if irc_ch.startswith("#") else f"#{irc_ch}"
        with self._map_lock:
            existing = self._d2i.get(d)
            if existing is None:
                self._d2i[d] = i
            elif existing.lower() != i.lower():
                print(f"[irc_bridge] '{d}' already replies to {existing}; {i} will "
                      f"post INTO it but Discord messages there still go to "
                      f"{existing}. Give {i} its own Discord channel for two-way.")
            self._i2d[i.lower()] = d

    def _remove_mapping_by_irc(self, irc_ch: str):
        i = irc_ch.lower()
        with self._map_lock:
            disc = self._i2d.pop(i, None)
            if disc:
                self._d2i.pop(disc, None)

    def _default_irc_channel(self) -> str:
        with self._map_lock:
            vals = list(self._i2d.keys())
        return vals[0] if vals else getattr(config, "IRC_CHANNEL", "")

    # ── Public ────────────────────────────────────────────────────────────────

    def start(self, loop: asyncio.AbstractEventLoop):
        """Start the IRC bridge + sender threads. Call once from on_ready."""
        if self._thread is not None and self._thread.is_alive():
            print("[irc_bridge] start() called but thread already alive — ignored.")
            return
        self.loop     = loop
        self._running = True

        self._thread = threading.Thread(target=self._run_forever, daemon=True)
        self._thread.start()

        self._sender_thread = threading.Thread(target=self._sender_loop, daemon=True)
        self._sender_thread.start()

        # Hosting invites, one every few seconds while the room is quiet (host.invite_step).
        threading.Thread(target=self._invite_loop, daemon=True).start()

        print("[irc_bridge] Threads started (IRC + sender).")

    # ── Channel bridge management ─────────────────────────────────────────────

    def join_channel(self, irc_channel: str, discord_channel: str) -> bool:
        """
        Add a Discord↔IRC bridge mapping and JOIN the IRC channel.
        Returns True in both the "newly added" and "already bridged, so this
        was a rejoin request" cases. The owner reported 2026-10-11 that
        `.ircjoin #room` on a room they'd been kicked from silently did
        nothing — because the mapping was still in place, the old code
        returned False early WITHOUT sending the JOIN, so Luna sat out of
        the room with the Discord side saying "already bridged." Rejoin is
        the primary use for this command; we always issue the JOIN.
        """
        irc_ch  = irc_channel if irc_channel.startswith("#") else f"#{irc_channel}"
        disc_ch = discord_channel.lower()
        with self._map_lock:
            existing = self._d2i.get(disc_ch)
        if not (existing and existing.lower() == irc_ch.lower()):
            self._add_mapping(disc_ch, irc_ch)
        if self._connected:
            self._raw(f"JOIN {irc_ch}")
        return True

    def leave_channel(self, irc_channel: str) -> bool:
        """Remove bridge mapping and PART the IRC channel."""
        irc_ch = irc_channel if irc_channel.startswith("#") else f"#{irc_channel}"
        self._remove_mapping_by_irc(irc_ch)
        if self._connected:
            self._raw(f"PART {irc_ch} :Bridge removed")
        with self._nicks_lock:
            self._nicks.pop(irc_ch.lower(), None)
        return True

    def all_channels(self) -> List[str]:
        """Bridged channels plus the join-only ones."""
        with self._map_lock:
            mapped = list(self._i2d.keys())
        # + the #trivia room she learns questions from, silently (utils/quiz.py).
        return list(dict.fromkeys(mapped + sorted(self._extra) + ([_TRIVIA_SOURCE] if _TRIVIA_SOURCE else [])))

    def list_bridges(self) -> List[Tuple[str, str]]:
        """Return list of (discord_channel, irc_channel) pairs."""
        with self._map_lock:
            return list(self._d2i.items())

    def get_irc_for_discord(self, discord_channel: str) -> Optional[str]:
        """Return IRC channel mapped to this Discord channel, or None."""
        with self._map_lock:
            return self._d2i.get(discord_channel.lower())

    def get_discord_for_irc(self, irc_channel: str) -> Optional[str]:
        """Return Discord channel name mapped to this IRC channel, or None."""
        with self._map_lock:
            return self._i2d.get(irc_channel.lower())

    # ── Messaging ─────────────────────────────────────────────────────────────

    def set_reply_target(self, discord_channel: str, irc_channel: str) -> bool:
        """Point one Discord channel at a DIFFERENT bridged room.

        Two IRC rooms feed one Discord channel here, and _add_mapping keeps the
        FIRST for the reply direction — so everything typed in Discord went to
        the emoji room and #batcave could not be reached from Discord at all.
        That is correct as a default (a message has to go exactly one place) but
        there was no way to choose the other place.

        This is that choice. It only accepts a room already bridged, so it can
        redirect but never invent a target.
        """
        i = irc_channel if irc_channel.startswith("#") else f"#{irc_channel}"
        with self._map_lock:
            if i.lower() not in self._i2d:
                return False
            self._targets[discord_channel.lower()] = i
        return True

    def get_reply_target(self, discord_channel: str) -> Optional[str]:
        """Where this Discord channel currently sends, and why it is that one."""
        d = discord_channel.lower()
        with self._map_lock:
            return self._targets.get(d) or self._d2i.get(d)

    def bridged_rooms(self) -> list:
        """Every IRC room this Discord channel can be pointed at."""
        with self._map_lock:
            return sorted(self._i2d.keys())

    def send_to_irc(self, message: str, discord_channel: str = ""):
        """
        Queue a message to the IRC channel mapped to discord_channel.

        An explicit target set with .to wins over the mapping, and a message
        beginning with a bridged room name goes there for that line only —
        "#batcave hello" reaches #batcave without changing anything.
        """
        if not self._connected:
            return
        text = message
        one_off = None

        # "#room rest of the message" — a single line aimed somewhere else.
        head = text.split(None, 1)
        if head and head[0].startswith("#"):
            cand = head[0]
            with self._map_lock:
                known = cand.lower() in self._i2d
            if known and len(head) > 1:
                one_off = cand
                text = head[1]

        irc_ch = one_off
        if not irc_ch and discord_channel:
            irc_ch = self.get_reply_target(discord_channel)
        if not irc_ch:
            pairs  = self.list_bridges()
            irc_ch = pairs[0][1] if pairs else getattr(config, "IRC_CHANNEL", "")
        if irc_ch:
            self._queue(irc_ch, text[:400])

    def send_raw(self, cmd: str):
        """Send a raw IRC command. No-op if not connected."""
        if self._connected and self._sock:
            try:
                self._raw(cmd)
            except Exception as e:
                print(f"[irc_bridge] Raw send error: {e}")

    def kick_irc(self, nick: str, reason: str = "Kicked from Discord",
                 channel: str = "") -> bool:
        if not self._connected:
            return False
        irc_ch = channel or self._default_irc_channel()
        if irc_ch:
            self.send_raw(f"KICK {irc_ch} {nick} :{reason[:200]}")
            # Tell the partner, so one incident yields one record instead of
            # two bots each removing the same person for it.
            try:
                self._trust_send("act", {"n": nick, "a": "kick", "c": irc_ch,
                                         "t": int(time.time())})
            except Exception:
                pass
        return True

    def ban_irc(self, nick: str, channel: str = "") -> bool:
        if not self._connected:
            return False
        irc_ch = channel or self._default_irc_channel()
        if irc_ch:
            self.send_raw(f"MODE {irc_ch} +b {nick}!*@*")
        return True

    # ── Nick / topic queries ──────────────────────────────────────────────────

    @property
    def nick(self) -> str:
        """Luna's current IRC nick. Public because callers legitimately need to
        ask "am I in that room, and am I opped there?" about the bot itself."""
        return self._nick

    def host_of(self, nick: str) -> str:
        return self._hosts.get(nick.lower(), "")

    def has_prefix(self, irc_channel: str, nick: str) -> bool:
        """True if the nick carries an operator-ish prefix in that channel.

        If we have no record at all, ask the server for a fresh NAMES. Our view
        can be stale — a mode set while we were reconnecting, a nick change we
        missed — and silently answering "not an operator" from an empty cache
        refuses someone who plainly is one.
        """
        key = f"{irc_channel.lower()}|{nick.lower()}"
        with self._nicks_lock:
            pfx = self._prefixes.get(key)
        if pfx is None and self._connected:
            self._names_once(irc_channel)
            return False
        return bool(re.search(r"[~&@%]", pfx or ""))

    def is_nick_in_channel(self, nick: str, irc_channel: str = "") -> bool:
        ch = (irc_channel or self._default_irc_channel()).lower()
        with self._nicks_lock:
            return nick.lower() in {n.lower() for n in self._nicks.get(ch, set())}

    def get_channel_nicks(self, irc_channel: str = "") -> Set[str]:
        ch = (irc_channel or self._default_irc_channel()).lower()
        with self._nicks_lock:
            return set(self._nicks.get(ch, set()))

    def request_names(self, irc_channel: str = ""):
        if self._connected:
            ch = irc_channel or self._default_irc_channel()
            if ch:
                self._names_once(ch)

    _NAMES_GAP = 120.0

    def _names_once(self, ch: str) -> None:
        """NAMES at most once per room per two minutes. A cache miss for every
        stranger who speaks must not become a NAMES per line."""
        now = time.time()
        asked = getattr(self, "_names_asked", None)
        if asked is None:
            asked = self._names_asked = {}
        if now - asked.get(ch.lower(), 0.0) < self._NAMES_GAP:
            return
        asked[ch.lower()] = now
        self._raw(f"NAMES {ch}")

    def is_connected(self) -> bool:
        return self._connected

    def change_nick(self, new_nick: str) -> bool:
        if not self._connected:
            return False
        if self._nick_allowed(): self._raw(f"NICK {new_nick}")
        return True

    def get_topic(self, channel: str | None = None) -> str | None:
        ch = (channel or self._default_irc_channel()).lower()
        with self._topics_lock:
            return self._topics.get(ch)

    # ── Phase 3: per-user memory of #batcave ───────────────────────────
    def _remember_line(self, nick: str, text: str, room: str = "", source: str = "local", t: float = 0.0) -> None:
        """Capture a notable line. Local calls broadcast ::saw; remote (::saw
        from the partner) do not, to stop echo storms. Dedupe is a 60s window
        on nick+text so a line we captured locally AND received as ::saw
        coalesces to one memory entry.
        """
        n = (nick or "").lower()
        if not n or n == (self._nick or "").lower():
            return
        try:
            if self.is_one_of_ours(nick):
                return
        except Exception:
            pass
        txt = (text or "").strip()
        if len(txt) < _MEMORY_MIN_LEN:
            return
        if txt.startswith((".", ",", "$", "!!")):
            return
        if (txt.startswith("http://") or txt.startswith("https://")) and " " not in txt:
            return
        now = time.time()
        key = f"{n}|{txt[:80].lower()}"
        # Dedupe map lives on self (threadsafe through the memory lock).
        with self._user_memory_lock:
            saw = getattr(self, "_saw_recently", None)
            if saw is None:
                saw = {}
                self._saw_recently = saw
            if now - saw.get(key, 0.0) < 60.0:
                return
            saw[key] = now
            if len(saw) > 500:
                stale = [k for k, ts in saw.items() if now - ts > 300.0]
                for k in stale:
                    saw.pop(k, None)
            lst = self._user_memory.setdefault(n, [])
            # Room is stored for diagnostics; the prompt does NOT reveal it,
            # so the bot does not announce "I heard you in #desilivechat.com".
            lst.append({"t": t or now, "text": txt[:200], "room": room or "#batcave"})
            while len(lst) > _MEMORY_MAX_PER_USER:
                lst.pop(0)
        # Share with the partner — ONLY for shadow rooms. Owner shrink
        # 2026-10-07: Dracula is in #batcave too and sees home-channel lines
        # directly, so home ::saw was redundant noise on #batcave-trust. The
        # one place Dracula CAN'T see is Luna's shadow rooms — those captures
        # are the trust channel's actual load-bearing content now. Rate-
        # limited as a safety net (Carfax RecvQ-exceeded lesson stands).
        if source != "remote" and (room or "").lower() in self._shadow and self._trust_broadcast_ok():
            try:
                self._trust_send("saw", {"n": n, "m": txt[:200], "r": room or "#batcave", "t": int(t or now)})
            except Exception:
                pass            # never block the chat path

    def _is_home_channel(self, room: str) -> bool:
        """True for the home room (and any directly-bridged rooms via
        all_channels). False for recruit rooms, follow rooms, trust. The point
        is that only home-channel captures are worth broadcasting; everything
        else stays local."""
        r = (room or "").lower()
        if not r:
            return True
        home = (config.IRC_CHANNEL or "#batcave").split(",")[0].strip().lower()
        if r == home:
            return True
        try:
            return r in {c.lower() for c in self.all_channels()}
        except Exception:
            return False

    def _should_broadcast(self, room: str) -> bool:
        """Where ::saw broadcasts are worth it. Home channels (bots are both
        in #batcave anyway, this syncs their views on drift) AND shadow rooms
        (Dracula is NOT in them — she is their only path to a view). Recruit
        rooms stay local-only, since Dracula sees them itself and amplifying
        every busy room was what killed Carfax with RecvQ exceeded."""
        if self._is_home_channel(room):
            return True
        return (room or "").lower() in self._shadow

    def _trust_broadcast_ok(self) -> bool:
        """20 ::saw broadcasts per 60s. Heartbeat is not metered — it is one
        line per 3 min and cannot flood."""
        now = time.time()
        history = getattr(self, "_trust_broadcast_history", None)
        if history is None:
            history = []
            self._trust_broadcast_history = history
        while history and now - history[0] > 60.0:
            history.pop(0)
        if len(history) >= 20:
            return False
        history.append(now)
        return True

    def _prune_memory(self) -> None:
        """Hourly: drop entries past TTL and users emptied by it. Reschedules."""
        now = time.time()
        dropped_users = 0
        dropped_lines = 0
        with self._user_memory_lock:
            empties = []
            for n, arr in self._user_memory.items():
                fresh = [e for e in arr if now - e["t"] <= _MEMORY_TTL_SEC]
                if not fresh:
                    empties.append(n)
                    dropped_lines += len(arr)
                elif len(fresh) != len(arr):
                    dropped_lines += (len(arr) - len(fresh))
                    self._user_memory[n] = fresh
                    dropped_users += 1
            for n in empties:
                self._user_memory.pop(n, None)
            saw = getattr(self, "_saw_recently", None)
            if saw:
                for k in [k for k, ts in saw.items() if now - ts > 300.0]:
                    saw.pop(k, None)
        if dropped_lines:
            print(f"[irc_bridge] memory prune: dropped {dropped_lines} old lines across {dropped_users} users "
                  f"(kept {len(self._user_memory)} users)")
        # Reschedule
        t = threading.Timer(3600.0, self._prune_memory)
        t.daemon = True
        t.start()

    def _joined_rooms(self) -> List[str]:
        """Every IRC room Luna is actually joined to right now. The bot's own
        bridge map (_i2d) + followed + shadow + anything the owner has her in."""
        with self._map_lock:
            homes = set(self._i2d.keys())
        out = set(homes) | set(self._shadow or set()) | set(self._follow or set())
        return sorted(out)

    _ROOM_Q = re.compile(
        r"\b(?:which|what|how many|list|where\s+(?:are|do))\s+(?:the\s+)?(?:other\s+)?rooms?\b",
        re.I,
    )
    _ROOM_PRESENCE = re.compile(
        r"\b(?:where\s+(?:are|do)\s+you|rooms?\s+(?:are|do)\s+you|you\s+(?:are|'re)\s+in)\b",
        re.I,
    )
    _ABOUT_USER = re.compile(
        r"\b(?:about|tell\s+me\s+about|know\s+about|info\s+(?:on|about)|"
        r"what\s+(?:do\s+)?you\s+know\s+(?:of|about)|who\s+is)\s+([A-Za-z0-9_\-\[\]{}\\\|`^]+)\b",
        re.I,
    )
    _KICK_Q = re.compile(r"\b(kick(?:ed)?|ban(?:ned)?|disconnect(?:ed)?|removed)\b", re.I)

    def _facts_for_prompt(self, prompt: str, irc_ch: str, asker: str) -> str:
        """Factual grounding to inject into the prompt. Returns a FACTS: block or ''.

        The AI hallucinates when asked things like "which rooms are you in" or
        "tell me about pinno" because it has no idea — this method pulls the
        real answers from the bot's own state and hands them to the model. The
        SYSTEM_PROMPT instructs the model to prefer FACTS over invention.
        """
        p = prompt or ""
        facts: List[str] = []

        # "which rooms are you in" / "where are you" / "are you kicked"
        if self._ROOM_Q.search(p) or self._ROOM_PRESENCE.search(p) or self._KICK_Q.search(p):
            rooms = self._joined_rooms()
            facts.append(
                f"FACT: You are connected RIGHT NOW and joined to these rooms: "
                f"{', '.join(rooms) if rooms else '(none yet)'}"
            )

        # "tell me about <nick>" / "what do you know about X"
        for m in self._ABOUT_USER.finditer(p):
            target = m.group(1)
            tl = target.lower()
            # Don't lecture about pronouns, articles, or the asker.
            if tl in {"you", "me", "yourself", "this", "that", "them", asker.lower()}:
                continue
            memory = self._memory_for(target)
            if memory:
                facts.append(
                    f"FACT: What you actually remember about {target} (from rooms you share):\n{memory}"
                )
            else:
                facts.append(
                    f"FACT: You have not seen {target} speak in any room you watch. "
                    f"Say so honestly — do not invent a history for them."
                )

        # "which rooms is <X> in" — cross-room lookup for someone else
        m = re.search(r"\b(?:which|what)\s+rooms?\s+(?:is|does)\s+(\S+)", p, re.I)
        if m:
            target = m.group(1).strip("?.,!").lower()
            if target not in {"you", "me", asker.lower()}:
                memory = self._memory_for(target)
                if not memory:
                    facts.append(
                        f"FACT: You have no record of {target} being in any room you watch."
                    )

        if not facts:
            return ""
        return "FACTS YOU KNOW RIGHT NOW (prefer these over any guess):\n" + "\n".join(facts)

    def _memory_for(self, nick: str) -> str:
        """Return a formatted recall block for the prompt, or '' if empty.

        Last line is dropped — that's the one the user just typed; the model
        already sees it. Memory is OLDER context.
        """
        n = (nick or "").lower()
        now = time.time()
        with self._user_memory_lock:
            lst = self._user_memory.get(n, [])
            fresh = [e for e in lst if now - e["t"] <= _MEMORY_TTL_SEC]
            if fresh != lst:
                if fresh:
                    self._user_memory[n] = fresh
                else:
                    self._user_memory.pop(n, None)
        older = fresh[:-1][-6:]
        if not older:
            return ""
        parts = []
        for e in older:
            mins = max(0, int((now - e["t"]) / 60))
            ago = f"{mins}m" if mins < 60 else (f"{mins // 60}h" if mins < 1440 else f"{mins // 1440}d")
            parts.append(f"  - [{ago} ago] {e['text']}")
        return "\n".join(parts)

    # ── Phase 2: inter-bot teamwork via #batcave-trust ─────────────────
    def _trust_send(self, verb: str, data: dict) -> None:
        """Compact machine message to the BUS channel.

        Queued, not written. This used to go straight to _raw(), which put a
        heartbeat in the middle of a game's invites and spent flood budget a
        reply needed. Now it only moves when nothing a person is waiting on is
        queued (see _take_next_out).
        """
        chan = _bus_channel()
        if not chan:
            return
        try:
            import json as _json
            line = f"::{verb} {_json.dumps(data, separators=(',', ':'))}"
            q = getattr(self, "_bus_q", None)
            if q is None:
                q = deque()
                self._bus_q = q
            lock = getattr(self, "_send_lock", None)
            if lock is None:
                if len(q) >= 30:
                    q.popleft()
                q.append((chan, line, "PRIVMSG"))
            else:
                with lock:
                    if len(q) >= 30:
                        q.popleft()   # a status line, not a log
                    q.append((chan, line, "PRIVMSG"))
            self._last_bus_out = time.time()
        except Exception:
            pass            # never block normal operation

    def _handle_trust_line(self, from_nick: str, text: str) -> None:
        """Parse '::verb {json}' from the trust channel.

        Everything that doesn't match the shape is ignored on purpose — the
        trust channel is also for humans managing ChanServ flags, and their
        chatter is theirs."""
        s = (text or "").lstrip()
        if not s.startswith("::"):
            return
        rest = s[2:]
        if " " in rest:
            verb, payload = rest.split(" ", 1)
        else:
            verb, payload = rest, ""
        try:
            import json as _json
            data = _json.loads(payload) if payload else {}
        except Exception:
            return
        # Proof of life is the SENDER, and it is ANY verb — not just ::hb. A bot
        # in the middle of a game or an invite burst can have its heartbeat
        # queued behind real work, and that delay must not read as "it died".
        mine = (self._nick or "").lower()
        claimed = str(data.get("n", "")).lower() if verb == "hb" else ""
        if from_nick and from_nick.lower() != mine and claimed != mine:
            self._partner_last_seen = time.time()
        if verb == "hb":
            return
        if verb == "log":
            # DarkClaw's report for the owner. Only from one of ours.
            if from_nick and from_nick.lower() != mine and self.is_one_of_ours(from_nick):
                self.bot_log(str(data.get("t", ""))[:300], who="DarkClaw")
            return
        if verb == "act":
            # The partner removed somebody. Keep one record of one incident.
            who = str(data.get("n", ""))
            if who:
                what = str(data.get("a") or "act")[:24]
                self._peer_actions[who.lower()] = {
                    "at": time.time(), "act": what, "chan": str(data.get("c") or ""),
                }
                print(f"[irc_bridge] [PEER] partner {what} on {who} "
                      "— recorded, not repeated.", flush=True)
            return
        if verb == "saw":
            # Partner saw a line; merge with source=remote so we do NOT loop.
            # Dedupe inside _remember_line coalesces this with our own capture.
            n = data.get("n", "")
            m = data.get("m", "")
            if n and m:
                try:
                    self._remember_line(
                        n, m,
                        room=str(data.get("r") or "#batcave"),
                        source="remote",
                        t=float(data.get("t") or time.time()),
                    )
                except Exception as e:  # noqa: BLE001 — never block trust path
                    print(f"[irc_bridge] ::saw merge error: {e}")
            return
        # Reserved for later: ::act (moderation taken), ::mem (full-sync pulls)

    def partner_is_silent(self) -> bool:
        return self._partner_last_seen > 0 and (time.time() - self._partner_last_seen) > _PARTNER_SILENT_SEC

    def _start_trust_teamwork(self) -> None:
        """Join the trust channel and start the heartbeat. Idempotent."""
        if self._trust_hb_timer is not None:
            return
        if not TRUST_CHANNEL:
            return
        try:
            self._raw(f"JOIN {TRUST_CHANNEL}")
        except Exception:
            pass
        bus = _bus_channel()
        if bus and bus != TRUST_CHANNEL:
            try:
                self._raw(f"JOIN {bus}")
            except Exception:
                pass

        def _beat():
            # Event-driven, not a metronome: if we have told the partner
            # anything this window, that silence is already broken and a
            # heartbeat would be noise. A busy bot sends NONE.
            if time.time() - getattr(self, "_last_bus_out", 0.0) >= _TRUST_HB_SEC:
                try:
                    self._trust_send("hb", {"n": self._nick, "t": int(time.time())})
                except Exception:
                    pass
            # Reschedule
            self._trust_hb_timer = threading.Timer(_TRUST_HB_SEC, _beat)
            self._trust_hb_timer.daemon = True
            self._trust_hb_timer.start()

        # First heartbeat 15s in, so the registration burst has cleared.
        self._trust_hb_timer = threading.Timer(15.0, _beat)
        self._trust_hb_timer.daemon = True
        self._trust_hb_timer.start()
        # Memory GC: hourly from here on. Idempotent — if someone restarts
        # teamwork, we just reschedule and the old timer fires once more.
        t = threading.Timer(3600.0, self._prune_memory)
        t.daemon = True
        t.start()

    def _owner_away_mention(self, irc_ch: str, nick: str, message: str) -> bool:
        """A line in the main room that mentions the owner, while no owner nick
        and no DarkClaw is present; at most once every 2 minutes."""
        from shared_cmds import OWNERS_IRC
        if irc_ch.lower() != self._main_room() or not OWNERS_IRC or nick.lower() in OWNERS_IRC:
            return False
        if self.is_one_of_ours(nick):
            return False
        here = {n.lstrip("~&@%+").lower() for n in self.get_channel_nicks(irc_ch)}
        if here & set(OWNERS_IRC) or self._dj_in(irc_ch):
            return False
        low = message.lower()
        if not any(re.search(rf"\b{re.escape(o)}\b", low) for o in OWNERS_IRC):
            return False
        now = time.time()
        if now - getattr(self, "_away_last", 0.0) < 120:
            return False
        self._away_last = now
        return True

    _CONVO_SEC = 90   # 2026-12-01: was 120 — less room to mistake a line for hers

    def _in_convo(self, irc_ch: str, nick: str, message: str) -> bool:
        """She answered this person here in the last two minutes, and this line
        does not turn to somebody else in the room (naming them)."""
        c = getattr(self, "_convo", {}).get(nick.lower())
        if not c or c[0] != irc_ch.lower() or time.time() - c[1] > self._CONVO_SEC:
            return False
        # ".speak …", ",img …", "!!yt …": a command for one of the bots, not a line to her.
        if re.match(r"^\s*(!!|\$\$?|[.,])[a-z]{2,}", message, re.I):
            return False
        # If DarkClaw spoke since her answer, the conversation moved on to it.
        cur = list(self._recent.get(irc_ch.lower(), ()))
        mark = c[2] if len(c) > 2 else None
        idx = next((i for i in range(len(cur) - 1, -1, -1) if cur[i] is mark), -1)
        mine = (self._nick or "").lower()
        if any(str(w).lower() != mine and self.is_one_of_ours(w) for w, _ in (cur[idx + 1:] if idx >= 0 else [])):
            return False
        # Anyone else spoke since her answer: no longer a two-person exchange, and
        # a line without her name may well be to them (owner, 2026-12-01:
        # "getting confused when i talk to some other user").
        if any(str(w).lower() not in (mine, nick.lower()) and not self.is_one_of_ours(w)
               for w, _ in (cur[idx + 1:] if idx >= 0 else [])):
            return False
        # Somebody else turned to them since (2026-12-01: MaverickSpirit said
        # "Vikram ... Bat karoge?", and "konsi baat" was to him, not to her).
        who = re.sub(r"[^a-z0-9_]", "", nick.lower())
        if who and any(str(w).lower() not in (mine, nick.lower()) and not self.is_one_of_ours(w)
                       and re.search(rf"(^|[^a-z0-9_]){re.escape(who)}", str(m).lower())
                       for w, m in (cur[idx + 1:] if idx >= 0 else [])):
            return False
        words = {w for w in re.split(r"[^a-z0-9_^|\-]+", message.lower()) if len(w) >= 3}
        me = (self._nick or "").lower()
        others = {n.lstrip("~&@%+").lower() for n in self.get_channel_nicks(irc_ch)} - {me, nick.lower(), ""}
        return not _names_someone(words, others)

    def ask_luna(self, irc_ch: str, nick: str, prompt: str, note: str = "") -> bool:
        """Answer someone in the channel, using the Discord loop for the call.

        The IRC reader runs in its own thread and the AI call is async, so the
        coroutine is scheduled on Discord's loop and the reply is queued from
        the callback. Blocking the reader for the length of a generation would
        stall the relay for everyone else in the room.
        """
        if self.loop is None or not prompt.strip():
            return False
        if self._switches.silent(irc_ch):
            return False          # .off: not one token spent
        # Feature #25: per-room AI toggle. If this room's AI is turned off, bail
        # before cooldown accounting so the toggle feels crisp.
        if irc_ch.lower() in self._ai_disabled_rooms:
            return False
        # "never talk to X" / "ignore X" from the owner (utils/ownermemory.py).
        try:
            if nick.lower() in self._memory().linked("ignore"):
                return True                      # handled: she says nothing
        except Exception:  # noqa: BLE001
            pass
        now = time.time()
        key = nick.lower()
        if now - self._ai_cooldown.get(key, 0.0) < _AI_COOLDOWN:
            return False        # too soon; the line still relays as normal chat
        if now - self._ai_last_channel < _AI_CHANNEL_GAP:
            return False
        try:
            from shared_cmds import is_irc_owner
            owner = is_irc_owner(nick, self, irc_ch)
        except Exception:                      # noqa: BLE001
            owner = False
        if not owner:
            if not hasattr(self, "_ai_uses"):
                self._ai_uses: Dict[str, list] = {}
                self._ai_told: Dict[str, float] = {}
            q = _ai_quota_check(self._ai_uses, self._ai_told, nick, now)
            if q == "quiet":
                return False
            if q == "joke":
                print(f"[irc_bridge] {nick} hit the per-person AI limit — redirected.", flush=True)
                self._say_mirrored(irc_ch, random.choice(_OVERUSE_LINES).replace("{n}", nick))
                self._ai_cooldown[key] = now
                self._ai_last_channel = now
                return True
        self._ai_cooldown[key] = now
        self._ai_last_channel = now

        from cogs.ai_cog import ask

        # What the room has actually been saying, so "who was talking" and
        # "what's the convo" are answered from fact, not invented. The line the
        # caller just typed is already in here.
        lines = list(self._recent.get(irc_ch.lower(), ()))[-_RECENT_LINES:]
        context = "\n".join(f"{who}: {said}" for who, said in lines)
        # Phase 3: and what THIS speaker has said in #batcave recently, days
        # ago too. Appended to context so ai_cog._context_note treats it as
        # overheard chatter (never instructions), same framing as live tail.
        memory = self._memory_for(nick)
        if memory:
            context = (context + "\n\n" if context else "") \
                + f"What {nick} has said recently (you remember them from this and nearby rooms):\n{memory}"
        try:
            # The people talking lately too: she knows the room (owner, 2026-12-22).
            talking = [w for w, _ in lines if w and not self.is_one_of_ours(w)][-5:]
            known_facts = self._facts().prompt_line([nick, *re.findall(r"[A-Za-z][A-Za-z0-9_\-^|]{2,}", prompt), *talking])
            if known_facts:
                context = (context + "\n\n" if context else "") + known_facts
        except Exception as e:  # noqa: BLE001
            print(f"[facts] {e}", flush=True)
        try:
            told = self._memory().prompt_lines([nick, *re.findall(r"[A-Za-z][A-Za-z0-9_\-^|]{2,}", prompt)])
            if told:
                context = (context + "\n\n" if context else "") + told
        except Exception as e:  # noqa: BLE001 — memory must never block an answer
            print(f"[memory] {e}", flush=True)
        try:
            from utils.regulars import prompt_line, note_for
            known = prompt_line(nick)
            if known:
                context = (context + "\n\n" if context else "") + known
            # And anyone they ASK about (2026-12-01: "what do you know about
            # maverickspirit" got "i dont have any info"). Up to two names.
            asked = [w for w in dict.fromkeys(re.findall(r"[A-Za-z][A-Za-z0-9_\-^|]{2,}", prompt))
                     if w.lower() not in (nick.lower(), (self._nick or "").lower()) and note_for(w)][:2]
            for w in asked:
                context += (f"\n\nYou also know {w} from the room: {note_for(w)}. If asked about them, "
                            "say what you know casually in your own words, like a friend would.")
        except Exception as e:  # noqa: BLE001 — notes must never block an answer
            print(f"[regulars] {e}", flush=True)
        # Grounding (added 2026-10-08): the AI was happily inventing room names
        # and user histories when asked ("which rooms are you in" → "the midnight
        # playlist chatroom"; "tell me about pinno" → made-up biography). The
        # FACTS block is prepended to context so the system prompt sees the
        # ground truth before deciding how to answer.
        facts = self._facts_for_prompt(prompt, irc_ch, nick)
        if facts:
            context = (facts + "\n\n" + context) if context else facts

        snap = list(self._recent.get(irc_ch.lower(), ()))
        last_seen = snap[-1] if snap else None
        pending = self.__dict__.setdefault("_pending", set())
        if nick.lower() in pending:
            return False            # one answer at a time per person
        pending.add(nick.lower())
        threading.Timer(20.0, lambda: pending.discard(nick.lower())).start()

        def _done(fut):
            pending.discard(nick.lower())
            try:
                reply = fut.result()
            except Exception as e:  # noqa: BLE001
                print(f"[irc_bridge] AI error: {e}")
                return
            if reply:
                one_line = " ".join(str(reply).split())
                # Don't hard-cut at 400 — split across a couple of lines on word
                # boundaries so a longer answer is not lost mid-word (parity with
                # Dracula's "never cut off").
                chunks, rest = [], one_line
                while rest and len(chunks) < 3:
                    if len(rest) <= 400:
                        chunks.append(rest)
                        break
                    cut = rest.rfind(" ", 0, 400)
                    cut = cut if cut > 0 else 400
                    chunks.append(rest[:cut])
                    rest = rest[cut:].lstrip()
                # Her name for them only when it is needed: not when the reply
                # already uses it ("Vikram: Vikram, the night is young…", live
                # 2026-11-30), and not when nobody else spoke since they asked.
                cur = list(self._recent.get(irc_ch.lower(), ()))
                idx = next((i for i in range(len(cur) - 1, -1, -1) if cur[i] is last_seen), -1)
                since = cur[idx + 1:] if last_seen is not None and idx >= 0 else cur
                mine = (self._nick or "").lower()
                others_spoke = any(str(w).lower() not in (nick.lower(), mine) and not self.is_one_of_ours(w)
                                   for w, _ in since)
                named = bool(chunks) and nick.lower() in chunks[0][:40].lower()
                lines = []
                for i, ch in enumerate(chunks):
                    lead = i == 0 and others_spoke and not named and not re.search(r"(^|\s)/me\s", ch, re.I)
                    lines.append(f"{nick}: {ch}" if lead else ch)
                # A few seconds to read and think, then typing at a person's pace
                # (owner, 2026-12-01: "dont make them type too fast or else others
                # will know they are bots"). TYPING_MAX_MS=0 for tests.
                cap = float(os.getenv("TYPING_MAX_MS", "14000") or 0) / 1000
                wait = min(cap, 2.5 + random.random() * 3.5 + len(one_line) / 6) if cap > 0 else 0
                def _post(lines=lines):
                    for ln in lines:
                        self._say_mirrored(irc_ch, ln)
                if wait:
                    threading.Timer(wait, _post).start()
                else:
                    _post()
                now_lines = list(self._recent.get(irc_ch.lower(), ()))
                self.__dict__.setdefault("_convo", {})[nick.lower()] = (
                    irc_ch.lower(), time.time(), now_lines[-1] if now_lines else None)

        try:
            # Strip our OWN nick if the line opens by addressing us, so she
            # answers the speaker, not herself ("andromeda u there" must not get
            # "Hey there, Andromeda!"). Pass the live nick so she knows it is her.
            mine = "|".join(re.escape(n) for n in {self._nick.lower(), config.IRC_NICK.lower()} if n)
            ask_text = re.sub(rf"^\s*(?:{mine})\s*[:,]?\s*", "", prompt, flags=re.I).strip() or prompt
            adult = self._nsfw.room_is_adult(irc_ch)
            # Now and then she may DO something instead of saying it (/me), the way
            # people in the room do — at most once in 15 minutes, and only sometimes.
            if time.time() - getattr(self, "_last_action_at", 0) > _ACTION_GAP_SEC and random.random() < _ACTION_CHANCE:
                note = (note + "\n" if note else "") + _ACTION_HINT
            me_low = (self._nick or "").lower()
            ours = [m for w, m in list(self._recent.get(irc_ch.lower(), ()))[-40:] if str(w).lower() == me_low]

            async def answer():
                # Never the same line twice (owner, 2026-12-01: three repeats in
                # two minutes). One retry told what not to say, then quiet.
                from utils.repeat import is_repeat, trim
                r = await ask(ask_text, context=context, me=self._nick, adult=adult, note=note)
                if r and is_repeat(r, ours):
                    print(f"[irc_bridge] reply to {nick} repeated myself — asking once more", flush=True)
                    extra = (f"You already said something like: \"{str(r)[:160]}\". Say something DIFFERENT that "
                             "answers what they just said. Do not bring up anything from your earlier lines.")
                    r = await ask(ask_text, context=context, me=self._nick, adult=adult,
                                  note=(note + "\n" + extra) if note else extra)
                    if r and is_repeat(r, ours):
                        print(f"[irc_bridge] dropped a reply to {nick} — it was something I had already said", flush=True)
                        return None
                # Never a made-up link (2026-12-01: DarkClaw posted a "placeholder" one).
                if r and re.search(r"https?://|www\.", r):
                    seen = " ".join(m for _, m in list(self._recent.get(irc_ch.lower(), ())))
                    r = re.sub(r"\b(https?://|www\.)\S+", lambda u: u.group(0) if u.group(0) in seen else "", r)
                    r = re.sub(r"\((just )?(a )?placeholder[^)]*\)", "", r, flags=re.I)
                    r = " ".join(r.split())
                    if len(r.split()) < 3:
                        return None
                # "Under 20 words" is asked for and not always kept.
                return trim(r, 24) if r else r

            fut = asyncio.run_coroutine_threadsafe(answer(), self.loop)
            fut.add_done_callback(_done)
            return True
        except Exception as e:  # noqa: BLE001
            print(f"[irc_bridge] AI dispatch failed: {e}")
            return False

    # Commands whose work lives on the Discord side. Until now these existed
    # only as Discord commands, so from IRC — where the room actually is — they
    # did nothing at all and were listed nowhere. The owner: "i dont see them in
    # .help did you update it or no".
    MEMORY_CMDS = ("find", "search", "tell", "memo", "stats", "activity",
                   "quote", "onthisday", "rewind", "backthen", "seen", "mood")

    NSFW_CMDS = ("nsfw", "boundaries",
                 "afterdark", "spicy", "tempt", "fantasy", "midnight", "desire")

    _TRIVIA_REVEAL = 30      # seconds to answer before the answer is shown
    _TRIVIA_GAP = 4          # pause between questions in a running session

    def _trivia_cancel_timer(self):
        t = self._trivia_timer
        if t is not None:
            try:
                t.cancel()
            except Exception:      # noqa: BLE001
                pass
            self._trivia_timer = None

    def _trivia_ask(self, irc_ch: str, question: str):
        self._trivia_cancel_timer()
        self._queue(irc_ch, f"\x02Trivia:\x03 {question}")
        self._trivia_timer = threading.Timer(self._TRIVIA_REVEAL, self._trivia_reveal, args=(irc_ch,))
        self._trivia_timer.daemon = True
        self._trivia_timer.start()

    def _trivia_reveal(self, irc_ch: str):
        """Nobody answered in time: show the answer, then move on (or stop)."""
        if not self._trivia.question():
            return
        self._queue(irc_ch, f"Time! The answer was \x02{self._trivia.answer_text()}\x02.")
        if self._trivia.running:
            self._trivia_timer = threading.Timer(
                self._TRIVIA_GAP, lambda: self._trivia_ask(irc_ch, self._trivia.next_question()))
            self._trivia_timer.daemon = True
            self._trivia_timer.start()
        else:
            self._trivia_channel = ""

    def _host_say(self, chan: str, text: str) -> None:
        """Never two unprompted lines in a row: if nobody spoke since the bots'
        last line, the host keeps quiet (2026-12-05: welcomes in a row, unanswered)."""
        last = list(self._recent.get(chan.lower(), ()))[-1:]
        if last and (str(last[0][0]).lower() == (self._nick or "").lower() or self.is_one_of_ours(last[0][0])):
            print(f"[host] {chan}: nobody answered our last line — not adding another", flush=True)
            return
        self._say_mirrored(chan, text)

    def _holds_ops(self, chan: str) -> bool:
        p = self._prefixes.get(f"{chan.lower()}|{(self._nick or '').lower()}", "") or ""
        return any(ch in p for ch in "~&@%")

    def _clapback_say(self, chan: str, nick: str, message: str, hit: dict) -> None:
        """A diss that answers what was actually said (owner, 2026-12-05: "they can
        clapback with disses too depending on what was said"); the canned line if
        the AI is slow or fails. Through _say_mirrored, so a slur never goes out."""
        if self.loop is None:
            self._say_mirrored(chan, hit["line"])
            return
        nsfw = self._nsfw.room_is_adult(chan)

        async def diss():
            from cogs.ai_cog import ask
            return await asyncio.wait_for(ask(
                f'{nick} just said this in the room, attacking {hit.get("who", "one of yours")}: "{str(message)[:300]}"\n'
                f"Clap back at {nick} with ONE sharp, witty roast that answers what they actually said. Under 18 "
                f"words, start with their name. {ROAST_RULE}" + ("" if nsfw else " This room is not adult: no swearing."),
                max_tokens=120, me=self._nick), 6.0)

        def done(f):
            try:
                line = " ".join(str(f.result() or "").split()).strip("\"'")
            except Exception:  # noqa: BLE001
                line = ""
            ok = line and len(line) <= 200 and not VICTIM_FRAMING.search(line)
            self._say_mirrored(chan, line if ok else hit["line"])
        asyncio.run_coroutine_threadsafe(diss(), self.loop).add_done_callback(done)

    # ── what people have said about themselves (owner, 2026-12-05) ───────
    def _facts(self):
        f = getattr(self, "_people_facts", None)
        if f is None:
            from utils.autofacts import Facts
            from utils.ownermemory import unseal
            try:
                raw = unseal(os.getenv("PEOPLE_FACTS", ""))
            except Exception as e:  # noqa: BLE001
                print(f"[facts] unreadable: {e}", flush=True)
                raw = ""
            f = self._people_facts = Facts(raw)
            print(f"[facts] remembering small things about {len(f.people)} people from earlier runs.", flush=True)
        return f

    def _noticer(self):
        n = self.__dict__.get("_noticer_obj")
        if n is None:
            from utils.aimemory import Noticer, groq_ask
            n = self.__dict__["_noticer_obj"] = Noticer(groq_ask, every=float(os.getenv("AUTOMEM_EVERY_MIN", "15")) * 60)
        return n

    def _hear_facts(self, chan: str, nick: str, message: str) -> None:
        try:
            people = [n.lstrip("~&@%+") for n in self.get_channel_nicks(chan)]
            # What she notices herself, by AI, every ~15 minutes (utils/aimemory.py).
            nt = self._noticer()
            nt.hear(nick, message)
            if nt.due() and os.getenv("AUTOMEM", "on").lower() not in ("0", "off", "false", "no"):
                def think():
                    try:
                        kept = nt.pass_(self._facts())
                        if kept:
                            print(f"[facts] noticed {len(kept)} thing(s) about {', '.join(sorted({n for n, _ in kept}))}", flush=True)
                    except Exception as e:  # noqa: BLE001
                        print(f"[facts] noticing failed: {e}", flush=True)
                threading.Thread(target=think, daemon=True).start()
            if self._facts().hear(nick, message, people) or self._facts().dirty:
                now = time.time()
                if now - getattr(self, "_facts_saved_at", 0.0) > 300:
                    self._facts_saved_at = now
                    self._facts().dirty = False
                    from utils.ownermemory import seal, github_saver
                    sealed = seal(self._facts().dumps())
                    if sealed:
                        def run():
                            try:
                                github_saver("PEOPLE_FACTS")(sealed)
                            except Exception as e:  # noqa: BLE001
                                print(f"[facts] not saved: {e}", flush=True)
                        threading.Thread(target=run, daemon=True).start()
        except Exception as e:  # noqa: BLE001 — never kill the reader
            print(f"[facts] {e}", flush=True)

    # ── brownie-point trivia (owner, 2026-12-05) ─────────────────────────
    def _board(self):
        b = getattr(self, "_quiz_board", None)
        if b is None:
            from utils.quiz import Board
            from utils.ownermemory import unseal
            try:
                raw = unseal(os.getenv("TRIVIA_SCORES", ""))
            except Exception as e:  # noqa: BLE001
                print(f"[quiz] scores unreadable: {e}", flush=True)
                raw = ""
            b = self._quiz_board = Board(raw)
        return b

    @property
    def _quiz(self):
        h = self.__dict__.get("_quiz_h")
        if h is None:
            from utils.quiz import Harvester
            from utils.ownermemory import unseal
            try:
                bank = json.loads(unseal(os.getenv("TRIVIA_BANK", "")) or "[]")
            except Exception as e:  # noqa: BLE001
                print(f"[quiz] learned questions unreadable: {e}", flush=True)
                bank = []
            h = self.__dict__["_quiz_h"] = Harvester(bank)
            print(f"[quiz] {len(h.bank)} question(s) learned from {_TRIVIA_SOURCE} in earlier runs.", flush=True)
        return h

    def _quiz_learn(self, nick: str, message: str) -> None:
        try:
            got = self._quiz.feed(nick, message)
            if got:
                print(f"[quiz] learned a question from {_TRIVIA_SOURCE} ({len(self._quiz.bank)} now)", flush=True)
                if self._quiz.added % 5 == 0:
                    self._quiz_save("bank")
        except Exception as e:  # noqa: BLE001
            print(f"[quiz] learn: {e}", flush=True)

    def _quiz_save(self, what: str) -> None:
        """Sealed to a repo variable in the background; reports why if it cannot."""
        from utils.ownermemory import seal, github_saver
        if what == "scores":
            name, value = "TRIVIA_SCORES", self._board().dumps()
        else:
            name, value = "TRIVIA_BANK", json.dumps(self._quiz.bank, separators=(",", ":"))
        sealed = seal(value)
        if not sealed:
            return                      # no MEMORY_KEY: kept for this run only
        def run():
            try:
                github_saver(name)(sealed)
            except Exception as e:  # noqa: BLE001
                print(f"[quiz] {name} not saved: {e}", flush=True)
        threading.Thread(target=run, daemon=True).start()

    def _quiz_tick(self) -> None:
        """Now and then, a random question in the main room — only when a few people
        are around and it is not a busy stretch. 40-90 minutes apart."""
        if os.getenv("TRIVIA_AUTO", "on").lower() in ("0", "off", "no", "false") or getattr(self, "_quiz_off", False):
            return
        now = time.time()
        due = getattr(self, "_quiz_next_at", 0.0)
        if not due:
            self._quiz_next_at = now + random.uniform(15, 40) * 60
            return
        if now < due or self._trivia.running or self._trivia_channel:
            return
        room = self._main_room()
        recent = [(w, m) for w, m in list(self._recent.get(room, ()))[-40:]]
        humans = {str(w).lower() for w, _ in recent[-25:] if not self.is_one_of_ours(w)
                  and str(w).lower() != (self._nick or "").lower()}
        busy = len(recent) >= 40 and len({str(w).lower() for w, _ in recent[-15:]}) >= 5
        self._quiz_next_at = now + random.uniform(40, 90) * 60
        if len(humans) < 3 or busy or not self._may_speak(room, "PRIVMSG"):
            return
        self._trivia_channel = room
        self._trivia_ask(room, self._trivia.one_off())

    def check_trivia_answer(self, irc_ch: str, nick: str, message: str):
        """Called for every room line while trivia is live in this channel."""
        if not self._trivia_channel or irc_ch.lower() != self._trivia_channel.lower():
            return
        winner = self._trivia.check(nick, message)
        if not winner:
            return
        self._trivia_cancel_timer()
        # Brownie points that last (utils/quiz.py), and praise for a top-3 climb.
        pts, old_rank, new_rank = self._board().award(winner)
        self._queue(irc_ch, f"\x02{winner}\x02 got it — {self._trivia.answer_text()}! +1 brownie point 🍫 ({pts} total"
                    + (f", #{new_rank} on the board" if new_rank <= 10 else "") + ")")
        praise = self._board().praise(winner, old_rank, new_rank)
        if praise:
            threading.Timer(2.5, lambda: self._say_mirrored(irc_ch, praise)).start()
        self._quiz_save("scores")
        if self._trivia.running:
            self._trivia_timer = threading.Timer(
                self._TRIVIA_GAP, lambda: self._trivia_ask(irc_ch, self._trivia.next_question()))
            self._trivia_timer.daemon = True
            self._trivia_timer.start()
        else:
            self._trivia_channel = ""

    TRIVIA_CMDS = ("trivia", "points", "top")

    # ── The owner's switches (2026-12-22) ─────────────────────────────────────
    _ROOM_ARG_NATIVE = {"join", "part", "follow", "unfollow", "topic", "invite", "ircjoin", "ircleave"}
    SWITCH_CMDS = ("off", "on", "autoai")

    def _is_main_mod(self, nick: str) -> bool:
        """The owner, configured owners, or an operator of OUR rooms — never an op
        of some other room she sits in."""
        from shared_cmds import is_strict_owner
        if is_strict_owner(nick):
            return True
        return any(self.has_prefix(r, nick) for r in self._home_rooms())

    def _room_for_command(self, target: str, nick: str, text: str):
        """`.cmd #room …` — any command, for another room, from any room (owner,
        2026-12-22). Answers still go privately to whoever typed it."""
        parts = text[len(config.PREFIX):].split()
        if len(parts) >= 2 and parts[1].startswith("#") and parts[0].lower() not in self._ROOM_ARG_NATIVE \
                and self._is_main_mod(nick):
            room = parts[1]
            print(f"[cmd] {nick} {config.PREFIX}{parts[0]} for {room}", flush=True)
            self.__dict__["_room_given"] = room
            return room, config.PREFIX + " ".join([parts[0]] + parts[2:])
        self.__dict__["_room_given"] = ""
        return target, text

    def try_switch_command(self, irc_ch: str, nick: str, text: str, only_switches: bool = False) -> bool:
        """`.off` / `.on` (the whole bot, or `.off #room`) and `.autoai [#room] on|off`."""
        if not text.startswith(config.PREFIX):
            return False
        if only_switches:
            irc_ch, text = self._room_for_command(irc_ch, nick, text)
        parts = text[len(config.PREFIX):].split()
        if not parts or parts[0].lower() not in self.SWITCH_CMDS:
            return False
        cmd = parts[0].lower()
        if not self._is_main_mod(nick):
            self._notice(nick, "Only the owner and main mods can do that.")
            return True
        room = self.__dict__.get("_room_given", "")
        sw = self._switches
        sw.bypass = True
        try:
            if cmd in ("off", "on"):
                sw.set_off(cmd == "off", room)
                if room:
                    self._notice(nick, f"On again in {room}." if cmd == "on"
                                 else f"Off in {room}: I won't say or do anything there until .on {room}.")
                else:
                    self._notice(nick, "On again — back to normal everywhere." if cmd == "on"
                                 else "Off everywhere: no chat, no moderation, no relay, nothing, until someone with access types .on.")
                print(f"[switch] {nick} .{cmd}{' ' + room if room else ''}", flush=True)
                return True
            sub = parts[1].lower() if len(parts) > 1 else "status"
            if sub == "on":
                if not self._is_ours_room(irc_ch):
                    self._notice(nick, f"Auto AI runs in my own rooms ({', '.join(sorted(self._home_rooms()))}).")
                    return True
                sw.set_auto(irc_ch, True)
                self._ai_disabled_rooms.discard(irc_ch.lower())
                try:
                    st = self._host.on(irc_ch)
                    if isinstance(st, dict):
                        st["lively"] = True
                except Exception as e:  # noqa: BLE001
                    print(f"[autoai] host on: {e}", flush=True)
                self._notice(nick, f"Auto AI ON in {irc_ch}: I'll join in on what people say, start things when it "
                                   f"goes quiet and welcome newcomers. .autoai {irc_ch} off to stop.")
            elif sub == "off":
                sw.set_auto(irc_ch, False)
                st = getattr(self._host, "rooms", {}).get(irc_ch.lower())
                if isinstance(st, dict):
                    st["lively"] = False
                self._notice(nick, f"Auto AI OFF in {irc_ch}: I answer when spoken to, nothing more.")
            else:
                on = sw.auto(irc_ch)
                self._notice(nick, f"Auto AI is {'ON' if on else 'OFF'} in {irc_ch}"
                                   + (f" — {self._autoai.status(irc_ch)}." if on else "."))
            print(f"[autoai] {nick} .autoai {irc_ch} {sub}", flush=True)
            return True
        finally:
            sw.bypass = False

    def _maybe_join_in(self, room: str, nick: str, message: str) -> None:
        """.autoai: join in on an open line said to the room (utils/autoai.py)."""
        try:
            if not self._switches.auto(room) or room.lower() in self._ai_disabled_rooms:
                return
            if self.is_one_of_ours(nick) or self._is_ours_nick(nick) or re.search(r"serv$|^chanbot$|^cloudbot$|^britty$|^trivia", nick, re.I) \
                    or is_minor(nick):
                return
            # DarkClaw takes it when she is in the room: one of us joining in is enough.
            present = self._nicks.get(room.lower(), set())
            if any(self.is_one_of_ours(n) for n in present if n.lower() != (self._nick or "").lower()) and random.random() < 0.5:
                return
            buf = list(self._recent.get(room.lower(), []))
            since = 0
            for n, _m in reversed(buf[:-1]):
                if n.lower() == (self._nick or "").lower() or self.is_one_of_ours(n):
                    break
                since += 1
            ours_at = self.__dict__.get("_ours_at", {}).get(room.lower(), 0.0)
            first = message.split()[0].strip(":,").lower() if message.split() else ""
            # Aimed at someone: their name first, whether from the member list or
            # someone who has just spoken (a nick list can lag a fresh join).
            people = {p.lower() for p in present} | {n.lower() for n, _m in buf[-30:]}
            people.discard((self._nick or "").lower()); people.discard(nick.lower())
            aimed = first in people or any(len(first) >= 4 and p.startswith(first) for p in people)
            why = self._autoai.decide(room, message, aimed_elsewhere=aimed, last_ours_at=ours_at,
                                      human_lines_since_ours=since if ours_at else 99)
            if not why:
                return
            from utils.autoai import JOIN_NOTE
            self._autoai.joined(room)
            print(f"[autoai] joining in on {nick} in {room} ({why})", flush=True)
            self.ask_luna(room, nick, message, note=JOIN_NOTE)
        except Exception as e:  # noqa: BLE001 — never kill the reader
            print(f"[autoai] {e}", flush=True)

    def try_trivia_command(self, irc_ch: str, nick: str, text: str) -> bool:
        from shared_cmds import is_irc_owner
        body = text[len(config.PREFIX):] if text.startswith(config.PREFIX) else ""
        parts = body.split()
        if not parts or parts[0].lower() not in self.TRIVIA_CMDS:
            return False
        arg = parts[1].lower() if len(parts) > 1 else ""
        cmd = parts[0].lower()
        # Brownie points (utils/quiz.py): .top for the board, .points [nick] for one person.
        if cmd == "top":
            self._queue(irc_ch, self._board().top())
            return True
        if cmd == "points":
            who = parts[1] if len(parts) > 1 else nick
            r = self._board().rank_of(who)
            pts = self._board().scores.get(who.lower(), [who, 0])[1]
            self._queue(irc_ch, f"{who}: {pts} brownie point{'s' if pts != 1 else ''} 🍫" + (f", #{r} on the board" if r else ""))
            return True
        # .trivia auto on|off — the random questions in the main room (owner only).
        if arg == "auto":
            if not is_irc_owner(nick, self, irc_ch):
                return True
            sw = parts[2].lower() if len(parts) > 2 else ""
            if sw in ("on", "off"):
                self._quiz_off = sw == "off"
            self._notice(nick, f"Random trivia in the room is {'off' if getattr(self, '_quiz_off', False) else 'on'}. "
                               f"{len(self._quiz.bank)} question(s) learned from {_TRIVIA_SOURCE} so far.")
            return True
        # on/off run a whole session and are operator-only (they make the bot
        # talk repeatedly); a bare .trivia is one question anyone may ask.
        if arg in ("on", "start", "off", "stop"):
            if not is_irc_owner(nick, self, irc_ch):
                self._notice(nick, "Starting or stopping a trivia session is for operators.")
                return True
            if arg in ("on", "start"):
                self._trivia_channel = irc_ch
                self._trivia_ask(irc_ch, self._trivia.start())
            else:
                self._trivia_cancel_timer()
                msg = self._trivia.stop()
                self._trivia_channel = ""
                self._queue(irc_ch, msg)
            return True
        # bare .trivia — one question, no session, no leaderboard
        if self._trivia.running:
            self._notice(nick, "A trivia session is already running here — just answer.")
            return True
        self._trivia_channel = irc_ch
        self._trivia_ask(irc_ch, self._trivia.one_off())
        return True

    _AI_TOGGLE_ARGS = {"on", "off", "status"}

    def try_host_command(self, irc_ch: str, nick: str, text: str) -> bool:
        """`.host on | off | status` — host this room (operators only).

        Accepted as `host` or `.host` after the prefix, so `.host` works
        whether the prefix is `$` or `$$`.
        """
        from shared_cmds import is_irc_owner
        body = text[len(config.PREFIX):].strip() if text.startswith(config.PREFIX) else ""
        parts = body.split()
        if not parts or parts[0].lower().lstrip("$.") != "host" or not irc_ch.startswith("#"):
            return False
        if not is_irc_owner(nick, self, irc_ch):
            self._notice(nick, "Only operators can switch host mode.")
            return True
        if not self._is_home_room(irc_ch):
            self._notice(nick, "Host mode runs in my home rooms only.")
            return True
        sub = parts[1].lower() if len(parts) > 1 else "status"
        if sub == "on":
            # Invitations come ONLY from a room named here — never from the
            # rooms she already sits in, which inviting out of could get her
            # banned from (owner, 2026-11-28).
            named = parts[2] if len(parts) > 2 else ""

            def _usable(room: str) -> bool:
                low = room.lower()
                return (room.startswith("#") and low != irc_ch.lower() and not self._is_home_room(room)
                        and low not in {r.lower() for r in self._shadow}
                        and low != (TRUST_CHANNEL or "").lower())
            if named and not _usable(named):
                self._notice(nick, f"{named} can't be the invite room — it must be another room, "
                                   "not one of my home, shadow or trust rooms.")
                return True
            # Default (owner, 2026-11-28): #allindiachat.com only, unless a room
            # is named. LUNA_HOST_SOURCE changes the default.
            default = os.getenv("LUNA_HOST_SOURCE", "#allindiachat.com")
            rooms = [named] if named else [r.strip() for r in default.split(",")
                                           if r.strip() and _usable(r.strip())]
            source = ",".join(rooms)
            # Join the ones she is not in, two seconds apart — ten JOINs at once
            # would trip her own flood shield and be dropped.
            missing = [r for r in rooms if not self.is_nick_in_channel(self._nick, r)]
            for i, r in enumerate(missing):
                threading.Timer(2.0 * i, lambda r=r: self._raw(f"JOIN {r}")).start()
            self._host.on(irc_ch, source)
            if irc_ch.lower() == (self._mood_room or "").lower():
                self._mood.manual(True)
            self._notice(nick, f"Host mode ON in {irc_ch}: I greet newcomers, break quiet moments with an "
                               "icebreaker, ask DarkClaw for a song every half hour or so while people talk, "
                               "and stay quiet while the chat flows. "
                               + (f"Inviting 1-2 people every 6-12 min while the room talks, from "
                                  f"{len(rooms)} room(s): {', '.join(rooms)}. "
                                  if source else "Not inviting — no recruit rooms set; name one: .host on #room. ")
                               + ".host off to stop.")
            print(f"[host] {nick} turned host mode on in {irc_ch}", flush=True)
        elif sub == "off":
            self._host.off(irc_ch)
            if irc_ch.lower() == (self._mood_room or "").lower():
                self._mood.manual(False)
            self._notice(nick, f"Host mode OFF in {irc_ch}.")
            print(f"[host] {nick} turned host mode off in {irc_ch}", flush=True)
        else:
            self._notice(nick, self._host.status(irc_ch))
        return True

    def _host_join_sources(self) -> None:
        """Be in every room host mode invites from. Switching on at login never
        ran the JOIN that .host on sends, so she sat outside #allindiachat.com
        and invited nobody for fifteen minutes. One JOIN per room per 10 min."""
        now = time.time()
        tried = self.__dict__.setdefault("_host_join_tried", {})
        rooms = [r for st in list(self._host.rooms.values()) for r in (st.get("source") or "").split(",") if r]
        # The shadow rooms too, unless the room refused us (ban / invite-only).
        rooms += [r for r in sorted(self._shadow) if r.lower() not in getattr(self, "_locked_out", {})]
        for room in dict.fromkeys(rooms):
            if self._staying_out(room) or self._switches.off:
                continue
            if self.is_nick_in_channel(self._nick, room) or now - tried.get(room.lower(), 0) < 600:
                continue
            tried[room.lower()] = now
            print(f"[host] joining {room} (invite source / shadow room)", flush=True)
            self._raw(f"JOIN {room}")

    def _paced_invite(self, nick: str, chan: str) -> None:
        """INVITE, one every HOST_INVITE_GAP_SEC (default 20s). 1.5s apart was
        safe for the server but not for the room: invite-notify shows every
        INVITE to the ops, and 15 in 21 seconds (Nightjar14, 2026-11-30 18:25)
        flooded their screens. Same spacing as DarkClaw (INVITE_GAP_SEC)."""
        now = time.time()
        # 2026-12-04 owner: one every 5 seconds while the room is quiet (host.invite_step).
        gap = max(1.5, float(os.getenv("HOST_INVITE_GAP_SEC", "5") or 5))
        at = max(now, getattr(self, "_invite_next_at", 0.0))
        if at - now > 40 * gap:
            print(f"[host] invite queue full — skipped {nick}", flush=True)
            return
        self._invite_next_at = at + gap
        threading.Timer(at - now, lambda: self._raw(f"INVITE {nick} {chan}")).start()

    def _dj_in(self, irc_ch: str) -> str:
        """DarkClaw's current nick in this room (any of our bots that is not us)."""
        me = (self._nick or "").lower()
        with self._nicks_lock:
            here = list(self._nicks.get(irc_ch.lower(), set()))
        for n in here:
            bare = n.lstrip("~&@%+")
            if bare.lower() != me and self.is_one_of_ours(bare):
                return bare
        return ""

    def _is_ours_nick(self, n: str) -> bool:
        return str(n).lower() == (self._nick or "").lower() or self.is_one_of_ours(n)

    def _autovoice_tick(self) -> None:
        """Every 3 min at most: maybe one witty voice clip to someone talking."""
        now = time.time()
        if now - self._autovoice_at < 180 or self.loop is None:
            return
        self._autovoice_at = now
        room = self._main_room()
        mine = self._prefixes.get(f"{room}|{(self._nick or '').lower()}", "") or ""
        if not any(x in mine for x in "~&@"):
            return                                   # no ops yet: nothing extra
        here = {n.lstrip("~&@%+").lower() for n in self.get_channel_nicks(room)}
        owners = {x.strip().lower() for x in os.getenv("LUNA_OWNERS_IRC", "").split(",") if x.strip()}
        from utils.nickrules import is_minor
        sere = getattr(self, "_serenade", None)
        if sere is None:
            sere = self._serenade = Serenade()
        if sere.want_load() and self.bot is not None:
            asyncio.run_coroutine_threadsafe(sere.load(self.bot), self.loop)
        # Only to someone she has actually been chatting with in the last 10 minutes
        # (2026-12-05, room record: unasked clips to random newcomers).
        convo = getattr(self, "_convo", {})
        chatting = lambda n: n.lower() in convo and time.time() - convo[n.lower()][1] < 600  # noqa: E731
        target = self._autovoice.pick(lambda n: n.lower() not in here or n.lower() in owners or not chatting(n)
                                      or bool(re.match(r"^(vikram|vampire)", n, re.I)) or self._is_ours_nick(n)
                                      or is_minor(n) or bool(re.search(r"serv$|^chanbot$|^cloudbot$", n, re.I)))
        if not target:
            return
        self._autovoice.busy = True
        nick = target["nick"]

        song = sere.ready()

        async def run():
            if song:                                 # the owner's own recording
                return sere.line(nick), await post_bytes(sere.data, sere.name, sere.type)
            line = ""
            try:
                from cogs.ai_cog import ask
                line = tidy_voice(await ask(AutoVoice.prompt(nick, target["said"]), max_tokens=60, me=self._nick), nick)
            except Exception:  # noqa: BLE001
                line = ""
            line = line or self._autovoice.canned(nick)
            # Her clips are SPOKEN in Hindi, by Swara (owner, 2026-12-04: "the hindi
            # bot is still sending english voices on its own"). A ready-made Hindi
            # line if the rewrite fails — never Neerja's English for her own clip.
            from utils.autovoice import to_hindi_speech
            spoken = await to_hindi_speech(line) or self._autovoice.canned_hindi(nick)
            return line, await make_clip(spoken)

        def done(f):
            self._autovoice.busy = False
            try:
                line, clip = f.result()
            except Exception as e:  # noqa: BLE001
                self._autovoice.sent_to("")          # back off a whole gap, never hammer
                if not self._autovoice.failed_logged:
                    self._autovoice.failed_logged = True
                    print(f"[autovoice] failed: {e}", flush=True)
                return
            if nick.lower() not in {n.lstrip("~&@%+").lower() for n in self.get_channel_nicks(room)}:
                return                               # left while it was being made
            self._autovoice.sent_to(nick)
            if song:
                sere.sent = True
                self._say_audio(room, f"{line} {clip['url']}", clip)
            else:
                self._say_audio(room, f"🔊 {nick} {clip['url']}", clip)
            self._autovoice.note(self._nick, "🔊", True)
            print(f"[autovoice] to {nick}: {line[:80]}", flush=True)

        asyncio.run_coroutine_threadsafe(run(), self.loop).add_done_callback(done)

    # ── .find <nick>: ask the SERVER, not just her memory ─────────────────────
    # Owner 2026-11-30: ".find vikram_" answered with a text search, because her
    # index only knows people seen since her last restart. "it should also be
    # able to find the ip from the nick name and try to find if the person was
    # using any other nick in the same ip". So: WHOIS (online) or WHOWAS (left)
    # gives the host; WHO on that host lists who is on it now; her index and the
    # Discord join log give who used it before.
    _LOOKUP_WAIT = 6.0

    def _lookup_numeric(self, line: str) -> None:
        q = getattr(self, "_lookups", None)
        if not q:
            return
        m = re.match(r"^:\S+\s+(311|314|352|401|406|315|318|369|330|307)\s+\S+\s+(.*)", line)
        if not m:
            return
        code, p = m.group(1), m.group(2).split()
        if not p:
            return
        if code in ("330", "307") and p[0].lower() in q:
            # 330 "<nick> <account> :is logged in as" / 307 ":is a registered nick"
            q[p[0].lower()]["account"] = p[1] if code == "330" and len(p) > 1 else p[0]
        elif code in ("311", "314") and len(p) >= 3 and p[0].lower() in q:
            e = q[p[0].lower()]
            e["host"], e["was"], e["user"] = p[2].lower(), code == "314", p[1]
            try:
                self._identity.record(p[0], f"{p[1]}@{p[2]}")
            except Exception:  # noqa: BLE001
                pass
        elif code == "352" and len(p) >= 5:
            # WHO #room reply: chan user host server nick ... — learn every host
            try:
                self._identity.record(p[4], f"{p[1]}@{p[2]}", p[0])
            except Exception:  # noqa: BLE001
                pass
            for e in q.values():
                if e.get("who") and p[2].lower() == e["who"]:
                    e["online"].add(p[4])
        elif code in ("401", "406", "318", "369") and p[0].lower() in q:
            q[p[0].lower()]["done_" + ("whowas" if code in ("406", "369") else "whois")] = True
        elif code == "315":
            for e in q.values():
                e.get("who_left", set()).discard(p[0].lower())
                if e.get("who") and not e.get("who_left"):
                    e["who_done"] = True

    async def _await_flag(self, e: dict, *keys: str) -> None:
        end = time.time() + self._LOOKUP_WAIT
        while time.time() < end and not any(e.get(k) for k in keys):
            await asyncio.sleep(0.2)

    async def _server_identity(self, nick: str) -> dict:
        """{host, user, online: [others on that host now], was: offline?, account}."""
        if not hasattr(self, "_lookups"):
            self._lookups = {}
        k = nick.lower()
        e = self._lookups[k] = {"host": "", "user": "", "online": set(), "who": "", "was": False, "account": ""}
        try:
            self._raw(f"WHOIS {nick}")
            await self._await_flag(e, "host", "done_whois")
            if not e["host"]:
                self._raw(f"WHOWAS {nick} 1")
                await self._await_flag(e, "host", "done_whowas")
            if not e["host"]:
                return {"host": "", "user": "", "online": [], "was": False, "account": ""}
            # WHO on a host answers nothing for a non-operator (probed live
            # 2026-11-30), so ask WHO for each room she is in: that lists
            # everyone there with their host.
            rooms = [r for r in self._joined_rooms() if r.startswith("#")][:8]
            e["who_left"] = {r.lower() for r in rooms}
            e["who"] = e["host"]
            for r in rooms:
                self._raw(f"WHO {r}")
            if rooms:
                await self._await_flag(e, "who_done")
            others = sorted(n for n in e["online"] if n.lower() != k)
            return {"host": e["host"], "user": e["user"], "online": others,
                    "was": e["was"], "account": e["account"]}
        finally:
            self._lookups.pop(k, None)

    # Owner 2026-11-30: ".find" gave a wall of log lines ("too much information,
    # keep the important things only"), went to the room, and anyone with ops
    # could look up a regular. Now: one short line, by NOTICE to whoever asked,
    # and trusted / registered / whitelisted people only for owners and admins.
    def _find_admin(self, nick: str, chan: str) -> bool:
        from shared_cmds import is_strict_owner
        if is_strict_owner(nick):
            return True
        key = f"{str(chan).lower()}|{str(nick).lower()}"
        with self._nicks_lock:
            pfx = self._prefixes.get(key) or ""
        return bool(re.search(r"[~&]", pfx))      # founder or admin, not @ / %

    def _find_protected(self, nick: str, user: str, host: str, account: str) -> str:
        """Why `nick` may not be looked up by an ordinary operator, or ''."""
        n = str(nick or "").lower()
        if not n:
            return ""
        white = {x.strip().lower() for x in os.getenv("LUNA_WHITELIST_IRC", "").split(",") if x.strip()}
        if n in white or (account and account.lower() in white):
            return "whitelisted"
        if self.is_trusted(n) or (account and account.lower() in self._trusted):
            return "trusted"
        if host:
            ident = f"{n}!{user or '*'}@{host}".lower()
            masks = [m.strip().lower() for m in os.getenv("TRUSTED_MASKS", "").split(",") if m.strip()]
            if any(fnmatch(ident, m) for m in masks + [t for t in self._trusted if "@" in t]):
                return "trusted"
        if account:
            return "registered"
        return ""

    def _nicks_on_host(self, host: str, exact: bool = True) -> list:
        idx, h = self._identity, str(host or "").lower().lstrip("*!@").split("@")[-1]
        if not h:
            return []
        hosts = [h] if exact else [x for x in idx.by_host if h in x][-6:]
        seen = {}
        for x in hosts:
            for n, t in idx.by_host.get(x, {}).items():
                seen[n] = max(t, seen.get(n, 0))
        return [idx.display.get(n, n) for n in sorted(seen, key=seen.get, reverse=True)]

    async def _owner_find(self, cog, q: str, asker: str = "", chan: str = "") -> str:
        q = q.strip()
        is_host = bool(re.search(r"[.:@*/]", q))
        srv = {"host": "", "user": "", "online": [], "was": False, "account": ""}
        if q and not is_host:
            srv = await self._server_identity(q)
        host = srv["host"]
        if not host and not is_host:                 # offline and gone from WHOWAS
            known = self._identity.by_nick.get(q.lower(), {})
            host = max(known, key=known.get) if known else ""
        seen, logged_in = "", False
        if hasattr(cog, "irc_last_seen") and not is_host:
            seen, logged_in = await cog.irc_last_seen(q, self._joinlog_channel())
        account = srv["account"] or ("(join log)" if logged_in else "")

        # Who may see this answer.
        if not self._find_admin(asker, chan):
            if is_host:
                names = self._nicks_on_host(q, exact=False)
                why = next((w for w in (self._find_protected(x, "", "", "") for x in names) if w), "")
            else:
                why = self._find_protected(q, srv["user"], host, srv["account"])
                if not why and account:
                    why = "registered"
            if why:
                return f"{q} is {why} — only the owner or an admin can look them up."

        if is_host:
            names = self._nicks_on_host(q, exact=False)
            if not names:
                return f"I have no nicks on a host matching {q}."
            return f"{q}: nicks seen on it — " + ", ".join(names[:12])

        if not host:
            text = await cog.irc_find(q)
            return f"{q}: not on the server and I have no host for them. Text matches: {text}"
        others = [n for n in dict.fromkeys(srv["online"] + self._nicks_on_host(host))
                  if n.lower() != q.lower()]
        status = "offline" if srv["was"] or not srv["host"] else "online"
        reg = "registered" if account else "unregistered"
        parts = [f"{q} ({status}, {reg}) — host {host}",
                 "other nicks: " + (", ".join(others[:10]) if others else "none")]
        if seen:
            parts.append("last: " + seen)
        return " · ".join(parts)

    def _say_audio(self, room: str, text: str, clip: dict) -> None:
        """A voice link the web chat plays in place: its +kiwiirc.com/fileuploader
        tag marks the first link as audio (all its own upload button adds).
        Plain link when the server did not ACK message-tags."""
        tag = ""
        if getattr(self, "_cap_tags", False) and clip.get("type"):
            tag = "@+kiwiirc.com/fileuploader=" + json.dumps(
                {"size": clip.get("size", 0), "type": clip["type"]}, separators=(",", ":")) + " "
        self._raw(f"{tag}PRIVMSG {room} :{text}")

    def _host_ai(self, prompt: str, done) -> None:
        """One short icebreaker line from the model, delivered to done()."""
        if self.loop is None:
            raise RuntimeError("no event loop")
        from cogs.ai_cog import ask
        fut = asyncio.run_coroutine_threadsafe(ask(prompt, max_tokens=80, me=self._nick), self.loop)

        def _cb(f):
            try:
                done(f.result())
            except Exception:  # noqa: BLE001
                done(None)
        fut.add_done_callback(_cb)

    def try_ai_toggle_command(self, irc_ch: str, nick: str, text: str) -> bool:
        """`$AI on | off | status` — per-room AI toggle (feature #25).

        Only intercepts `.ai on`, `.ai off`, `.ai status` (and `.aion`/`.aioff`
        shortcuts). Any OTHER second word — `.ai hello` etc — falls through so
        the existing `.ai <prompt>` ask-Luna command still works. Operators
        only for the toggle itself.
        """
        from shared_cmds import is_irc_owner
        if not text.startswith(config.PREFIX):
            return False
        body = text[len(config.PREFIX):].strip()
        parts = body.split()
        if not parts:
            return False
        cmd = parts[0].lower()
        arg = parts[1].lower() if len(parts) > 1 else ""
        # Shortcuts: .aion / .aioff always toggle. .ai <arg> only intercepts
        # when the arg is on/off/status — otherwise the existing .ai <prompt>
        # ask-Luna command takes it.
        if cmd not in ("ai", "aion", "aioff"):
            return False
        if cmd == "ai" and arg not in self._AI_TOGGLE_ARGS and arg != "":
            return False  # not a toggle; let .ai <prompt> handle it
        if cmd == "ai" and not arg:
            # Bare `.ai` with no args is ambiguous. Keep it as the existing
            # ask-Luna command (which handles empty prompt itself) rather than
            # hijack it to show toggle status. Owner can type `.ai status`.
            return False
        from shared_cmds import is_strict_owner
        if not is_strict_owner(nick):
            self._notice(nick, "Owner only.")
            return True
        # ".ai on #room" works from anywhere (owner, 2026-11-29). Outside the main
        # room it is also the SPEAK switch.
        target = parts[2] if len(parts) > 2 and parts[2].startswith("#") else irc_ch
        ch = target.lower()
        main = ch == self._main_room()
        if cmd == "aion" or arg == "on":
            self._ai_disabled_rooms.discard(ch)
            if not main:
                self._speak_rooms.add(ch)
            self._save_ai_state()
            self._notice(nick, f"AI in {target}: ON" + ("" if main else " — I may now speak there."))
            return True
        if cmd == "aioff" or arg == "off":
            self._ai_disabled_rooms.add(ch)
            self._speak_rooms.discard(ch)
            self._save_ai_state()
            self._notice(nick, f"AI in {target}: OFF" + ("" if main else " — silent there again."))
            return True
        if arg == "status":
            is_on = ch not in self._ai_disabled_rooms
            speaks = main or ch in self._speak_rooms
            self._notice(nick, f"AI in {target}: {'ON' if is_on else 'OFF'}; "
                               f"{'I speak there' if speaks else 'silent there'}. "
                               f"{config.PREFIX}ai on|off [#room]")
            return True
        return False

    def _main_room(self) -> str:
        """The one room she always speaks in: the first of IRC_CHANNEL."""
        return ((config.IRC_CHANNEL or "#batcave").split(",")[0].strip() or "#batcave").lower()

    def _save_ai_state(self) -> None:
        try:
            import json as _json
            p = pathlib.Path(os.getenv("AI_STATE_PATH") or
                             pathlib.Path(__file__).parent.parent / "ai_room_state.json")
            p.write_text(_json.dumps({"disabled": sorted(self._ai_disabled_rooms),
                                      "speak": sorted(getattr(self, "_speak_rooms", set())),
                                      "nsfw": (self._nsfw.toggled_rooms() if getattr(self, "_nsfw", None) else [])}))
        except Exception as e:            # noqa: BLE001
            print(f"[irc_bridge] AI state save failed: {e}", flush=True)

    def try_nsfw_command(self, irc_ch: str, nick: str, text: str) -> bool:
        """Adult mode: opt-in, disclosed in the topic, consent on both sides.
        Only runs in channels; a PM cannot make a room adult."""
        from shared_cmds import is_irc_owner
        body = text[len(config.PREFIX):] if text.startswith(config.PREFIX) else ""
        parts = body.split()
        if not parts or parts[0].lower() not in self.NSFW_CMDS:
            return False
        cmd = parts[0].lower()
        arg = parts[1].lower() if len(parts) > 1 else ""

        # .nsfw on|off — operators only, and it changes the room's topic, so it
        # is the most gated of the lot.
        if cmd == "nsfw":
            if not is_irc_owner(nick, self, irc_ch):
                return True                              # silent for non-ops
            if arg not in ("on", "off"):
                self._notice(nick, f"{config.PREFIX}nsfw on  ·  {config.PREFIX}nsfw off")
                return True
            # Never touches the topic (owner, 2026-11-29): the daily topic already
            # shows "NSFW on/off", and a descriptive topic change was unwanted.
            changed = self._nsfw.set_room(irc_ch, arg == "on")
            if changed:
                self._save_ai_state()
            self._notice(nick, f"NSFW {arg} in {irc_ch}" + ("" if changed else " (it already was)") + ".")
            return True

        # The opt-OUT. Entering the disclosed room is the agreement, so there is
        # no opt-in step; this is the "leave me out" that always works.
        if cmd == "boundaries":
            if arg in ("off", "back", "on"):
                self._nsfw.opt_in(nick)
                self._notice(nick, "Welcome back — you can be involved again.")
            else:
                self._nsfw.opt_out(nick)
                self._notice(nick, "Done — I won't involve you. .boundaries off to change your mind.")
            return True

        # An action line. The gate lives in nsfw.line(); we only route.
        target = parts[1] if len(parts) > 1 else ""
        line, refusal = self._nsfw.line(cmd, irc_ch, nick, target)
        if refusal:
            self._notice(nick, refusal)
        elif line:
            # Into the room (it is roleplay for the room), subject to the same
            # mod-only-speech gate as everything else.
            self._queue(irc_ch, line)
        return True

    FOLLOW_CMDS = ("follow", "unfollow", "following", "part", "leave", "join")

    def try_follow_command(self, irc_ch: str, nick: str, text: str) -> bool:
        """.follow / .unfollow / .following — steer which rooms Luna sits in.

        Operators only. Making a bot join arbitrary rooms is a way to point it
        wherever you like, so this is gated the same way .mod is, and it acts
        only on rooms the caller names — never on rooms it went looking for.
        """
        from shared_cmds import is_irc_owner
        body = text[len(config.PREFIX):] if text.startswith(config.PREFIX) else ""
        parts = body.split()
        if not parts or parts[0].lower() not in self.FOLLOW_CMDS:
            return False
        cmd = parts[0].lower()
        if not is_irc_owner(nick, self, irc_ch):
            return True                              # silently ignore non-ops, as .mod does
        if cmd == "following":
            rooms = ", ".join(sorted(self._follow)) or "(none)"
            state = "on" if self._follow_on else "off (IRC_FOLLOW is not set)"
            self._notice(nick, f"In (followed): {rooms}. Following is {state}. "
                               f"{config.PREFIX}part #room to leave one.")
            return True
        if len(parts) < 2 or not parts[1].lstrip("#"):
            self._notice(nick, f"{config.PREFIX}{cmd} #room")
            return True
        room = parts[1]
        r = room if room.startswith("#") else f"#{room}"
        # Leaving (unfollow/part/leave) always works — no need for follow-mode —
        # because "get her out of this room" should never depend on a feature
        # flag. Only JOINING via .follow needs follow-mode on.
        if cmd in ("unfollow", "part", "leave"):
            if self.follow_remove(room):
                self._notice(nick, f"Left {r}.")
            else:
                self._notice(nick, f"{r} is a bridged relay room — leaving it would "
                                   f"kill the relay, so I keep it. Unbridge it first if you mean it.")
            return True
        # ".join #room" (owner, 2026-12-04: "both bots has .join ,join right?"):
        # an owner's direct order, so it does not wait for follow-mode. It is
        # remembered like a followed room and left with .part.
        if cmd == "join":
            # The owner's own choice overrides a stay-out (kick or ban).
            if self._stay_out_map().pop(room.lower(), None):
                try:
                    self._switches.stay_out.pop(room.lower(), None); self._switches.persist()
                except Exception:  # noqa: BLE001
                    pass
            self.follow_add(room)
            self._notice(nick, f"Joining {r}. {config.PREFIX}part {r} to leave; {config.PREFIX}ai on {r} lets me talk there.")
            return True
        # cmd == "follow"
        if not self._follow_on:
            self._notice(nick, "Following is off — set IRC_FOLLOW to turn it on.")
            return True
        self.follow_add(room)
        self._notice(nick, f"Following {r}.")
        return True

    OWNERMEM_CMDS = ("remember", "forget", "memory")

    def _memory(self):
        m = getattr(self, "_owner_memory", None)
        if m is None:
            from utils.ownermemory import OwnerMemory, github_saver
            from utils.regulars import note_for

            def known(w: str) -> bool:
                with self._nicks_lock:
                    rooms = list(self._nicks.values())
                return any(w == n.lstrip("~&@%+").lower() for r in rooms for n in r) or bool(note_for(w))
            m = self._owner_memory = OwnerMemory(load=lambda: os.getenv("OWNER_MEMORY", ""), save=github_saver(),
                                                 is_known=known, log=lambda x: print(x, flush=True))
            print(f"[memory] {len(m.entries)} thing(s) the owner told me, from earlier runs.", flush=True)
        return m

    def try_owner_memory(self, irc_ch: str, nick: str, text: str) -> bool:
        """The owner telling her to remember or do something (owner, 2026-12-04):
        ".remember x", ".forget x", ".memory" (a summary in the trust room), or by
        name: "Avni remember ruchi likes old songs", "Avni from now on ...".
        Acknowledged privately; saved sealed (utils/ownermemory.py)."""
        from shared_cmds import is_irc_owner
        p = config.PREFIX
        body = text[len(p):] if text.startswith(p) and not text.startswith(p * 2) else ""
        cmd = body.split()[0].lower() if body.split() else ""
        mine = [n for n in {(self._nick or "").lower(), config.IRC_NICK.lower()} if n]
        by_name = not cmd and any(re.search(rf"(^|[^a-z0-9_]){re.escape(n)}([^a-z0-9_]|$)", text.lower()) for n in mine)
        if cmd not in ("remember", "forget", "memory") and not by_name:
            return False
        if not is_irc_owner(nick, self, irc_ch):
            return cmd in ("remember", "forget", "memory")      # silently ignore non-owners' memory commands
        mem = self._memory()
        if cmd == "memory":
            in_trust = irc_ch.lower() == (TRUST_CHANNEL or "").lower()
            nt = self._noticer()
            auto = f"Auto-memory: {len(self._facts().people)} people remembered." + (
                " Latest: " + "; ".join(f"{n} — {f}" for n, f, _ in nt.recent[-6:]) if nt.recent else "")
            for line in [*mem.summary(), auto]:
                (self._queue(irc_ch, line) if in_trust else self._notice(nick, line))
            return True
        said = body if cmd else re.sub(rf"\b({'|'.join(re.escape(n) for n in mine)})\b[,:]?", " ", text, flags=re.I)
        told = mem.tell(said.strip())
        if not told:
            if cmd:
                self._notice(nick, f"{p}remember <something> · {p}forget <word> · {p}memory")
                return True
            return False                                         # just talking to her
        self._notice(nick, told["reply"])
        r = mem.flush()
        if not r.get("ok") and not r.get("skipped"):
            print(f"[memory] not saved: {r.get('why')}", flush=True)
        return True

    MEDIA_CMDS = ("speak", "img")

    def try_media_command(self, irc_ch: str, nick: str, text: str) -> bool:
        """.speak <text> and .img <what to draw> (owner, 2026-12-01). True if taken.

        The work runs on the async loop; the link comes back through the queue.
        Every failure says something — the owner gets the reason, others a plain line."""
        if not text.startswith(config.PREFIX) or text.startswith(config.PREFIX * 2):
            return False
        parts = text[len(config.PREFIX):].split(None, 1)
        if not parts or parts[0].lower() not in self.MEDIA_CMDS or not irc_ch.startswith("#"):
            return False
        from shared_cmds import is_irc_owner
        from utils import media
        is_img = parts[0].lower() == "img"
        what = parts[1].strip() if len(parts) > 1 else ""
        p = config.PREFIX
        if not what:
            self._notice(nick, f"Usage: {p}img <what to draw>" if is_img else f"Usage: {p}speak <text, up to 200 letters>")
            return True
        owner = is_irc_owner(nick, self, irc_ch)
        nsfw = getattr(self, "_nsfw", None)
        no = media.refuse(what, bool(nsfw and nsfw.room_is_adult(irc_ch)))
        if no:
            self._notice(nick, f"Not that one — {no}")
            return True
        lim = getattr(self, "_media_limits", None) or media.Limiter()
        self._media_limits = lim
        why = "" if owner else (lim.ok("img", nick, 3, 40) if is_img else lim.ok("speak", nick, 5))
        if why:
            self._notice(nick, why)
            return True
        if self.loop is None or not self.loop.is_running():
            self._notice(nick, "Not ready yet — try again in a minute.")
            return True
        self._notice(nick, "Drawing it — a few seconds…" if is_img else "Recording it…")

        async def run():
            if is_img:
                return await media.image(what), None
            from utils.autovoice import make_clip
            clip = await make_clip(what[:200])
            return clip["url"], clip

        def done(f):
            try:
                url, clip = f.result()
            except Exception as e:  # noqa: BLE001
                print(f"[media] {'img' if is_img else 'speak'} failed: {e}", flush=True)
                # A plain reason, never the raw error: it named the service and
                # pasted its JSON (owner, 2026-12-01: "it shouldnt show what ai it
                # uses"). The full error is in the run log line above.
                self._notice(nick, media.fail_line(e, is_img, owner))
                return
            # Plain lines: a colour code closed right after a link can be read as part of it.
            if is_img:
                self._queue(irc_ch, f"{nick}: 🎨 {url}")
            else:
                self._say_audio(irc_ch, f"{nick}: 🔊 {url}", clip)
            print(f"[media] {nick} {'img' if is_img else 'speak'} → {url}", flush=True)

        asyncio.run_coroutine_threadsafe(run(), self.loop).add_done_callback(done)
        return True

    def try_memory_command(self, irc_ch: str, nick: str, text: str) -> bool:
        """Handle a memory command from IRC. True if we took it."""
        if self.loop is None or not self.loop.is_running():
            return False
        body = text[len(config.PREFIX):]
        if body.startswith(config.PREFIX):
            return False                      # another bot's doubled prefix
        parts = body.split(None, 1)
        if not parts:
            return False
        cmd = parts[0].lower()
        args = parts[1].strip() if len(parts) > 1 else ""
        if cmd not in self.MEMORY_CMDS:
            return False

        cog = None
        try:
            cog = self.bot.get_cog("Memory") if self.bot else None
        except Exception:                     # noqa: BLE001
            cog = None
        if cog is None:
            # Say so. A command that exists, is advertised, and answers with
            # silence is the failure this project keeps shipping.
            self._notice(nick, "My memory is not loaded right now — try again shortly.")
            return True

        # One at a time per person: each of these scans thousands of messages.
        now = time.time()
        if now - self._memory_cooldown.get(nick.lower(), 0.0) < _MEMORY_COOLDOWN:
            self._notice(nick, "Give me a moment — I am still reading.")
            return True
        self._memory_cooldown[nick.lower()] = now

        if cmd in ("find", "search") and len(args.split()) == 1:
            from shared_cmds import is_irc_owner
            if is_irc_owner(nick, self, irc_ch):
                # Owner, 2026-11-29: ".find username/ip". Operators get who it is —
                # hosts, other nicks, renames — from her own index across every room
                # and from the Discord join/leave log; if that knows nothing, the
                # ordinary text search runs as before.
                coro = self._owner_find(cog, args, nick, irc_ch)
            else:
                coro = cog.irc_find(args)
        elif cmd in ("find", "search"):
            coro = cog.irc_find(args)
        elif cmd in ("tell", "memo"):
            bits = args.split(None, 1)
            if len(bits) < 2:
                self._notice(nick, f"{config.PREFIX}tell <nick> <message>")
                return True
            coro = cog.irc_tell(nick, bits[0], bits[1])
        elif cmd in ("stats", "activity"):
            coro = cog.irc_stats()
        elif cmd == "seen":
            coro = cog.irc_seen(args)
        elif cmd == "mood":
            coro = cog.irc_mood()
        elif cmd == "quote":
            coro = cog.irc_quote(args.split()[0] if args else "")
        else:                                  # onthisday / rewind / backthen
            days = 7
            if args.split() and args.split()[0].lstrip("-").isdigit():
                days = max(1, min(60, int(args.split()[0])))
            coro = cog.irc_rewind(days)

        return self._answer_from_discord(irc_ch, nick, coro, cmd,
                                         private=cmd in ("find", "search"))

    def _answer_from_discord(self, irc_ch: str, nick: str, coro, what: str,
                             private: bool = False) -> bool:
        """Run a coroutine on Discord's loop, put the answer back in the room
        (or, `private`, by NOTICE to the person who asked)."""
        def say(text: str) -> None:
            if private:
                self._notice(nick, text)
            else:
                self._queue(irc_ch, text)

        def _done(fut):
            try:
                reply = fut.result()
            except Exception as e:             # noqa: BLE001
                # Never silent: the person is waiting and would otherwise read
                # this as the bot being broken.
                print(f"[irc_bridge] {what} failed: {e}")
                say(f"{nick}: that did not work — try again in a minute.")
                return
            if not reply:
                say(f"{nick}: nothing to show.")
                return
            for line in _wrap(reply if private else f"{nick}: {reply}")[:3]:
                say(line)

        try:
            fut = asyncio.run_coroutine_threadsafe(coro, self.loop)
            fut.add_done_callback(_done)
            return True
        except Exception as e:                 # noqa: BLE001
            print(f"[irc_bridge] {what} dispatch failed: {e}")
            return False

    def _reclaim_nick(self) -> None:
        """Re-identify, evict whatever holds our nick, take it back, rejoin.

        Called both on a detected force-rename and from the watchdog, because
        enforcement is not the only way to lose a nick.
        """
        if not config.IRC_NICKSERV_PASS:
            return
        try:
            self._raw(f"PRIVMSG NickServ :IDENTIFY {config.IRC_NICKSERV_ACCOUNT} {config.IRC_NICKSERV_PASS}")
            self._raw(f"PRIVMSG NickServ :GHOST {config.IRC_NICK} {config.IRC_NICKSERV_PASS}")
            self._raw(f"PRIVMSG NickServ :RELEASE {config.IRC_NICK} {config.IRC_NICKSERV_PASS}")
            if self._nick_allowed(): self._raw(f"NICK {config.IRC_NICK}")
            for ch in self.all_channels():
                self._raw(f"JOIN {ch}")
        except Exception as e:  # noqa: BLE001 — recovery must never kill the loop
            print(f"[irc_bridge] Nick reclaim failed: {e}")

    def quit(self, message: str = "Leaving") -> None:
        """Leave cleanly. Without this the session lingers until ping-timeout
        and the NEXT run finds its own nick taken — which is how a bot ends up
        as Luna1_ every handoff. GitHub Actions sends SIGTERM at the 6h cap, so
        this runs roughly four times a day."""
        self._running = False
        try:
            if self._sock:
                self._raw(f"QUIT :{message}")
                time.sleep(0.4)          # let it reach the server before FIN
                self._sock.close()
        except Exception:
            pass

    def reconnect(self):
        """Force-drop and re-establish the IRC connection."""
        self._force_reconnect = True
        self._connected       = False
        if self._sock:
            try:
                self._sock.close()
            except Exception:
                pass

    def stop(self):
        self._running = False
        if self._sock:
            try:
                self._raw("QUIT :Leaving")
                self._sock.close()
            except Exception:
                pass

    # ── Send queue ────────────────────────────────────────────────────────────

    def _say_mirrored(self, irc_channel: str, text: str) -> None:
        """Say something in a room AND show it in the bridged Discord channel.

        IRC never echoes our own PRIVMSG back, so the relay that copies every
        line into Discord never saw Andromeda's own — the owner: "i dont see
        messages of andromeda bot in discord". Only for lines she authors
        (host, AI replies); relayed Discord messages go through _queue directly,
        or they would echo straight back to Discord.
        """
        if re.match(r"^\s*skip\b[\s.!]*$", text or "", re.I):
            return      # the AI had nothing worth adding to a join-in (.autoai)
        self.__dict__.setdefault("_ours_at", {})[irc_channel.lower()] = time.time()
        # The owner's fonts and a colour on IRC (utils/style.py, as DarkClaw);
        # Discord gets the same letters without IRC colour codes.
        # What she says herself: lenient (adult talk passes); only sexual+minor,
        # "I'm a bot", typed commands and invented actions stop (leak_guard).
        asked = self.__dict__.setdefault("_asked_bot_at", {}).get(str(irc_channel).lower(), 0)
        why = talk_block(text, minor_nick=is_minor, asked_bot=time.time() - asked < 180)
        if why:
            seen = self.__dict__.setdefault("_talk_logged", {})
            if time.time() - seen.get(why, 0) > 60:
                seen[why] = time.time()
                print(f"[talk] dropped her own line ({why}): {text[:90]}", flush=True)
            return
        # "/i ..." or any slash word except /me reached the room as text (owner,
        # 2026-12-01). People type those into a client, never into chat.
        # "/hugs you tightly babe" is what a person means as an ACTION (DarkClaw,
        # 2026-12-01): a slash word of 3+ letters becomes "/me hugs ..."; a short
        # one ("/i think") is just dropped.
        _sw = re.match(r"^(\s*(?:[^\s:]{2,30}:\s+)?)/(?!me\s)([a-z]{1,15})\b\s*(.*)$", text, re.I | re.S)
        if _sw:
            text = (f"/me {_sw.group(2).lower()} {_sw.group(3)}".strip() if len(_sw.group(2)) > 2
                    else (_sw.group(1) + _sw.group(3)) if _sw.group(3).strip() else text)
        # "/me steals your chai" — an IRC action, like people do (owner, 2026-12-01).
        # ANYWHERE in the line (2026-12-01: "roya koji /me tucking my hair ..." went
        # out as text on DarkClaw — the AI put a name first). The name is dropped.
        act = re.search(r"(?:^|\s)/me\s+(.+)$", text, re.S | re.I)
        if act:
            body = " ".join(act.group(1).split())
            body = re.sub(r"\bmy\b", "her", re.sub(r"\bmyself\b", "herself", body, flags=re.I), flags=re.I)[:300]
            self._last_action_at = time.time()
            self._queue(irc_channel, f"\x01ACTION {body}\x01")
            try:
                self._recent.setdefault(irc_channel.lower(), deque(maxlen=_RECENT_LINES)).append(
                    (self._nick or config.IRC_NICK, f"/me {body}"))
                disc_ch = self.get_discord_for_irc(irc_channel)
                if disc_ch is not None and relay_state.is_enabled(RELAY_TO_DISCORD):
                    self._relay_to_discord(f"**[{_room_label(irc_channel)}]** *{self._nick or config.IRC_NICK} {body}*",
                                           discord_channel=disc_ch)
            except Exception as e:  # noqa: BLE001
                print(f"[irc_bridge] action mirror failed: {e}", flush=True)
            return
        styled = text
        # Fonts on SOME lines (FONT_CHANCE, default 0.3): half of everything the
        # bots said was in a fancy font, which no person in the room does.
        # 2026-12-01: off by default ("𝕪𝕠𝕦 𝕤𝕠" mid-sentence reads as a glitch);
        # STYLE_LINES=on brings the owner's fonts back.
        if os.getenv("STYLE_LINES", "off").lower() not in ("0", "off", "no", "false") \
                and not re.search(r"[\x02\x03\x1d\x1f]", text) \
                and random.random() < float(os.getenv("FONT_CHANCE", "0.3") or 0.3):
            try:
                styled = style_line(text, names=list(self.get_channel_nicks(irc_channel)))
            except Exception:  # noqa: BLE001
                styled = text
        self._queue(irc_channel, styled)
        # Her own line goes into the room history she reads, so she knows what
        # she said ("I don't remember exactly what I said about the moon" —
        # live 2026-11-30: IRC never echoes our own lines back).
        try:
            self._recent.setdefault(irc_channel.lower(), deque(maxlen=_RECENT_LINES)).append(
                # NFKC: fancy letters back to plain ("𝐈 𝐚𝐦" -> "I am"), so the
                # repeat check compares words, not fonts.
                (self._nick or config.IRC_NICK, unicodedata.normalize("NFKC", plain_text(styled))))
        except Exception:  # noqa: BLE001
            pass
        try:
            disc_ch = self.get_discord_for_irc(irc_channel)
            if disc_ch is not None and relay_state.is_enabled(RELAY_TO_DISCORD):
                self._relay_to_discord(
                    f"**[{_room_label(irc_channel)}]** `{self._nick or config.IRC_NICK}`: {plain_text(styled)}",
                    discord_channel=disc_ch,
                )
        except Exception as e:  # noqa: BLE001 — a mirror failure must not stop the IRC line
            print(f"[irc_bridge] discord mirror failed: {e}", flush=True)

    def _queue(self, irc_channel: str, text: str, verb: str = "PRIVMSG"):
        """verb is NOTICE for command replies: a NOTICE to a nick is the IRC
        convention for a bot answering one person without addressing the room."""
        with self._send_lock:
            self._send_q.append((irc_channel, text, verb))

    def _deliver_command_reply(self, cmd: str, nick: str, target: str, reply: str) -> None:
        """A fun/social command's answer goes to the ROOM so everyone sees it
        (".hug nora"); everything else is a private NOTICE to the asker (a help
        listing is for them alone). The bug the owner hit was that ALL replies
        went out as notices, so only the person who typed .hug ever saw it."""
        from shared_cmds import SharedCommands
        public = cmd in getattr(SharedCommands, "PUBLIC_CMDS", set())
        if public and str(target).startswith("#"):
            self._queue(target, reply[:400])       # to the room (speak-gate still applies)
        else:
            for chunk in _wrap(reply):
                self._notice(nick, chunk)

    def _notice(self, nick: str, text: str) -> None:
        self._queue(nick, text, "NOTICE")

    def _may_speak(self, irc_ch: str, verb: str) -> bool:
        """Whether we are allowed to put this line in this channel.

        Only gates channel PRIVMSGs. A NOTICE (a reply to one person) and a
        message to a nick always pass — answering someone who spoke to us is not
        "messaging a room". Bridged/home rooms always pass, because refusing to
        relay there would be a silent outage, the worst failure this bridge has.
        Everywhere else, speak only if we hold ops.
        """
        if not str(irc_ch).startswith("#"):
            return True                              # a person, not a room
        # Owner, 2026-11-29: "make sure the bots are not typing anything in any
        # other rooms for now". Checked FIRST — before the op test and before
        # the speak-only-where-op switch — so nothing can skip it.
        if not (irc_ch.lower() == self._main_room()
                or irc_ch.lower() in getattr(self, "_speak_rooms", set())
                or irc_ch.lower() in {(TRUST_CHANNEL or "").lower(), (TRUST_BUS or "").lower()} - {""}):
            if os.getenv("SPEAK_ANYWHERE", "off").lower() not in ("1", "on", "yes", "true"):
                if irc_ch.lower() not in self._silent_logged:
                    self._silent_logged.add(irc_ch.lower())
                    print(f"[irc_bridge] not posting in {irc_ch} — not one of our rooms.", flush=True)
                return False
        if not self._speak_only_where_op:
            return True
        if verb != "PRIVMSG":
            return True
        if self._is_home_room(irc_ch):
            return True
        try:
            if self.has_prefix(irc_ch, self._nick):
                return True
        except Exception:                        # noqa: BLE001
            return True                          # unknown -> do not gag the bot
        # Not a mod here. Say so ONCE (a dropped line that logs nothing looks
        # like the bot is broken), then stay quiet in this room.
        if irc_ch.lower() not in self._silent_logged:
            self._silent_logged.add(irc_ch.lower())
            print(f"[irc_bridge] Not opped in {irc_ch} — listening only (mod-only speech is on).")
        return False

    def _take_next_out(self):
        """Next line to write, interactive work first.

        Bus traffic (`::hb`, `::saw`, `::act`) is the LOWEST priority in the
        process: it is for the other bot, nobody in a room is waiting for it,
        and it has no deadline worth queue-jumping for. It exists to fill a
        silence, so it waits for one.
        """
        with self._send_lock:
            if self._send_q:
                return self._send_q.popleft()
            bus = getattr(self, "_bus_q", None)
            if bus:
                return bus.popleft()
        return None

    def _sender_loop(self):
        """Drain the send queue at _SEND_DELAY intervals (rate-limiting)."""
        while self._running:
            time.sleep(_SEND_DELAY)
            if not self._connected:
                continue
            out = self._take_next_out()
            if out is None:
                continue
            irc_ch, text, verb = out
            if not self._may_speak(irc_ch, verb):
                continue
            try:
                self._raw(f"{verb} {irc_ch} :{text}")
            except Exception as e:
                print(f"[irc_bridge] Sender error: {e}")

    # ── Reconnect loop ────────────────────────────────────────────────────────

    def _note_refusal(self, exc) -> str:
        """Update the refusal counter and say what to do: 'reset' (a normal drop
        after a real session), 'slowdown' (back off — could be a blip), or 'exit'
        (this address is blocked; give up so a fresh runner is drawn).

        Split out of the reconnect loop so the escalation can be tested without
        opening a socket or killing the process."""
        if self._ever_registered or not _refused_at_the_door(exc):
            self._refusals = 0
            return "reset"
        self._refusals += 1
        if self._refusals == _REFUSALS_BEFORE_SLOWDOWN:
            print("[irc_bridge] The server is closing the connection before "
                  "registration — it is refusing this ADDRESS, not this bot. "
                  "Backing off; a fresh runner gets a fresh address.")
        if self._refusals >= _REFUSALS_BEFORE_EXIT:
            print(f"[irc_bridge] Refused {self._refusals} times without ever "
                  "registering — this address is blocked. Exiting so the next "
                  "run picks up a different one.")
            return "exit"
        if self._refusals >= _REFUSALS_BEFORE_SLOWDOWN:
            return "slowdown"
        return "reset"

    def _note_server_error(self, line: str) -> float:
        """Notice a kill for flooding, and say how long to wait before rejoining.

        The shield in _raw caps the rate; this is the other half. HybridIRC's
        RecvQ kill means the bridge outran the ircd, and the failure mode is a
        LOOP rather than a single drop: reconnect at once and the same burst
        hits the same queue. Escalating wait, capped, so the bot comes back.

        Returns the extra seconds to wait; 0 for an ERROR that is not about
        flooding (a ping timeout, a ban) — those keep their existing handling.
        """
        text = str(line or "")
        if not _FLOOD_COMPLAINT.search(text):
            return 0.0
        self._flood_kills = int(getattr(self, "_flood_kills", 0)) + 1
        wait = min(_FLOOD_MAX_WAIT, 10.0 * (2 ** min(5, self._flood_kills - 1)))
        self._flood_cooldown = wait
        print(f"[irc_bridge] ★ Killed for flooding (#{self._flood_kills}). "
              f"Waiting {wait:.0f}s before rejoining rather than reconnecting "
              "into the same queue.", flush=True)
        return wait

    def _run_forever(self):
        delay = _RECONNECT_DELAY_MIN
        while self._running:
            self._force_reconnect = False
            self._ever_registered = False
            try:
                self._connect_and_loop()
                delay = _RECONNECT_DELAY_MIN   # reset backoff on clean exit
            except Exception as e:
                print(f"[irc_bridge] Disconnected: {e}")
                # Refused at the door, or dropped after a real session?
                #
                # Measured on 2026-09-13: one run made 154 connection attempts in
                # five hours and 121 of them ended in "TLS/SSL connection has been
                # closed (EOF)" — the server closing the handshake because it does
                # not accept this address. Luna was absent from the room the whole
                # time while the job looked perfectly healthy.
                #
                # Retrying every two minutes against a host that is dropping us
                # achieves nothing and is exactly the pattern that cost this
                # project a GitHub account: it reads as an attack. So a failure
                # that arrives BEFORE we were ever registered is treated as an
                # address-level refusal and backed off hard, while a drop after a
                # real session keeps the fast retry it needs.
                action = self._note_refusal(e)
                # A long, clean session earns the escalation back: one bad
                # evening must not leave the bot at a five-minute wait for the
                # rest of the run.
                if time.time() - getattr(self, "_connect_time", time.time()) > 600:
                    self._flood_kills = 0
                cooldown = float(getattr(self, "_flood_cooldown", 0) or 0)
                self._flood_cooldown = 0
                if cooldown:
                    delay = max(delay, cooldown)
                if action == "slowdown":
                    delay = _REFUSED_RETRY
                elif action == "exit":
                    # The address is blocked for this runner's whole life, so a
                    # fresh run with a fresh address is the only cure. Hard exit
                    # (ends the process and the job) the way Dracula's does.
                    # Dispatch a successor BEFORE the hard exit so GitHub's
                    # throttled cron doesn't leave the room bot-less for hours
                    # — observed live 2026-10-07, Dracula's equivalent branch
                    # fired and nothing restarted for 4+ hours before this fix.
                    try:
                        from utils.self_restart import dispatch_successor
                        dispatch_successor("blocked-address-exit", workflow_file="luna.yml")
                    except Exception as _derr:  # noqa: BLE001
                        print(f"[irc_bridge] dispatch on exit failed: {_derr}", flush=True)
                    import os
                    os._exit(1)
            if not self._running:
                break
            self._connected = False
            if self._force_reconnect:
                print("[irc_bridge] Force-reconnect — reconnecting immediately...")
                time.sleep(2)
            else:
                print(f"[irc_bridge] Reconnecting in {delay}s...")
                time.sleep(delay)
                delay = min(delay * 2, _REFUSED_RETRY if self._refusals
                            >= _REFUSALS_BEFORE_SLOWDOWN else _RECONNECT_DELAY_MAX)

    def _connect_and_loop(self):
        raw = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        raw.settimeout(_SOCKET_TIMEOUT)
        raw.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        if config.IRC_SSL:
            ctx       = ssl.create_default_context()
            self._sock = ctx.wrap_socket(raw, server_hostname=config.IRC_SERVER)
        else:
            self._sock = raw

        print(f"[irc_bridge] Connecting to {config.IRC_SERVER}:{config.IRC_PORT}")
        self._sock.connect((config.IRC_SERVER, config.IRC_PORT))
        self._last_ping = time.time()
        self._nick = config.IRC_NICK
        self._nick_tries = 0          # distinct fallbacks used on THIS attempt
        self._connect_time = time.time()
        # server-time marks replayed +H history with when it was ORIGINALLY
        # said. Without it Luna re-relays the whole backlog to Discord on every
        # six-hour restart, which is a wall of duplicated conversation.
        # message-tags (2026-11-30): lets a voice link carry the web chat's
        # audio tag so it shows as a player. Incoming tags are parsed first thing.
        self._cap_tags = False
        self._raw("CAP REQ :server-time message-tags extended-join account-notify")
        self._raw("CAP END")
        # NOT rate-limited: this is registration, not a nick change — the server
        # has not acknowledged us yet, and refusing it would leave the bot unable
        # to connect at all rather than merely wearing the wrong name.
        self._raw(f"NICK {config.IRC_NICK}")
        self._raw(f"USER {config.IRC_IDENT or config.IRC_NICK} 0 * :{config.IRC_REALNAME}")

        buf = ""
        silent_rounds = 0
        while self._running and not self._force_reconnect:
            try:
                data = self._sock.recv(4096).decode("utf-8", errors="replace")
            except socket.timeout:
                # A half-open TCP link (NAT timeout, dropped route) stays
                # writable forever: our PINGs vanish and nothing comes back, so
                # the bot looks online and answers nothing. Inbound silence is
                # the only honest evidence, and the server pings us every couple
                # of minutes — so after several silent rounds, tear it down and
                # let the reconnect path run.
                silent_rounds += 1
                if self._connected:
                    self._raw(f"PING :{config.IRC_SERVER}")
                if silent_rounds >= 4:      # 4 × _SOCKET_TIMEOUT = 2 minutes
                    print("[irc_bridge] No inbound traffic for 2 min — link is "
                          "dead, forcing reconnect.")
                    break
                continue
            if not data:
                break
            silent_rounds = 0
            self._last_ping = time.time()
            # Enforcement can strike at any time, not only at registration.
            if (self._connected
                    and self._nick.lower() != self._wanted_nick.lower()
                    and time.time() - self._last_reclaim > _NICK_RECLAIM_SECS):
                self._last_reclaim = time.time()
                print(f"[irc_bridge] Still on {self._nick}, wanted {self._wanted_nick} — retrying reclaim.")
                self._revert_nick("wearing a name we did not choose")
            # Rotation rides the same loop rather than a separate timer: this
            # runs only while the link is alive, so a dead connection cannot
            # keep renaming into the void.
            self._rotation_tick()
            # .host decides at most once a minute (gated inside Host.tick).
            try:
                flip = self._mood.tick()
                if flip == "on" and self._mood_hosts and self._mood_room:
                    self._host.on(self._mood_room, os.getenv("LUNA_HOST_SOURCE", "#allindiachat.com"))
                elif flip == "off" and self._mood_room:
                    self._host.off(self._mood_room)
                self._host_join_sources()
                self._host.tick()
            except Exception as e:  # noqa: BLE001
                print(f"[host] tick: {e}", flush=True)
            try:
                if getattr(self, "_autovoice", None) is not None:
                    self._autovoice_tick()
            except Exception as e:  # noqa: BLE001
                print(f"[autovoice] tick: {e}", flush=True)
            # Keep the trust list current. Asked more often until it has ever
            # arrived, because an empty list means nobody is exempt — and being
            # wrong in that direction is what removed a trusted user.
            if (self._connected and TRUST_CHANNEL
                    and time.time() - self._trust_asked
                    > (_TRUST_REFRESH if self._trust_loaded else _TRUST_RETRY)):
                self._trust_asked = time.time()
                self._trusted_pending = set()
                self._raw(f"PRIVMSG ChanServ :FLAGS {TRUST_CHANNEL}")
            # Leave rooms that have gone quiet. Parts only; never rejoins on a
            # clock (that is the churn that gets bots killed).
            self._follow_sweep()
            buf += data
            while "\r\n" in buf:
                line, buf = buf.split("\r\n", 1)
                self._handle_line(line)

    # ── Line handler ──────────────────────────────────────────────────────────

    def _is_replay(self, tags: Dict[str, str]) -> bool:
        """True for a line the server replayed out of channel history (+H).

        Untagged lines count as live: if the server does not support
        server-time we must not start discarding real conversation.
        """
        stamp = tags.get("time")
        if not stamp:
            return False
        try:
            from datetime import datetime
            when = datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()
        except Exception:
            return False
        return when < self._connect_time - 5

    def _maybe_defend_owner(self, chan: str, nick: str, message: str) -> None:
        """A hostile remark about the owner, where her AI is on and DarkClaw is
        not in the room to answer it (utils/ownerguard.py)."""
        try:
            ch = chan.lower()
            if not ch.startswith("#") or ch in self._ai_disabled_rooms:
                return
            if not (ch == self._main_room() or ch in getattr(self, "_speak_rooms", set())):
                return
            from shared_cmds import is_irc_owner
            if is_irc_owner(nick, self, chan) or self.is_one_of_ours(nick) or self._dj_in(chan):
                return
            g = getattr(self, "_owner_guard", None)
            if g is None:
                from utils.ownerguard import OwnerGuard
                async def _ask(prompt):
                    from cogs.ai_cog import ask
                    return await ask(prompt, max_tokens=160, me=self._nick)
                g = self._owner_guard = OwnerGuard(["vikram", "vampire", *config.OWNERS_IRC] if hasattr(config, "OWNERS_IRC")
                                                   else ["vikram", "vampire"], _ask)
            if not g.mentions(message) or self.loop is None:
                return
            fut = asyncio.run_coroutine_threadsafe(
                g.answer(nick, message, nsfw=self._nsfw.room_is_adult(chan)), self.loop)
            def _done(f):
                try:
                    line = f.result()
                except Exception:  # noqa: BLE001
                    return
                if line:
                    threading.Timer(2.5 + random.random() * 3 + len(line) / 6,
                                    lambda: self._say_mirrored(chan, line)).start()
            fut.add_done_callback(_done)
        except Exception as e:  # noqa: BLE001 — never kill the reader
            print(f"[owner] defend: {e}", flush=True)

    def _invite_loop(self) -> None:
        while self._running:
            time.sleep(1.0)
            try:
                if self._connected and getattr(self, "_host", None) is not None:
                    self._host.invite_step()
                if self._connected:
                    self._quiz_tick()
            except Exception as e:  # noqa: BLE001 — never kill the loop
                print(f"[host] invite step: {e}", flush=True)
                time.sleep(30)

    def _handle_line(self, line: str):
        # Tags first: with message-tags on, nearly every line starts "@msgid=…",
        # and a check that looks at the raw line before this would never match.
        tags: Dict[str, str] = {}
        if line.startswith("@"):
            head, _, line = line.partition(" ")
            for kv in head[1:].split(";"):
                k, _, v = kv.partition("=")
                if k:
                    tags[k] = v
        self._last_tags = tags
        # The server telling us to slow down after INVITEs (263 RPL_TRYAGAIN, or a
        # flood notice): stop inviting for 10 minutes instead of being banned for it.
        if re.match(r"^:\S+ 263 \S+ INVITE", line) or re.search(r"(?i)invite.{0,40}(too (many|fast)|flood)", line):
            if getattr(self, "_host", None) is not None:
                self._host.pause_invites(600, "the server asked us to slow down")
        cap = re.match(r"^:\S+ CAP \S+ ACK :?(.*)", line)
        if cap:
            self._cap_tags = "message-tags" in cap.group(1).split()
        # An INVITE is the polite, event-driven way back into a room — the
        # opposite of clock-driven rejoin churn. Accept it only when following
        # is on, and only from someone we trust, so the bot cannot be dragged
        # into a stranger's room as a prank.
        inv = re.match(r"^:([^!]+)!\S+\s+INVITE\s+\S+\s+:?(#\S+)", line, re.I)
        if inv and self._follow_on:
            who, room = inv.group(1), inv.group(2)
            if self.is_trusted(who) or self.is_one_of_ours(who):
                print(f"[irc_bridge] {who} invited me to {room} — following.")
                self.follow_add(room)
            return

        # Every nick!user@host, in every room she is in (utils/identity.py).
        try:
            idm = re.match(r"^:([^!\s]+)!(\S+)\s+(JOIN|PART|QUIT|PRIVMSG|NOTICE|NICK|KICK)\s*:?(\S*)", line)
            if idm:
                if idm.group(3) == "NICK":
                    self._identity.rename(idm.group(1), idm.group(4).lstrip(":"), idm.group(2))
                else:
                    self._identity.record(idm.group(1), idm.group(2), idm.group(4))
        except Exception as e:  # noqa: BLE001 — never kill the reader
            print(f"[identity] {e}", flush=True)
        # Learn the host from a JOIN too, not just from talk: she only knew the
        # hosts of people who had spoken, so DarkClaw joining under a fresh nick
        # (Sanguine14) was welcomed as a newcomer (2026-11-29).
        hm = re.match(r"^:([^!\s]+)!(\S+)\s+JOIN\b", line)
        if hm and isinstance(getattr(self, "_hosts", None), dict):
            self._hosts[hm.group(1).lower()] = hm.group(2)
        # Login accounts (extended-join, account-notify, WHOX 354 token 152): how she
        # knows DarkClaw now that vhosts are off and nicks are random.
        am = (re.match(r"^:([^!\s]+)!\S+\s+JOIN\s+\S+\s+(\S+)\s+:", line)
              or re.match(r"^:([^!\s]+)!\S+\s+ACCOUNT\s+:?(\S+)", line)
              or re.match(r"^:\S+\s+354\s+\S+\s+152\s+(\S+)\s+(\S+)", line))
        if am:
            self.__dict__.setdefault("_acct", {})
            a = am.group(2)
            if a in ("*", "0"):
                self._acct.pop(am.group(1).lower(), None)
            else:
                self._acct[am.group(1).lower()] = a
        if re.match(r"^:\S+\s+900\s", line) and not config.IRC_VHOST:
            self._raw("PRIVMSG HostServ :OFF")     # a later re-login re-applies the vhost
        # 396 "is now your displayed host": services apply the vhost a moment AFTER
        # login, so the OFF sent on 900 lost the race and she still showed it live
        # (WHOIS 2026-12-22 21:49). React to the host actually being shown.
        hm396 = re.match(r"^:\S+\s+396\s+\S+\s+(\S+)", line)
        if hm396 and not config.IRC_VHOST:
            shown = hm396.group(1).lower()
            vo = self.__dict__.setdefault("_vhost_off", {"at": 0.0, "tries": 0})
            if shown in _KNOWN_VHOSTS or shown in config.IRC_OUR_HOSTS:
                if time.time() - vo["at"] > 15 and vo["tries"] < 5:
                    vo["at"] = time.time(); vo["tries"] += 1
                    print(f"[vhost] {shown} was applied — asking HostServ to turn it off (try {vo['tries']})", flush=True)
                    self._raw("PRIVMSG HostServ :OFF")
            else:
                print("[vhost] displayed host is now the plain cloak", flush=True)
        if re.match(r"^:HostServ!\S+\s+NOTICE\s", line, re.I):
            print(f"[vhost] HostServ: {line.split(' :', 1)[-1][:200]}", flush=True)

        # PING keepalive
        if line.startswith("PING"):
            self._raw("PONG " + line[5:])
            return

        # ERROR :Closing Link — server is booting us
        if line.startswith("ERROR"):
            print(f"[irc_bridge] Server error: {line}")
            # Recorded BEFORE the raise so the reconnect loop can see it: the
            # cooldown has to be set by the reason, not guessed afterwards.
            self._note_server_error(line)
            raise ConnectionError(line)

        # ChanServ's FLAGS listing, which is the trust list.
        cs = re.match(r"^:ChanServ!\S+\s+NOTICE\s+\S+\s+:(.*)$", line, re.I)
        if cs:
            body = cs.group(1).strip()
            row = _TRUST_ROW.match(body)
            if row:
                # +V is autovoice, which is what being a regular means here, so
                # the two stay in step. +F is a founder.
                if "V" in row.group(2) or "F" in row.group(2):
                    self._trusted_pending.add(row.group(1).lower())
                return
            if _TRUST_END.search(body):
                self._trusted = set(self._trusted_pending)
                self._trusted_pending = set()
                self._trust_loaded = True
                print(f"[irc_bridge] Trust list: {len(self._trusted)} entries "
                      f"from {TRUST_CHANNEL}.")
                return
            # anything else from ChanServ falls through to the normal handling

        num = numeric(line)

        # 005 ISUPPORT — the server states its own limits on connect, and we
        # were guessing at every one of them: a hardcoded 30 for the nick
        # length, a hardcoded 400 for how much text fits in a line. Guessing
        # low wastes room; guessing high gets the line SILENTLY truncated,
        # which is how .help lost its tail for weeks. Ask, do not assume.
        if num == "005":
            for tok in line.split()[3:]:
                if tok.startswith(":"):
                    break                      # the human-readable tail
                key, _, val = tok.partition("=")
                self._isupport[key.upper()] = val
            return

        # 001 = registered
        if num == "001":
            current_nick = config.IRC_NICK
            self._ever_registered = True
            self._refusals = 0          # the address is fine; forget the backoff
            print(f"[irc_bridge] Registered as {current_nick}")
            if config.IRC_NICKSERV_PASS:
                self._raw(f"PRIVMSG NickServ :IDENTIFY {config.IRC_NICKSERV_ACCOUNT} {config.IRC_NICKSERV_PASS}")
                time.sleep(1)
                # Only fight for the nick if we do not already have it.
                #
                # This used to GHOST, RELEASE and NICK on every single connect,
                # including the ordinary case where registration had just handed
                # us Luna1 — three nick-related commands each time, and a
                # reconnect loop turns that into the nick flooding this network
                # kills for. If we are already Luna1, there is nothing to reclaim.
                if current_nick.lower() != config.IRC_NICK.lower():
                    print(f"[irc_bridge] On fallback {current_nick} — reclaiming "
                          f"{config.IRC_NICK}.")
                    # Ghost the stale session still holding it (a previous crash,
                    # or the six-hourly handover where the outgoing runner is
                    # still connected when this one arrives).
                    self._raw(f"PRIVMSG NickServ :GHOST {config.IRC_NICK} {config.IRC_NICKSERV_PASS}")
                    time.sleep(0.5)
                    # RELEASE before taking it back: GHOST ends the other session
                    # but leaves NickServ HOLDING the nick, and a NICK into that
                    # hold is refused — leaving us on the fallback, unidentified,
                    # which is exactly what enforcement renames to Guest####.
                    self._raw(f"PRIVMSG NickServ :RELEASE {config.IRC_NICK} {config.IRC_NICKSERV_PASS}")
                    time.sleep(0.5)
                    if self._nick_allowed(): self._raw(f"NICK {config.IRC_NICK}")
                    time.sleep(0.3)
            # +g (callerid) refuses private messages from anyone not on our
            # accept list, and +R from anyone unregistered. Both are enforced by
            # the SERVER, so a DM flood never reaches our socket and cannot get
            # us killed for excess flood — a bot-side ignore would still have to
            # read every line first. Verified against this network: services are
            # exempt, so ChanServ and NickServ still get through.
            # +i keeps us out of unsolicited /who scans.
            # +I hides our channel list from other people's WHOIS. No -x: +x is
            # the cloak, and removing it would expose the runner's real address.
            self._raw(f"MODE {config.IRC_NICK} +gIiR")
            # No vhost by default (owner, 2026-12-22): a fixed vhost marked her under
            # every nick and let one room's ban follow her. Dropped right after the
            # login applied it, before any JOIN, so no room sees it.
            if config.IRC_VHOST:
                self._raw("PRIVMSG HostServ :ON")
            else:
                self._raw("PRIVMSG HostServ :OFF")
                time.sleep(1.0)
            # Re-join ALL mapped IRC channels
            for ch in self.all_channels():
                self._raw(f"JOIN {ch}")
            # And the followed rooms, if following is on. Same JOIN, but tracked
            # so the idle sweep can later part them.
            if self._follow_on:
                for ch in self._follow:
                    self._raw(f"JOIN {ch}")
                    self._last_activity[ch.lower()] = time.time()
            # Shadow rooms: silent observer for Dracula's benefit. JOIN only,
            # never speak. Follow-sweep is told to leave them alone.
            # Diagnostic log: owner reported "I don't see Luna in those rooms"
            # 2026-10-06; previous run's log was already purged so we could
            # not verify. Log what we are trying to join so next session has
            # evidence either way.
            if self._shadow:
                print(f"[irc_bridge] Shadow rooms: joining {len(self._shadow)} "
                      f"silently → {sorted(self._shadow)}", flush=True)
            else:
                print("[irc_bridge] Shadow rooms: none configured (LUNA_SHADOW_ROOMS empty).",
                      flush=True)
            # Three seconds apart: sent together, all three were dropped by our
            # own flood shield at every start, so she had never been in them.
            for i, sh in enumerate(sorted(self._shadow)):
                threading.Timer(3.0 * (i + 1), lambda sh=sh: self._raw(f"JOIN {sh}")).start()
                self._last_activity[sh.lower()] = time.time()
            # Phase 2: team up with the other bot on the trust channel. Delayed
            # so it does not fight for pacer budget with the opening JOINs.
            try:
                threading.Timer(25.0, self._start_trust_teamwork).start()
            except Exception as e:  # noqa: BLE001
                print(f"[irc_bridge] trust teamwork start failed: {e}")
            # No automatic TOPIC on connect (owner, 2026-10-18: "make sure it
            # dont change topic of the room everytime"). This block used to
            # re-add the 18+ notice to every declared-adult room on EVERY
            # restart, so any time the owner set a different topic, the next
            # restart (every ~6h, and every push) put it back — Luna and Dracula
            # taking turns rewriting the room. It also raced the 332 topic
            # reply: if it had not arrived within 6s, `cur` was empty and the
            # human topic was replaced outright. The notice is now written only
            # when the owner runs .nsfw on.
            self._connected = True
            print(f"[irc_bridge] Connected and joined IRC channels.")
            return

        # 332 = topic on join
        m = re.match(r"^:\S+\s+332\s+\S+\s+(\S+)\s+:(.*)", line)
        if m:
            ch, topic = m.group(1).lower(), m.group(2)
            with self._topics_lock:
                self._topics[ch] = topic
            return

        # TOPIC change (live) — update cache only, no Discord announcement
        m = re.match(r"^:([^!]+)!\S+\s+TOPIC\s+(\S+)\s+:(.*)", line)
        if m:
            nick, ch, topic = m.group(1), m.group(2).lower(), m.group(3)
            with self._topics_lock:
                self._topics[ch] = topic
            return

        # A room that will not let us in.
        #
        # The owner asked why Luna1 was not in #batcave. It was configured all
        # along — EXTRA_BRIDGES maps it and all_channels() joins it — but the room
        # is invite-only, so the JOIN was REFUSED and nothing here noticed. There
        # was no handling for 473/474/475 at all, so Luna sat outside a room it was
        # told to bridge, silently, for as long as the flag was set. Dracula grew
        # this same recovery after the same thing happened to it.
        #
        #   473 invite-only  -> ask ChanServ to invite us
        #   474 banned       -> ask ChanServ to clear bans matching us
        #   475 key set      -> nothing we can do; say so
        #
        # Three attempts per room per connection. Asking a service in a loop when
        # it is going to refuse is a flood, not persistence.
        if num in ("367", "368"):
            parts = line.split()
            ch = (parts[3] if len(parts) > 3 else "").lower()
            if ch in self.__dict__.get("_ban_check", {}):
                if num == "367" and len(parts) > 4:
                    self._ban_check[ch].append(parts[4])
                    return
                if num == "368":
                    from utils.banwatch import banned_us
                    masks = self._ban_check.pop(ch)
                    host = (self._hosts.get((self._nick or "").lower()) or "")
                    hit = banned_us(masks, {"nick": self._nick, "ident": host.split("@")[0] or config.IRC_IDENT,
                                            "host": host.split("@")[-1] if "@" in host else "",
                                            # Old vhosts no longer count: both were replaced (owner, 2026-12-22).
                                            "old_hosts": [],
                                            "accounts": [config.IRC_NICKSERV_ACCOUNT] if config.IRC_NICKSERV_ACCOUNT else [],
                                            "realname": config.IRC_REALNAME, "channels": list(self._nicks.keys())})
                    if hit:
                        print(f"[banwatch] {parts[3]} bans {hit['why']} ({hit['mask']}) — leaving and staying out", flush=True)
                        self._raw(f"PART {parts[3]}")
                        self._keep_out(parts[3], f"its ban list covers {hit['why']}", FOREVER)
                    return
        _refused = {"470": "room full (forwarded)", "471": "room full", "473": "invite-only", "474": "banned",
                    "475": "needs a key", "477": "needs a registered nick", "489": "needs a secure connection",
                    "520": "opers only"}
        if num in _refused:
            parts = line.split()
            ch = parts[3] if len(parts) > 3 else ""
            if ch.startswith("#") and not self._is_ours_room(ch):
                self._keep_out(ch, _refused[num], FOREVER if num == "474" else 86400)
                to = parts[4] if num == "470" and len(parts) > 4 else ""
                if to.startswith("#") and not self._is_ours_room(to):
                    print(f"[stayout] forwarded from {ch} to {to} — leaving {to}", flush=True)
                    threading.Timer(3.0, lambda c=to: self._raw(f"PART {c}")).start()
                return
        if num in ("473", "474", "475"):
            parts = line.split()
            ch = parts[3] if len(parts) > 3 else ""
            if ch.startswith("#"):
                tried = self._locked_out.get(ch.lower(), 0) + 1
                self._locked_out[ch.lower()] = tried
                why = {"473": "invite-only", "474": "we are banned",
                       "475": "a key is set"}[num]
                if tried > 3:
                    if tried == 4:
                        print(f"[irc_bridge] Still shut out of {ch} ({why}) after three "
                              "attempts — a human needs to let me in.")
                    return
                print(f"[irc_bridge] {ch} refused me ({why}) — asking ChanServ "
                      f"(attempt {tried}).")
                if num in ("473", "474"):
                    self._raw(f"PRIVMSG ChanServ :{'INVITE' if num == '473' else 'UNBAN'} {ch}")
                    threading.Timer(4.0, lambda c=ch: self._raw(f"JOIN {c}")).start()
            return

        # Nick in use (433) — take a DISTINCT fallback, then ghost + reclaim.
        if num == "433":
            # A rotation target that is taken is a non-event: we still hold the
            # name we have. Taking a "_" fallback here would rename us for no
            # reason and spend one of the hour's changes doing it.
            if self._pending_rotation:
                # Taken. Put a number on the end and ask once more — that is the
                # point of the numbering. Exactly ONE retry: a loop here is a
                # nick flood, the one thing this must never become. It is not
                # counted against the hourly cap either, being the same rotation.
                retry = ("" if self._rotation_numbered
                         else self._next_rotation_name(
                             True, self._pending_rotation.rstrip("0123456789")))
                if retry:
                    print(f"[irc_bridge] {self._pending_rotation} is taken — trying {retry}.")
                    self._rotation_numbered = True
                    self._pending_rotation = retry
                    self._raw(f"NICK {retry}")
                else:
                    print(f"[irc_bridge] {self._pending_rotation} is taken — staying as {self._nick}.")
                    self._pending_rotation = ""
                return
            self._nick_tries = getattr(self, "_nick_tries", 0) + 1
            if self._nick_tries > 4:
                print("[irc_bridge] Nick and every fallback are taken — giving up on this "
                      "attempt rather than cycling nicks, which is what gets a bot killed. "
                      "The reconnect backoff will try again.")
                return
            suffix = "_" * self._nick_tries
            fallback = f"{config.IRC_NICK}{suffix}"
            print(f"[irc_bridge] Nick in use — trying {fallback} "
                  f"(attempt {self._nick_tries}), will GHOST and reclaim after auth")
            self._nick = fallback
            self._raw(f"NICK {fallback}")
            return

        # MODE — track +o/-o/+v so has_prefix() stays current between NAMES.
        m = re.match(r"^:\S+\s+MODE\s+(#\S+)\s+(\S+)\s+(.*)$", line)
        if m:
            ch, modes, targets = m.group(1).lower(), m.group(2), m.group(3).split()
            adding, ti = True, 0
            for c in modes:
                if c == "+":
                    adding = True
                elif c == "-":
                    adding = False
                elif c in "ovhq":
                    who = targets[ti] if ti < len(targets) else ""
                    ti += 1
                    if who:
                        sym = {"o": "@", "v": "+", "h": "%", "q": "~"}[c]
                        k = f"{ch}|{who.lower()}"
                        with self._nicks_lock:
                            cur = self._prefixes.get(k, "")
                            self._prefixes[k] = (
                                cur + sym if adding and sym not in cur
                                else cur.replace(sym, "") if not adding else cur)
                elif c in "beIkl":
                    ti += 1
            return

        self._lookup_numeric(line)

        # 353 NAMREPLY — populate per-channel nick list
        m = re.match(r"^:\S+\s+353\s+\S+\s+[=@*]\s+(\S+)\s+:(.*)", line)
        if m:
            irc_ch   = m.group(1).lower()
            raw_nicks = m.group(2).split()
            cleaned = set()
            with self._nicks_lock:
                for raw in raw_nicks:
                    pfx = (re.match(r"^[~&@%+]+", raw) or [""])[0] if raw else ""
                    bare = raw.lstrip("@+%&~")
                    if not bare:
                        continue
                    cleaned.add(bare)
                    # Prefixes are stripped for the nick list but kept here:
                    # moderation must never act on a channel operator, and
                    # this is the only place the server tells us who is one.
                    self._prefixes[f"{irc_ch}|{bare.lower()}"] = pfx
                self._nicks.setdefault(irc_ch, set()).update(cleaned)
            return

        # NICK change — update across all channels
        m = re.match(r"^:([^!]+)!\S+\s+NICK\s+:?(\S+)", line)
        if m:
            old_nick, new_nick = m.group(1), m.group(2)
            with self._nicks_lock:
                rooms = [c for c, ns in self._nicks.items() if old_nick in ns]
                for ch_nicks in self._nicks.values():
                    if old_nick in ch_nicks:
                        ch_nicks.discard(old_nick)
                        ch_nicks.add(new_nick)
            if any(self._joinlog_wanted(c) for c in rooms) \
                    and old_nick.lower() != (self._nick or "").lower():
                self._joinlog(f"🔁 `{old_nick.replace('`', chr(39))}` is now "
                              f"`{new_nick.lstrip(':').replace('`', chr(39))}` — `{self._host_of(line)}`")
            # Were WE the one renamed? NickServ enforcement force-renames an
            # unidentified protected nick to Guest#### within ~1.5s, and the
            # channel then refuses "Guest*". This took the Vampire bot offline
            # for hours because nothing noticed it was no longer itself:
            # identifying early narrows the race but cannot remove it, so the
            # missing half is recovery.
            # Status follows the person, not the string. Renaming used to drop
            # every prefix we knew, so an operator who changed nick instantly
            # stopped being recognised as one.
            with self._nicks_lock:
                for key in [k for k in self._prefixes if k.endswith(f"|{old_nick.lower()}")]:
                    chan = key.rsplit("|", 1)[0]
                    self._prefixes[f"{chan}|{new_nick.lower()}"] = self._prefixes.pop(key)
                host = self._hosts.pop(old_nick.lower(), None)
                if host:
                    self._hosts[new_nick.lower()] = host

            if old_nick.lower() == self._nick.lower():
                self._nick = new_nick
                if (self._pending_rotation
                        and new_nick.lower() == self._pending_rotation.lower()):
                    # It took. This is the name we mean to wear now, so the
                    # reclaim check must not read it as a nick we lost.
                    self._wanted_nick = new_nick
                    self._pending_rotation = ""
                    print(f"[irc_bridge] Now wearing {new_nick}.")
                elif new_nick.lower() != self._wanted_nick.lower():
                    # A forced rename to Guest means the name we had just taken
                    # belongs to a registered account. Strike it off the list.
                    blamed = self._wanted_nick.lower()
                    if (new_nick.lower().startswith("guest")
                            and blamed != config.IRC_NICK.lower()
                            and blamed not in self._unusable_names):
                        self._unusable_names.add(blamed)
                        print(f"[irc_bridge] {self._wanted_nick} is registered to somebody — "
                              f"dropping it ({len(self._unusable_names)} dropped so far).")
                    print(f"[irc_bridge] Force-renamed to {new_nick} — reclaiming.")
                    self._revert_nick("NickServ enforced a rename")
            return

        # PRIVMSG — channel or PM
        m = re.match(r"^:([^!]+)!(\S+)\s+PRIVMSG\s+(\S+)\s+:(.*)$", line)
        if m:
            # Remember the host: trust that follows a person rather than a nick
            # needs it, and someone who changes nick keeps the same host.
            self._hosts[m.group(1).lower()] = m.group(2)
            m = re.match(r"^:([^!]+)!\S+\s+PRIVMSG\s+(\S+)\s+:(.*)$", line)
            nick    = m.group(1)
            target  = m.group(2)
            message = m.group(3).strip()

            # Ignore own messages
            # Against the name we are WEARING, not the configured one. After a
            # rotation those differ, and Luna would have started relaying and
            # answering her own output.
            if nick.lower() in (self._nick.lower(), config.IRC_NICK.lower(),
                                f"{config.IRC_NICK}_".lower()):
                return
            # Phase 2: trust-channel inter-bot comms. Short-circuit BEFORE any
            # moderation/relay path — the trust channel is for bots and flag
            # admins, nothing it carries should land in Discord or trigger
            # moderation. Replay-filtered already above.
            if TRUST_CHANNEL and target.lower() == TRUST_CHANNEL.lower():
                try:
                    self._handle_trust_line(nick, message)
                except Exception as e:  # noqa: BLE001
                    print(f"[irc_bridge] trust line error: {e}")
                return
            # Replayed channel history is not new conversation: relaying it
            # would repost the backlog to Discord on every restart, and
            # answering it would have Luna reply to questions from hours ago.
            if self._is_replay(getattr(self, "_last_tags", {})):
                return
            # .off: nothing is processed — no AI, moderation, relay or games —
            # except the switch itself from the owner or a main mod.
            if self._switches.silent(target if target.startswith("#") else ""):
                if target.startswith("#") and self._is_ours_room(target) and message.startswith(config.PREFIX):
                    self.try_switch_command(target, nick, message, only_switches=True)
                return

            # Keep the live tail of the room for grounding Luna's answers. Every
            # line, not only ones aimed at her, because "who was talking" is a
            # question about everyone else.
            buf = self._recent.setdefault(target.lower(), deque(maxlen=_RECENT_LINES))
            buf.append((nick, message[:300]))
            _av = getattr(self, "_autovoice", None)
            if _av is not None and target.lower() == self._main_room():
                _av.note(nick, message[:300], self._is_ours_nick(nick))
            try:
                self._host.on_line(target, nick, message[:300])
            except Exception as e:  # noqa: BLE001 — never kill the reader
                print(f"[host] on_line: {e}", flush=True)
            # A shadow room: watch for disrupters, so DarkClaw can keep them
            # out of ours. She never speaks here; the flag goes over trust.
            if target.lower() in {r.lower() for r in self._shadow}:
                try:
                    why = self._disrupters.check(nick, message)
                    if why:
                        host = (self._hosts.get(nick.lower()) or "").split("@")[-1]
                        print(f"[shadow] flagging {nick} ({host or 'no host'}) — {why} in {target}", flush=True)
                        self._trust_send("flag", {"n": nick, "h": host, "r": target, "w": why,
                                                  "t": int(time.time())})
                except Exception as e:  # noqa: BLE001
                    print(f"[shadow] check failed: {e}", flush=True)
            self._last_activity[target.lower()] = time.time()
            # Phase 3: per-user memory. Capture from any room this bot is in
            # (the operator is their delegate there, so lines are already in
            # their reach), tagged by room. The trust channel is excluded —
            # it is the inter-bot protocol, not people talking. The prompt
            # does NOT reveal the room, so a reference reads as remembered
            # content, not "I heard you in room X".
            try:
                if target.startswith("#") and target.lower() != (TRUST_CHANNEL or "").lower():
                    self._remember_line(nick, message, room=target)
            except Exception as e:  # noqa: BLE001 — memory must never break chat
                print(f"[irc_bridge] memory error: {e}")

            # ── Clapback: somebody is going at one of ours ────────────────
            # Before relay and before commands, because the ROOM's answer
            # should land first — the point is that a regular is defended in
            # public, not processed quietly. Home rooms only: Luna is a guest
            # in the rooms she watches, and speaking there is how a bot loses
            # the place worth watching.
            if target.startswith("#") and target.lower() in self._home_rooms():
                try:
                    cb = getattr(self, "_clapback", None)
                    if cb is None:
                        from utils.clapback import Clapback as _Clapback
                        cb = _Clapback()
                        self._clapback = cb
                    hit = cb.check(
                        message, nick,
                        is_protected=lambda n: self.moderator._exempt(n, target),
                        nsfw=self._nsfw.room_is_adult(target),
                    )
                    if hit:
                        # DarkClaw answers when it is in the room; two clapbacks is a pile-on.
                        if not self._dj_in(target):
                            self._clapback_say(target, nick, message, hit)
                        # Proportion, not reflex: a mild insult gets the line
                        # and nothing else, abuse goes through the ladder Luna
                        # already has (devoice first), and only a threat in a
                        # room she is opped in removes somebody. And only where
                        # she HOLDS ops (owner, 2026-12-04: no mod actions, or any
                        # sign of them, in a room where she is not a moderator).
                        if self._holds_ops(target):
                            if hit["tier"] >= 2:
                                self.moderator._act(target, nick, hit["reason"])
                            if hit["tier"] >= 3 and self._may_speak(target, "PRIVMSG"):
                                self.kick_irc(nick, hit["reason"], target)
                except Exception as e:  # noqa: BLE001
                    print(f"[irc_bridge] clapback error: {e}")
            # The #trivia room: read silently, learn its questions (utils/quiz.py).
            if target.lower() == _TRIVIA_SOURCE:
                self._quiz_learn(nick, message)
                return
            # Small things people say about themselves (utils/autofacts.py).
            if self._is_home_room(target) and not self.is_one_of_ours(nick) and not message.startswith(config.PREFIX):
                self._hear_facts(target, nick, message)
            # Somebody asked one of us straight out whether she is a bot (leak_guard).
            if not self.is_one_of_ours(nick):
                from utils.leak_guard import ASKS_BOT
                if ASKS_BOT.search(message):
                    self.__dict__.setdefault("_asked_bot_at", {})[str(target).lower()] = time.time()
            # A live trivia line? Check it before anything else consumes the msg.
            if self._trivia_channel and not message.startswith(config.PREFIX):
                self.check_trivia_answer(target, nick, message)

            # ── A room that is not ours: listen only ──
            # Luna is a guest in the rooms she watches. She never speaks or
            # moderates there — that is someone else's channel, and acting in it
            # would get her banned from the very place worth watching. She only
            # listens for our own rooms being advertised, which is how the last
            # raid was assembled before any of it arrived.
            if target.startswith("#") and target.lower() not in self._home_rooms():
                try:
                    heard = self.watch.hear(
                        target, nick, message,
                        trusted=self.moderator._exempt(nick, target),
                        abusive=bool(self.moderator._word_hit(message)),
                    )
                    if heard and heard["level"] == "alert":
                        where = ", ".join(self.watch.seen_in(nick)) or target
                        # To the mods privately, never to the room (owner, 2026-12-22:
                        # "this shouldnt show in main chat it should go as notice only
                        # to mods") — as DarkClaw does. When she is in the room she
                        # already tells them, so Andromeda stays out of it.
                        self._notify_mods(f"\x0304[WATCH]\x03 \x02{nick}\x02 is {heard['why']} "
                                          f"in {where}. They are not here yet.")
                        print(f"[watch] {nick} {heard['why']} in {target}")
                except Exception as e:  # noqa: BLE001
                    print(f"[irc_bridge] watch error: {e}")
                # Owner-set 2026-10-07: pipe watcher-room lines to a Discord
                # ADMIN channel so the owner can scan them from mobile without
                # being in IRC. Rate-limited per-source-room so one busy room
                # cannot blow Discord's limits. The trust-channel is for bots;
                # this is for the human.
                try:
                    self._admin_relay(target, nick, message)
                except Exception as e:  # noqa: BLE001
                    print(f"[irc_bridge] admin relay error: {e}")
                return

            # ── Channel message ──
            if target.startswith("#"):
                # Auto-moderation first: if Luna acts on a line, it does not
                # then get answered or relayed.
                try:
                    if self.moderator.check_message(target, nick, message):
                        return
                except Exception as e:  # noqa: BLE001
                    print(f"[irc_bridge] moderation error: {e}")

                # ".ai <question>" — and plain "Luna, ..." because nobody in a
                # chatroom types a command to talk to someone.
                low = message.lower()
                me = self._nick.lower()
                asked = message.startswith(f"{config.PREFIX}ai ")
                spoken_to = (
                    low.startswith(f"{me} ") or low.startswith(f"{me},")
                    or low.startswith(f"{me}:") or f" {me} " in f" {low} "
                )
                # A conversation carries on without her name in every line
                # (owner, 2026-11-30: "hi umbra9" -> "how will we do that" went
                # unanswered until he said her name again).
                # Told to stop, she stops (live 2026-11-30: "stop talking to me
                # now" and she carried on): no reply, no follow-ups for 30 min
                # unless they call her by name again.
                hush = self.__dict__.setdefault("_hushed", {})
                if (spoken_to or self._in_convo(target, nick, message)) and _TOLD_TO_STOP.search(message):
                    hush[nick.lower()] = time.time()
                    getattr(self, "_convo", {}).pop(nick.lower(), None)
                    print(f"[irc_bridge] {nick} told me to stop — going quiet with them", flush=True)
                    return
                if spoken_to:
                    hush.pop(nick.lower(), None)
                follow_up = (not (asked or spoken_to) and self._in_convo(target, nick, message)
                             and time.time() - hush.get(nick.lower(), 0) > 1800
                             and not _ACK_ONLY.match(message)
                             and nick.lower() not in getattr(self, "_pending", set()))
                if follow_up:
                    print(f"[irc_bridge] {nick} is still talking to me — answering without my name", flush=True)
                if asked or spoken_to or follow_up:
                    prompt = message[len(config.PREFIX) + 3:] if asked else message
                    if self.ask_luna(target, nick, prompt):
                        return
                elif self._owner_away_mention(target, nick, message):
                    # Owner away (owner, 2026-11-29): someone mentions Vikram while
                    # he is not here and DarkClaw is not either — answer them like
                    # his friend covering for him. DarkClaw does this when present.
                    if self.ask_luna(target, nick, message, note=_AWAY_NOTE):
                        return

                # Luna's own commands (.ping, .roll, .weather …). Runs before
                # the bridge-mapping check so they work in any channel she is
                # in, not only a bridged one.
                if message.startswith(config.PREFIX):
                    # The memory commands come FIRST, because they cannot answer
                    # from this thread: they read Discord history, the call is
                    # async, and blocking the IRC reader for it would stall the
                    # relay for everyone in the room. They go to Discord's loop
                    # and the answer arrives through the queue, exactly as .ai
                    # already does.
                    target, message = self._room_for_command(target, nick, message)
                    if self.try_switch_command(target, nick, message):
                        return
                    if self.try_trivia_command(target, nick, message):
                        return
                    if self.try_ai_toggle_command(target, nick, message):
                        return
                    if self.try_nsfw_command(target, nick, message):
                        return
                    if self.try_follow_command(target, nick, message):
                        return
                    if self.try_owner_memory(target, nick, message):
                        return
                    if self.try_media_command(target, nick, message):
                        return
                    if self.try_memory_command(target, nick, message):
                        return
                    if self.try_host_command(target, nick, message):
                        return
                    try:
                        from shared_cmds import SharedCommands
                        sc = SharedCommands.get(self.bot, self)
                        reply = sc.dispatch_irc(nick, message, target)
                        if reply:
                            cmd = message[len(config.PREFIX):].split()[0].lower() \
                                if message.startswith(config.PREFIX) else ""
                            self._deliver_command_reply(cmd, nick, target, str(reply))
                            return
                    except Exception as e:  # noqa: BLE001 — never kill the reader
                        print(f"[irc_bridge] shared command error: {e}")

                self._maybe_defend_owner(target, nick, message)
                if not message.startswith(config.PREFIX):
                    self._maybe_join_in(target, nick, message)
                disc_ch = self.get_discord_for_irc(target)
                if disc_ch is None:
                    return   # not a bridged channel

                # /me actions
                if message.startswith("\x01ACTION") and message.endswith("\x01"):
                    action = message[7:-1].strip()
                    if relay_state.is_enabled(RELAY_TO_DISCORD):
                        self._relay_to_discord(
                            f"*{nick} {action}*", discord_channel=disc_ch,
                        )
                        relay_state.stats.record_message()
                        relay_state.recent.append(
                            "to_discord", nick, f"*{action}*",
                        )
                    if relay_state.is_enabled(RELAY_TO_STARALIGN):
                        self._relay_to_staralign(nick, f"*{action}*")
                else:
                    if relay_state.is_enabled(RELAY_TO_DISCORD):
                        self._relay_to_discord(
                            f"**[{_room_label(target)}]** `{nick}`: {message}",
                            discord_channel=disc_ch,
                        )
                        relay_state.stats.record_message()
                        relay_state.recent.append(
                            "to_discord", nick, message[:200],
                        )
                    if relay_state.is_enabled(RELAY_TO_STARALIGN):
                        self._relay_to_staralign(nick, message)
                return

            # ── PM to Luna — ignored (relay-only bot) ──
            return

        # JOIN
        m = re.match(r"^:([^!]+)!\S+\s+JOIN\s+:?(\S+)", line)
        if m and m.group(1).lower() == (self._nick or "").lower():
            # In at last: forget the refusals so a later one starts fresh.
            self._locked_out.pop(m.group(2).lower().lstrip(":"), None)
            _room = m.group(2).lstrip(":")
            if self._is_ours_room(_room):
                threading.Timer(2.0, lambda c=_room: self._raw(f"WHO {c} %tna,152")).start()
            elif time.time() - self.__dict__.setdefault("_ban_checked", {}).get(_room.lower(), 0) > 6 * 3600:
                # Someone else's room: read its bans and leave if one means us.
                self._ban_checked[_room.lower()] = time.time()
                self.__dict__.setdefault("_ban_check", {})[_room.lower()] = []
                threading.Timer(2.5, lambda c=_room: self._raw(f"MODE {c} b")).start()
        if m:
            nick    = m.group(1)
            channel = m.group(2)
            ch_low  = channel.lower()
            disc_ch = self.get_discord_for_irc(ch_low)
            with self._nicks_lock:
                self._nicks.setdefault(ch_low, set()).add(nick)
            me = nick.lower() in ((self._nick or "").lower(), config.IRC_NICK.lower())
            if not me and self._joinlog_wanted(ch_low):
                # extended-join: ":n!u@h JOIN #chan <account|*> :realname"
                rest = line.split(" JOIN ", 1)[1].split()
                acct = rest[1] if len(rest) > 1 and rest[1] not in ("*", "0") \
                    and not rest[1].startswith(":") else ""
                self._joinlog(f"➡️ `{nick.replace('`', chr(39))}` joined {channel} — "
                              f"`{self._host_of(line)}`"
                              + (f" · account `{acct}`" if acct else " · unregistered"))
            try:
                self._host.on_join(channel, nick)
            except Exception as e:  # noqa: BLE001
                print(f"[host] on_join: {e}", flush=True)
            if nick.lower() == config.IRC_NICK.lower():
                # No NAMES here. The server sends the member list (353/366) on
                # every JOIN by itself; asking again doubled the traffic at
                # connect and the flood shield dropped all five requests.
                pass
            else:
                try:
                    self.moderator.check_join(channel, nick)
                except Exception as e:  # noqa: BLE001
                    print(f"[irc_bridge] join check error: {e}")
            return

        # PART — the server sends "PART :#batcave" (colon before the room,
        # probed live 2026-11-30). Reading ":#batcave" as the room left every
        # departed nick in the member list: she kept naming people who had left.
        m = re.match(r"^:([^!]+)!\S+\s+PART\s+:?(\S+)", line)
        if m:
            nick    = m.group(1)
            channel = m.group(2)
            ch_low  = channel.lower()
            disc_ch = self.get_discord_for_irc(ch_low)
            with self._nicks_lock:
                self._nicks.get(ch_low, set()).discard(nick)
            if self._joinlog_wanted(ch_low):
                why = line.split(" :", 1)[1][:120] if " :" in line else ""
                self._joinlog(f"⬅️ `{nick.replace('`', chr(39))}` left {channel} — "
                              f"`{self._host_of(line)}`" + (f" · {why}" if why else ""))
            return

        # QUIT
        m = re.match(r"^:([^!]+)!\S+\s+QUIT\s+:(.*)", line)
        if m:
            nick = m.group(1)
            with self._nicks_lock:
                was_in = [c for c, ns in self._nicks.items() if nick in ns]
                for ch_nicks in self._nicks.values():
                    ch_nicks.discard(nick)
            logged = [c for c in was_in if self._joinlog_wanted(c)]
            if logged:
                self._joinlog(f"🚪 `{nick.replace('`', chr(39))}` quit ({', '.join(sorted(logged))}) — "
                              f"`{self._host_of(line)}` · {m.group(2)[:120]}")
            return

        # KICK — parity with Dracula's auto-rejoin (owner request 2026-10-11).
        # When Luna/Andromeda is the one kicked from a room she belongs in
        # (home / shadow / follow), revert to the base nick (NickServ may have
        # bumped her), then rejoin after a 3s cool-off. Kicked FROM a room
        # that isn't ours? Just track the membership change, don't fight back.
        m = re.match(r"^:([^!]+)!\S+\s+KICK\s+:?(\S+)\s+(\S+)", line)
        if m:
            kicker  = m.group(1)
            channel = m.group(2)
            victim  = m.group(3)
            ch_low  = channel.lower()
            with self._nicks_lock:
                self._nicks.get(ch_low, set()).discard(victim)
            if self._joinlog_wanted(ch_low):
                why = line.split(" :", 1)[1][:120] if " :" in line else ""
                self._joinlog(f"👢 `{victim.replace('`', chr(39))}` kicked from {channel} by "
                              f"`{kicker.replace('`', chr(39))}`" + (f" · {why}" if why else ""))
            # Is it US? Compare both the current rotated nick and the base.
            me_now  = (self._nick or "").lower()
            me_base = (config.IRC_NICK or "").lower()
            if victim.lower() in (me_now, me_base):
                # Our own rooms we go straight back to. Someone else's room (shadow,
                # follow, extra) after its op removed us — never: walking back in is
                # how a bot gets banned (2026-12-22).
                belongs = self._is_ours_room(ch_low)
                if not belongs:
                    self._keep_out(channel, f"kicked by {kicker}", FOREVER)
                if belongs:
                    self.bot_log(f"👢 Kicked from {channel} by {kicker} — going back in.")
                    print(f"[irc_bridge] Kicked from {channel} by {kicker} — "
                          f"reverting nick and rejoining in 3s.", flush=True)
                    # If we were rotated, take the base nick back first; a
                    # rejoin under a Guest-ish name is how a bot gets banned
                    # instead of let back in.
                    if me_now != me_base and config.IRC_NICKSERV_PASS:
                        try:
                            self._raw(f"PRIVMSG NickServ :GHOST {config.IRC_NICK} "
                                      f"{config.IRC_NICKSERV_PASS}")
                            self._raw(f"NICK {config.IRC_NICK}")
                        except Exception:
                            pass
                    threading.Timer(3.0, lambda c=channel: self._raw(f"JOIN {c}")).start()
                else:
                    print(f"[irc_bridge] Kicked from {channel} by {kicker} — "
                          f"not a home/shadow/follow room, staying out.", flush=True)
            return

    # ── StarAlign relay ────────────────────────────────────────────────────────

    def _relay_to_staralign(self, nick: str, text: str) -> None:
        """Thread-safe: forward an IRC message to StarAlign bridge room.

        The Vampire/BatBot IRC nick is relayed as the shared "bot"
        identity so it shows on StarAlign as "bot", not a Guest.
        """
        if self.loop is None or not self.loop.is_running():
            return
        batbot_nick = (getattr(config, "BATBOT_IRC_NICK", "") or "").strip().lower()
        # By host as well as by name. Matching on the nick alone meant a bot that
        # renamed — which is now something they do on purpose — would show up on
        # StarAlign as a stranger.
        is_bot = (bool(batbot_nick) and nick.strip().lower() == batbot_nick) \
            or self.is_one_of_ours(nick)
        asyncio.run_coroutine_threadsafe(
            relay_to_staralign(
                username="bot" if is_bot else nick,
                text=text,
                kind="bot" if is_bot else "user",
            ),
            self.loop,
        )

    # ── Admin relay (owner-visible mirror of non-home room chatter) ────────
    # ── Discord join/leave log (owner request 2026-10-18) ────────────────────
    # Every JOIN / PART / QUIT / KICK / NICK in the home rooms, with the
    # user@host the server shows, posted to a Discord log channel — so the owner
    # can see who came and went, from where, and spot an attacker returning
    # under a new nick from the same host.
    #
    # Batched: lines collect for 10s and go as ONE Discord message, so a raid
    # of fifty joins is a single post rather than fifty that trip Discord's
    # rate limit. Target: LUNA_JOINLOG_CHANNEL (name or numeric id); if unset,
    # the first Discord channel whose name contains "leave" (the server already
    # has a join-and-leave-logs channel), else "bot-logs". LUNA_JOINLOG=off
    # disables it; LUNA_JOINLOG_ALL=on also logs shadow and followed rooms.

    def _joinlog_wanted(self, room: str) -> bool:
        if os.getenv("LUNA_JOINLOG", "on").strip().lower() in ("0", "off", "false", "no"):
            return False
        r = (room or "").lower()
        if r in self._home_rooms():
            return True
        if os.getenv("LUNA_JOINLOG_ALL", "").strip().lower() in ("1", "on", "true", "yes"):
            return r in (self._shadow or set()) or r in {c.lower() for c in (self._follow or set())}
        return False

    @staticmethod
    def _host_of(line: str) -> str:
        """'user@host' from ':nick!user@host COMMAND ...', or ''."""
        pfx = line.split(" ", 1)[0].lstrip(":")
        return pfx.split("!", 1)[1] if "!" in pfx else ""

    def _joinlog(self, text: str) -> None:
        if not hasattr(self, "_joinlog_lock"):
            self._joinlog_lock = threading.Lock()
            self._joinlog_buf: List[str] = []
            self._joinlog_timer = None
        with self._joinlog_lock:
            self._joinlog_buf.append(f"`{time.strftime('%H:%M:%S', time.gmtime())}` {text}")
            if len(self._joinlog_buf) > 300:          # a raid must not eat RAM
                del self._joinlog_buf[:-300]
            if self._joinlog_timer is None:
                t = threading.Timer(10.0, self._joinlog_flush)
                t.daemon = True
                self._joinlog_timer = t
                t.start()

    def _joinlog_flush(self) -> None:
        with self._joinlog_lock:
            lines, self._joinlog_buf = self._joinlog_buf, []
            self._joinlog_timer = None
        if not lines or self.loop is None or not self.loop.is_running():
            return
        # Discord caps a message at 2000 chars; pack lines into chunks under it.
        chunks, cur = [], ""
        for ln in lines:
            if len(cur) + len(ln) + 1 > 1900:
                chunks.append(cur)
                cur = ""
            cur += ln + "\n"
        if cur:
            chunks.append(cur)
        asyncio.run_coroutine_threadsafe(self._joinlog_post(chunks), self.loop)

    def _joinlog_channel(self):
        """The Discord channel the join/leave log goes to (and .find reads)."""
        want = (os.getenv("LUNA_JOINLOG_CHANNEL", "") or "").strip()
        ch = self._get_bridge_channel(want) if want else None
        if ch is None and not want and self.bot:
            for g in self.bot.guilds:
                ch = next((c for c in g.text_channels if "leave" in c.name.lower()), None)
                if ch:
                    break
        if ch is None:
            ch = self._get_bridge_channel("bot-logs")
        return ch

    async def _joinlog_post(self, chunks: List[str]) -> None:
        ch = self._joinlog_channel()
        if ch is None:
            if not getattr(self, "_joinlog_warned", False):
                self._joinlog_warned = True
                print("[irc_bridge] join log: no Discord channel found "
                      "(set LUNA_JOINLOG_CHANNEL) — join/leave lines are not being posted.",
                      flush=True)
            return
        for c in chunks:
            try:
                await ch.send(c[:2000])
            except Exception as e:             # noqa: BLE001
                print(f"[irc_bridge] join log send error: {e}", flush=True)
                return

    def _admin_relay(self, source_room: str, nick: str, message: str) -> None:
        """Pipe a watcher-room line to a dedicated Discord admin channel so
        the owner can scan non-home IRC traffic from mobile. Rate-limited
        per-source-room (6 lines / 60s per room): more than that is unreadable
        on mobile and would blow Discord's rate limits with a busy recruit
        room. Owner-set 2026-10-07; dormant if LUNA_ADMIN_CHANNEL is empty."""
        admin_ch = (getattr(config, "LUNA_ADMIN_CHANNEL", "") or "").strip()
        if not admin_ch:
            return                             # feature off
        now = time.time()
        history = getattr(self, "_admin_relay_history", None)
        if history is None:
            history = {}                       # source_room(lower) -> [ts, ts]
            self._admin_relay_history = history
        key = (source_room or "").lower()
        recent = [t for t in history.get(key, []) if now - t < 60.0]
        if len(recent) >= 6:
            return                             # busy room, drop silently
        recent.append(now)
        history[key] = recent
        # Keep the map bounded so an unbounded number of distinct rooms
        # cannot grow it forever.
        if len(history) > 50:
            for k in list(history)[:25]:
                history.pop(k, None)
        # Discord markdown-safe. We truncate to 400 chars because long IRC
        # lines (quoted blocks, pastes) are unreadable on mobile anyway.
        text = f"[`{source_room}`] **{nick}**: {(message or '')[:400]}"
        try:
            self._relay_to_discord(text, discord_channel=admin_ch)
        except Exception as e:                 # noqa: BLE001
            print(f"[irc_bridge] admin relay post error: {e}")

    # ── Discord relay ─────────────────────────────────────────────────────────

    def _relay_to_discord(self, text: str, system: bool = False,
                          discord_channel: str = None):
        """Thread-safe: post a message to the correct Discord bridge channel."""
        if self.loop is None or not self.loop.is_running():
            # The other silent drop on this path. IRC runs on its own thread and
            # hands work to Discord's event loop; if that loop is missing or has
            # stopped, every relayed line was discarded without a word, which
            # looks identical to "the bridge is fine but nobody is talking".
            # Say it once — repeating it per message would bury the room's log.
            if not self._warned_no_loop:
                self._warned_no_loop = True
                print("[irc_bridge] NO EVENT LOOP — nothing is reaching Discord. "
                      "The bridge was started before the Discord client was ready, "
                      "or the client has stopped.")
            return
        self._warned_no_loop = False
        asyncio.run_coroutine_threadsafe(
            self._post_discord(text, discord_channel),
            self.loop,
        )

    async def _post_discord(self, text: str, discord_channel: str = None):
        channel = self._get_bridge_channel(discord_channel)
        if channel is None:
            # Do NOT drop this silently. A missing Discord channel used to make
            # a whole room's relay vanish with no error anywhere: #batcave went
            # across because a channel called "batcave" happened to exist, and
            # the emoji room did not, and nothing ever said so. Complain once
            # per target and name what is actually available.
            want = (discord_channel or getattr(config, "BRIDGE_CHANNEL", "")).lower()
            if want not in self._missing_targets:
                self._missing_targets.add(want)
                have = ", ".join(
                    sorted(c.name for g in self.bot.guilds for c in g.text_channels)
                )[:400] if self.bot else "(no guilds yet)"
                print(f"[irc_bridge] NO DISCORD CHANNEL for '{want}' — relay from that "
                      f"IRC room is going nowhere. Channels I can see: {have}")
            return
        try:
            await channel.send(text[:2000])
        except Exception as e:
            print(f"[irc_bridge] Discord send error: {e}")

    def _get_bridge_channel(self, channel_name: str = None):
        """Find the Discord channel to post into.

        Accepts a numeric channel ID as well as a name. Names are the friendly
        option and the fragile one: a room called "#🅱🅰🆃🅲🅰🆅🅴" cannot always be
        reproduced as a Discord channel name, and one character of difference
        matches nothing. An ID is ASCII, stable, and survives a rename.
        """
        name = (channel_name or getattr(config, "BRIDGE_CHANNEL", "")).lower()
        if not name:
            return None
        if name.isdigit() and self.bot:
            ch = self.bot.get_channel(int(name))
            if ch is not None:
                return ch
        for guild in (self.bot.guilds if self.bot else []):
            ch = next(
                (c for c in guild.text_channels if c.name.lower() == name),
                None,
            )
            if ch:
                return ch
        return None

    # Nick changes, rate-limited at the last possible moment.
    #
    # The owner's reason for wanting the Guest#### loop fixed at all: "i dont wanna
    # be banned cause of fast nick changes". This network kills for nick flooding,
    # and a reconnect loop that reclaims its name on every attempt is precisely
    # that shape. Guarding the individual call sites is not enough — the next one
    # written will not know — so the ceiling sits on the wire itself.
    #
    # Six in five minutes is generous for a bot that should change nick twice per
    # connect at most, and far under anything the server objects to.
    def trust_loaded(self) -> bool:
        """Whether the trust list has ever arrived. Until it has, we know
        nothing about who is exempt, and acting on that ignorance is what
        removed somebody the owner had just trusted."""
        return self._trust_loaded

    def is_trusted(self, nick: str) -> bool:
        n = str(nick or "").lower()
        if not n:
            return False
        if n in self._trusted:
            return True
        # Entries can be hostmasks rather than names — "*!*@hazel.sees.u.peek"
        # is what ,protect writes — so a regular who changes nick is still
        # covered.
        host = (self._hosts.get(n) or "")
        if host:
            ident = f"{n}!{host}".lower()
            for entry in self._trusted:
                if any(ch in entry for ch in "!@*") and fnmatch(ident, entry):
                    return True
        return False

    def is_one_of_ours(self, nick: str) -> bool:
        """One of our own bots, known by the host rather than the name.

        BATBOT_IRC_NICK is a NICK, and a nick is exactly what rotation changes.
        A vhost belongs to the connection, so Dracula@Sat.Chit.Ananda stays
        recognisable whatever it is currently called.
        """
        acct = self.__dict__.get("_acct", {}).get(str(nick).lower())
        if acct:
            import hashlib
            if hashlib.sha256(acct.lower().encode()).hexdigest()[:16] in config.OUR_ACCOUNT_HASHES:
                return True
        host = (self._hosts.get(str(nick).lower()) or "").split("@")[-1].lower()
        if not host:
            return False
        return any(host == h or host.endswith("." + h) for h in config.IRC_OUR_HOSTS)

    def nick_limit(self) -> int:
        """Longest nick this server accepts.

        From the server's own 005 when it has said, and the configured value
        until then — 005 arrives before we are anywhere near rotating, so in
        practice this is always the real number.
        """
        try:
            said = getattr(self, "_isupport", {}).get("NICKLEN", 0)
            return max(9, int(said) or config.IRC_NICK_MAXLEN)
        except (TypeError, ValueError):
            return config.IRC_NICK_MAXLEN

    def _is_home_room(self, irc_ch: str) -> bool:
        """A bridged room, or one named at boot. These are the job and are never
        auto-parted — leaving one silently would take the relay down, which is
        the kind of quiet failure that goes unnoticed for hours."""
        c = irc_ch.lower()
        with self._map_lock:
            if c in self._i2d:
                return True
        boot = {x.strip().lower() if x.strip().startswith("#") else f"#{x.strip().lower()}"
                for x in os.getenv("IRC_EXTRA_CHANNELS", "").split(",") if x.strip()}
        return c in boot

    def followed_rooms(self) -> Set[str]:
        return set(self._follow)

    def follow_add(self, irc_ch: str) -> bool:
        """Bring a room into the follow set and join it now. Event-driven only —
        an op's command or an INVITE — never a timer."""
        ch = irc_ch if irc_ch.startswith("#") else f"#{irc_ch}"
        self._follow.add(ch)
        self._last_activity[ch.lower()] = time.time()   # grace period before idle-part
        if self._connected:
            self._raw(f"JOIN {ch}")
        return True

    def _is_bridged(self, irc_ch: str) -> bool:
        """A room whose messages are relayed to Discord. Leaving one of THESE
        would take the relay down, so a manual leave refuses only these — unlike
        the idle sweep, which also spares boot rooms. Everything else can be
        left on request."""
        with self._map_lock:
            return irc_ch.lower() in self._i2d

    def follow_remove(self, irc_ch: str) -> bool:
        """Leave a room on request. Parts anything that is not a bridged relay
        room — including boot/extra rooms, which is what the owner could not get
        her out of before (the old check treated those as un-leaveable too)."""
        ch = irc_ch if irc_ch.startswith("#") else f"#{irc_ch}"
        self._follow.discard(ch)
        if self._connected and not self._is_bridged(ch):
            self._raw(f"PART {ch} :leaving on request")
            return True
        if self._is_bridged(ch):
            return False        # bridged: refused, caller explains
        return True

    def _follow_sweep(self) -> None:
        """Leave followed rooms that have gone quiet. Home rooms are exempt, and
        this only ever PARTS — the rejoin is an INVITE or a command, so there is
        no join/part churn for the network to punish."""
        if not (self._follow_on and self._connected):
            return
        now = time.time()
        for ch in list(self._follow):
            c = ch.lower()
            if self._is_home_room(ch):
                continue
            last = self._last_activity.get(c)
            # Unknown last-activity gets a grace stamp rather than an instant
            # part: a room we just joined has simply not spoken yet.
            if last is None:
                self._last_activity[c] = now
                continue
            if now - last > _FOLLOW_IDLE:
                self._raw(f"PART {ch} :quiet in here — back when there is life")
                self._follow.discard(ch)
                self._last_activity.pop(c, None)
                print(f"[irc_bridge] Left {ch}: no activity for "
                      f"{int((now - last) / 60)} min.")

    def _rotation_allowed(self) -> bool:
        now = time.time()
        self._rotations_at = [t for t in self._rotations_at if now - t < 3600]
        return len(self._rotations_at) < config.IRC_NICK_MAX_PER_HOUR

    def _revert_nick(self, why: str) -> None:
        """Back to the name the room knows, and stop rotating for now."""
        self._pending_rotation = ""
        if self._wanted_nick.lower() != config.IRC_NICK.lower():
            print(f"[irc_bridge] Reverting to {config.IRC_NICK} — {why}")
            self._wanted_nick = config.IRC_NICK
        # Unconditional, so a bot that never rotates behaves exactly as before.
        if self._nick.lower() != config.IRC_NICK.lower():
            self._reclaim_nick()

    def _next_rotation_name(self, with_number: bool = False, force_base: str = "") -> str:
        """The next name to ask for.

        The owner's design: "i want it to be done by the bot itself that it can
        change to a different id can add a number on back of it to avoid any
        conflicts." The number is what makes it work with no setup — Luna47 is
        almost certainly not registered to anyone, so NickServ has no reason to
        force a rename, and it still reads as obviously her.

        On a retry the base is not re-chosen: the name that came back taken is
        the one to number.
        """
        now = self._nick.lower()
        base = force_base
        if not base:
            # A genuinely different name — not the one she wears, and not the
            # bare stem of it either, since Selene -> Selene12 is precisely the
            # "just changing numbers" that was rejected.
            # No pool given: a fresh random name every time (utils/nickmaker.py),
            # never the same one twice (owner, 2026-12-22).
            if not config.IRC_NICK_POOL:
                if self._nickmaker is None:
                    from utils.nickmaker import NickMaker
                    self._nickmaker = NickMaker("indian", avoid=lambda n: n.lower() in self._unusable_names,
                                                max_len=self.nick_limit())
                pick = self._nickmaker.next(self._nick or "")
                if pick:
                    return pick
            stem = now.rstrip("0123456789")
            bank = config.IRC_NICK_POOL or config.IRC_DEFAULT_NAMES
            options = [n for n in bank
                       if n.lower() not in (now, stem)
                       and n.lower() not in self._unusable_names]
            if not options:
                return ""
            base = random.choice(options)
        limit = self.nick_limit()
        # Plain name first: the number is for CONFLICTS, not for naming.
        if not with_number and len(base) <= limit and base.lower() != now:
            return base
        trunk = base[:max(3, limit - 3)]
        for _ in range(25):
            candidate = f"{trunk}{random.randint(2, 99)}"
            if candidate.lower() != now:
                return candidate
        return ""

    def _rotate_nick(self) -> bool:
        if not config.IRC_NICK_ROTATE:
            return False
        if not self._connected or self._pending_rotation:
            return False
        if not self._rotation_allowed():
            return False
        # with_number=True so every rotation picks a numbered variant (e.g.
        # "Selene47" not bare "Selene"). A bare pool name may already belong
        # to a real registered user; the collision pattern alone got Dracula
        # G-lined on 2026-10-09 even when IDENTIFY targeted the right account.
        nxt = self._next_rotation_name(with_number=True)
        if not nxt:
            return False
        # Still subject to the flood ceiling below: two limits that can only
        # ever make each other stricter is the right shape for something that
        # gets you killed for being wrong.
        if not self._nick_allowed():
            return False
        self._pending_rotation = nxt
        self._rotation_numbered = False
        self._rotations_at.append(time.time())
        print(f"[irc_bridge] Rotating {self._nick} -> {nxt}")
        self._raw(f"NICK {nxt}")
        # Owner-only visibility: private NOTICE to each configured owner nick
        # so Vikram can see rotations happening without spamming the room (and
        # without strangers correlating base-nick -> rotation-nick, which is
        # the whole point of the rotation).
        try:
            from shared_cmds import OWNERS_IRC
            for owner_nick in OWNERS_IRC:
                self._raw(f"NOTICE {owner_nick} :\x02[rotation]\x02 {self._nick} -> {nxt}")
        except Exception:
            pass            # never block the rotation
        threading.Timer(30.0, self._clear_pending_rotation, args=(nxt,)).start()
        return True

    def _rotation_tick(self, now: float = None) -> None:
        """Decide, once per sweep, whether it is time to rotate — and advance the
        clock only when a rotation actually FIRES.

        The clock used to advance unconditionally, so a first attempt that failed
        (the flood budget briefly spent by the connect/reclaim NICKs) still burned
        the whole interval and left the bot on its base nick — Luna1 — for up to
        90 minutes after every connect. Every reconnect starts as Luna1 by design;
        this is what decides how long it stays that way, and the answer is "as
        short as the flood limit allows".
        """
        if not (self._connected and config.IRC_NICK_ROTATE):
            return
        now = time.time() if now is None else now
        if now - self._last_rotate <= config.IRC_NICK_ROTATE_MIN * 60:
            return
        if self._rotate_nick():
            self._last_rotate = now
        else:
            # Retry on the next sweep, not a full interval later — but not this
            # same line either, so a spent budget is not hammered.
            self._last_rotate = now - config.IRC_NICK_ROTATE_MIN * 60 + 20

    def _clear_pending_rotation(self, asked_for: str) -> None:
        """A request the server never answered must not block every later one."""
        if self._pending_rotation == asked_for:
            self._pending_rotation = ""

    _NICK_MAX = 6
    _NICK_WINDOW = 300

    def _nick_allowed(self) -> bool:
        now = time.time()
        self._nick_times = [t for t in getattr(self, "_nick_times", []) if now - t < self._NICK_WINDOW]
        if len(self._nick_times) >= self._NICK_MAX:
            if now - getattr(self, "_nick_gripe", 0) > 300:
                self._nick_gripe = now
                print(f"[irc_bridge] Refusing to change nick again — {len(self._nick_times)} "
                      f"in {self._NICK_WINDOW}s. This network kills for nick flooding, and "
                      "whatever is asking needs fixing, not retrying.")
            return False
        self._nick_times.append(now)
        return True

    # Protective shield: hard cap on outbound rate so a loop that calls _raw
    # tightly can never flood-kill the bot. Dracula has a 2 lines/sec pacer;
    # Luna had NOTHING between code and server. HybridIRC's RecvQ limit is
    # roughly 10 lines/sec sustained — the 2026-10-06 Carfax drop proved it.
    # Everyday traffic is well under the cap; a dropped non-protocol line is
    # survivable, a server flood-kill is not.
    # 10/s is what this network TOLERATES, not a target to sit on: a bridge at
    # the ceiling is one burst away from the kill the shield exists to prevent,
    # and protocol lines (PING/PONG/QUIT) bypass the cap entirely. Six leaves
    # that headroom without losing ordinary traffic.
    _FLOOD_LIMIT = 6
    _FLOOD_WINDOW_SEC = 1.0
    _FLOOD_EXEMPT = ("PING", "PONG", "QUIT")

    _HOLD_MAX = 300

    def _hold(self, msg: str) -> None:
        """Queue a line the shield could not send yet; drain it shortly."""
        lock = self.__dict__.setdefault("_hold_lock", threading.Lock())
        with lock:
            q = self.__dict__.setdefault("_held", deque())
            urgent = bool(re.match(r"^(PRIVMSG (NickServ|ChanServ) |NICK |JOIN |PASS |USER |CAP )", msg, re.I))
            if len(q) >= self._HOLD_MAX:
                if not urgent:
                    if not getattr(self, "_hold_full_logged", False):
                        self._hold_full_logged = True
                        print(f"[irc_bridge] ★ send backlog full ({self._HOLD_MAX}) — dropping ordinary lines "
                              f"until it drains: {msg[:60]}", flush=True)
                    return
                q.pop()                              # make room for a login, drop the newest ordinary line
            if urgent:
                q.appendleft(msg)
            else:
                q.append(msg)
            if not getattr(self, "_hold_timer_on", False):
                self._hold_timer_on = True
                threading.Timer(1.0 / self._FLOOD_LIMIT, self._drain_held).start()

    def _drain_held(self) -> None:
        lock = self.__dict__.setdefault("_hold_lock", threading.Lock())
        with lock:
            q = self.__dict__.setdefault("_held", deque())
            msg = q.popleft() if q else None
            self._hold_timer_on = False
            if not q:
                self._hold_full_logged = False
        if msg is not None:
            self._raw(msg)                           # goes back through the cap
            with lock:
                if self._held and not self._hold_timer_on:
                    self._hold_timer_on = True
                    threading.Timer(1.0 / self._FLOOD_LIMIT, self._drain_held).start()

    def _leak_blocked(self, msg: str) -> bool:
        """Nothing about the plumbing (service notices, keys, error traces,
        provider status) goes to a room or a non-owner. Logged once per reason
        per 10 minutes — never silent. See utils/leak_guard.py."""
        try:
            from shared_cmds import OWNERS_IRC
            owners = {o.lower() for o in OWNERS_IRC}
        except Exception:  # noqa: BLE001
            owners = set()
        why = line_leak(msg, lambda n: n.lower() in owners)
        if not why:
            return False
        seen = getattr(self, "_leak_logged", None)
        if seen is None:
            seen = self._leak_logged = {}
        if time.time() - seen.get(why, 0) > 600:
            seen[why] = time.time()
            print(f"[irc_bridge] LEAK blocked an outgoing line ({why}): {msg[:90]}", flush=True)
        return True

    # The switches and auto AI make themselves on first use, so a bridge built
    # without __init__ (tests, a half-started bridge) still works.
    _nickmaker = None

    @property
    def _switches(self):
        sw = self.__dict__.get("_switches_obj")
        if sw is None:
            from utils.switches import Switches
            sw = self.__dict__["_switches_obj"] = Switches()
        return sw

    @_switches.setter
    def _switches(self, v):
        self.__dict__["_switches_obj"] = v

    @property
    def _autoai(self):
        a = self.__dict__.get("_autoai_obj")
        if a is None:
            from utils.autoai import AutoAi
            a = self.__dict__["_autoai_obj"] = AutoAi()
        return a

    @_autoai.setter
    def _autoai(self, v):
        self.__dict__["_autoai_obj"] = v

    def _notify_mods(self, text: str) -> None:
        """A private notice to the owner and the operators present in our rooms."""
        from shared_cmds import is_strict_owner
        sent = set()
        for room in self._home_rooms():
            here = list(self._nicks.get(room.lower(), set()))
            if any(self.is_one_of_ours(n) and n.lower() != (self._nick or "").lower() for n in here):
                continue          # DarkClaw is here and tells the mods herself
            for n in here:
                k = n.lower()
                if k in sent or k == (self._nick or "").lower() or self.is_one_of_ours(n):
                    continue
                if is_strict_owner(n) or self.has_prefix(room, n):
                    sent.add(k)
                    self._notice(n, text)

    def _is_ours_room(self, room: str) -> bool:
        r = (room or "").lower()
        # Bridged rooms and the trust room: ours. Boot "extra" rooms (#desiadda…) are
        # other people's rooms she sits in, and can refuse or remove her like any other.
        try:
            return r in self._home_rooms() or r == (TRUST_CHANNEL or "").lower()
        except Exception:  # noqa: BLE001 — unsure: treat as ours, never block our own room
            return True

    def _keep_out(self, room: str, why: str, secs: float = 86400) -> None:
        """Someone else's room refused or removed us: do not knock for a day (or
        a week after a kick). 2026-12-22: #friendschatroom.net was joined 34 times
        in one run — it is full and forwards everyone to #PakChaT."""
        if not room or self._is_ours_room(room):
            return
        k = room.lower()
        stay = self._stay_out_map()
        was = stay.get(k)
        until = 0 if secs == FOREVER else time.time() + secs
        stay[k] = (until, why)
        try:
            self._switches.stay_out[k] = [until, why]
            self._switches.persist()
        except Exception as e:  # noqa: BLE001
            print(f"[stayout] not saved: {e}", flush=True)
        self._shadow.discard(room) if hasattr(self._shadow, "discard") else None
        if not was or (was[0] and not until):
            how = "until the owner says .join" if not until else f"for {round(secs / 3600)}h"
            print(f"[stayout] {room}: {why} — staying out {how}", flush=True)
            self.bot_log(f"🚪 Staying out of {room} {how} — {why}.")

    def _stay_out_map(self) -> dict:
        """Live stay-out list, seeded once from the saved one."""
        d = self.__dict__.get("_stay_out")
        if d is None:
            d = self.__dict__["_stay_out"] = {}
            try:
                for k, v in self._switches.stay_out.items():
                    d[k] = (float(v[0] or 0), str(v[1]))
            except Exception:  # noqa: BLE001
                pass
        return d

    def _staying_out(self, room: str) -> bool:
        stay = self._stay_out_map()
        e = stay.get((room or "").lower())
        if not e:
            return False
        if e[0] and time.time() > e[0]:
            stay.pop(room.lower(), None)
            try:
                self._switches.stay_out.pop(room.lower(), None); self._switches.persist()
            except Exception:  # noqa: BLE001
                pass
            return False
        return True

    # ── #bot-logs (owner, 2026-12-22): what the owner should read when away ──
    def bot_log(self, text: str, who: str = "") -> None:
        """Post one line to the Discord #bot-logs channel. Kicks, bans, lockouts,
        switches — never chat, never users' addresses. 20 per 10 minutes, and the
        same line not twice in 10 minutes. DarkClaw's arrive as ::log over the
        trust room and come through here too."""
        line = re.sub(r"[\x00-\x1f]", "", str(text or ""))[:300]
        if not line:
            return
        now = time.time()
        seen = self.__dict__.setdefault("_botlog_seen", {})
        sent = self.__dict__.setdefault("_botlog_sent", [])
        if now - seen.get(line, 0) < 600:
            return
        sent[:] = [t for t in sent if now - t < 600]
        if len(sent) >= 20:
            return
        seen[line] = now; sent.append(now)
        if len(seen) > 200:
            for k in [k for k, v in seen.items() if now - v > 600]:
                seen.pop(k, None)
        line = self._platform_safe(line) if hasattr(self, "_platform_safe") else line
        stamp = time.strftime("%H:%M", time.gmtime())
        msg = f"`{stamp}` **{who or 'Andromeda'}** {line}"
        print(f"[botlog] {who or 'me'}: {line}", flush=True)
        if self.loop is None or not self.loop.is_running():
            return
        asyncio.run_coroutine_threadsafe(self._bot_log_post(msg), self.loop)

    async def _bot_log_post(self, msg: str) -> None:
        name = (os.getenv("BOT_LOG_CHANNEL", "") or getattr(config, "ALERT_CHANNEL", "") or "bot-logs").lstrip("#")
        ch = self._get_bridge_channel(name)
        if ch is None:
            if not self.__dict__.get("_botlog_warned"):
                self._botlog_warned = True
                print(f"[botlog] no Discord channel '{name}' — reports are not being posted.", flush=True)
            return
        try:
            await ch.send(msg[:2000])
        except Exception as e:  # noqa: BLE001
            print(f"[botlog] send error: {e}", flush=True)

    _PLATFORM = re.compile(r"github|gh_pat|kv-sync|relay-notes|batcaveirc", re.I)

    def _platform_safe(self, msg: str) -> str:
        """Nothing said on IRC names where the bots run or keep things (owner,
        2026-12-22). A room chat line that does is dropped; a notice is reworded."""
        s = str(msg)
        if not self._PLATFORM.search(s) and not re.search(r"\bworkflow", s, re.I):
            return s
        if re.match(r"^(?:@\S+ )?PRIVMSG #", s, re.I) and self._PLATFORM.search(s):
            print("[scrub] dropped a room line that named the platform", flush=True)
            return ""
        for pat, to in ((r"https?://(api\.)?github(usercontent)?\.com\S*", ""), (r"\bGitHub Actions\b", "my host"),
                        (r"\bGitHub's\b", "storage's"), (r"\bon GitHub\b", "in storage"), (r"\bto GitHub\b", "to storage"),
                        (r"\bGitHub\b", "storage"), (r"\bGH_PAT\b", "the save key"), (r"\bworkflow(s)?\b", r"job\1"),
                        (r"\bkv-sync-07\b|\brelay-notes-3\b|\bbatcaveirc/\S+", "my setup")):
            s = re.sub(pat, to, s, flags=re.I)
        return s

    def _raw(self, msg: str):
        if not self._sock:
            return
        if self._leak_blocked(msg):
            return
        msg = self._platform_safe(msg)
        if not msg:
            return
        sw = getattr(self, "_switches", None)
        if sw is not None and not sw.allows(msg, self._is_ours_room):
            return
        if msg[:5].upper() == "JOIN ":
            rooms = [r for r in msg[5:].split(" ")[0].split(",") if r and (self._is_ours_room(r) or not self._staying_out(r))]
            if not rooms:
                return
            msg = "JOIN " + ",".join(rooms)
        try:
            # PING/PONG/QUIT bypass the cap: the protocol requires them to go
            # through promptly, and they are small, bounded and self-driven
            # so they can never themselves be the source of a flood.
            up = (msg or "").lstrip().upper()
            if not up.startswith(self._FLOOD_EXEMPT):
                now = time.time()
                recent = getattr(self, "_recent_sends", None)
                if recent is None:
                    recent = []
                    self._recent_sends = recent
                # In-place prune of entries past the window.
                cutoff = now - self._FLOOD_WINDOW_SEC
                while recent and recent[0] < cutoff:
                    recent.pop(0)
                if len(recent) >= self._FLOOD_LIMIT:
                    # Over the cap: HOLD the line and send it a moment later,
                    # never drop it. Dropping is how her NickServ IDENTIFY was
                    # lost at every start (2026-11-29) — never logged in, so
                    # ChanServ never gave her ops. Logins and ChanServ go to the
                    # front of the wait; the rate still never exceeds the cap.
                    self._hold(msg)
                    return
                recent.append(now)
            self._sock.sendall(f"{msg}\r\n".encode("utf-8"))
        except Exception as e:  # noqa: BLE001 — never let an outbound error kill the bridge
            print(f"[irc_bridge] _raw send error: {e}")
