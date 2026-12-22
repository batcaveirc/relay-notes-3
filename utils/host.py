""".host — Andromeda hosts a room (owner request 2026-11-28).

Same behaviour as DarkClaw's ,host (batcave-vampire host.js), with one
addition and one omission:

  + every 20-35 minutes, while people are actually talking, she asks DarkClaw
    to put a song on: she asks DarkClaw over the bot bus (::play) and DarkClaw
    posts the YouTube link. (It used to be a ",yt <song>" typed in the room.)
  + she invites from #allindiachat.com (LUNA_HOST_SOURCE), or from the room
    named in ".host on #room", into the room
    she is hosting. Never from her home, shadow or trust rooms — inviting out of
    a room is what gets a bot banned there. 1-2 people every 6-12 minutes, only
    while the hosted room is talking.

Load: one decision per room per minute, from lines already in memory. The AI is
asked at most AI_PER_HOUR times an hour across all rooms, and a canned line is
used whenever it is not. Everything she says goes through the bridge's paced
send queue.
"""
from __future__ import annotations

import random
import re
import time
from collections import deque
from datetime import datetime, timedelta, timezone

from utils.hostlines import Lines
from utils.nickrules import invitable, is_minor


def _known_regular(nick: str) -> bool:
    try:
        from utils.regulars import note_for
        return bool(note_for(str(nick).lower()))
    except Exception:  # noqa: BLE001
        return False

MIN = 60.0
FLOW_WINDOW = 4 * MIN
FLOW_LINES = 4
BOT_QUIET = 5 * MIN
LULL_AFTER = 3 * MIN
LULL_WINDOW = 20 * MIN
ICE_GAP = 25 * MIN   # 2026-12-04: was 10 — 1 in 10 unprompted lines got an answer
ICE_PER_HOUR = 2
GREET_WITHIN = 90.0
GREET_GAP = 6 * MIN   # 2026-12-05: was 3 — greeting bursts read as a bot
ACTIVE_WINDOW = 15 * MIN
SONG_GAP_MIN = 20 * MIN
SONG_GAP_MAX = 35 * MIN
SONG_BOT_QUIET = 2 * MIN
AI_PER_HOUR = 10
TICK_EVERY = 60.0
# Back seat: this many people with this many lines in the window means the room
# is carrying itself — no greetings, icebreakers, invites or songs.
SEAT_WINDOW = 10 * MIN
SEAT_PEOPLE = 3
SEAT_LINES = 10
ARRIVAL_WITHIN = 3 * MIN
OPENER_SILENCE = 5 * MIN
INVITE_GAP_MIN = 6 * MIN
INVITE_GAP_MAX = 12 * MIN
# Owner, 2026-11-28: "at least 15 ppl" per batch. The bridge spaces them out.
INVITE_BATCH = int(__import__('os').getenv('HOST_INVITE_BATCH', '15'))
INVITE_AGAIN_AFTER = 24 * 60 * MIN
# Owner, 2026-12-04: "make the bot invite every 5 second till the room is
# talking then only talk or else continue inviting". One invite every this many
# seconds while hosting and the room is NOT talking; none while it is. 0 = the
# old batches every 6-12 minutes.
INVITE_EVERY = float(__import__('os').getenv('HOST_INVITE_EVERY_SEC', '5') or 0)
ROOM_TARGET = 25

GREETING = re.compile(
    r"^(hi+|hey+|hello+|helo|hlo|hii+|yo+|sup|namaste|salam|good (morning|evening|night|afternoon)"
    r"|anyone( here| there| alive)?|koi (hai|h)|kya haal)\b[\s\S]{0,30}$", re.I)

# One person, one question (2026-12-04: pairing strangers got 1 answer in 10).
ICEBREAKERS = (
    "{a} which song would you play for this room right now?",
    "ok {a}: best street food you've ever had, go",
    "{a} chai or coffee, and why are you wrong 😄",
    "{a} what's something you got way too into this year?",
    "{a} rain or winter? defend your answer",
    "so {a}: dream holiday, no budget?",
    "{a} weirdest thing you believed as a kid?",
)
WELCOMES = (
    "welcome in {n} ✨",
    "heyy {n}! glad you're here, how's the day been?",
    "hey {n}! where you joining from?",
    "hii {n}",
)
GREETINGS = (
    "hiii {n} ✨",
    "hey {n}, come sit, we don't bite (mostly)",
    "{n}! hi hi, how's your day been?",
    "welcome {n} 🌙 grab a seat",
    "heyy {n}, nice to see a new face",
)

# Time-of-day playlists (IST). Well-known tracks so the YouTube search lands on
# the real song. Repeats are avoided within the last ten picks.
SONGS = {
    "morning": ["Ilahi Yeh Jawaani Hai Deewani", "Here Comes The Sun Beatles", "Kun Faya Kun",
                "Phir Se Ud Chala", "Good Life OneRepublic", "Ik Vaari Aa"],
    "day": ["Kesariya Brahmastra", "Shape of You Ed Sheeran", "Gallan Goodiyaan", "Levitating Dua Lipa",
            "Badtameez Dil", "Blinding Lights The Weeknd", "Kar Gayi Chull"],
    "evening": ["Tum Hi Ho Aashiqui 2", "Perfect Ed Sheeran", "Raabta", "Channa Mereya",
                "Photograph Ed Sheeran", "Agar Tum Saath Ho", "Kabira Yeh Jawaani"],
    "night": ["Tujhe Kitna Chahne Lage", "Night Changes One Direction", "Khairiyat", "Let Her Go Passenger",
              "Kaun Tujhe", "Pal Pal Dil Ke Paas", "Shayad Love Aaj Kal", "Hold On Chord Overstreet"],
}

_IST = timezone(timedelta(hours=5, minutes=30))


def _part_of_day(ts: float) -> str:
    h = datetime.fromtimestamp(ts, _IST).hour
    if 5 <= h < 11:
        return "morning"
    if 11 <= h < 17:
        return "day"
    if 17 <= h < 22:
        return "evening"
    return "night"


class Host:
    """Pure decision logic. The bridge supplies the side effects:

    say(chan, text)          queue a line
    is_ours(nick)            any of our bots, including herself
    me()                     her current nick
    dj_in(chan)              DarkClaw's current nick in that room, or ""
    ai(prompt, done)         ask the model; call done(text_or_None) later
    log(text)
    """

    def __init__(self, say, is_ours, me, dj_in, ai=None, log=print,
                 now=time.time, rnd=random.random, ai_per_hour=AI_PER_HOUR,
                 members=None, prefixed=None, invite=None, is_owner=None, play=None, is_regular=None):
        self.say, self.is_ours, self.me, self.dj_in = say, is_ours, me, dj_in
        # play(chan, song) asks DarkClaw for the song over the bot bus, so the
        # room sees the link and not a typed ",yt …" (2026-11-30: 42 commands
        # typed by the bots themselves read as machinery). None: say it.
        self.play = play
        # members(chan) -> nicks present; prefixed(chan, nick) -> holds any
        # status there; invite(nick, chan) sends the INVITE.
        self.members = members or (lambda ch: [])
        self.prefixed = prefixed or (lambda ch, n: True)
        self.invite = invite
        # The owner is never paired up or handed newcomers: they run the room,
        # the host introduces GUESTS to each other.
        self.is_owner = is_owner or (lambda n: bool(re.match(r"^(vikram|vampire)", str(n), re.I)))
        # A regular coming back is not a newcomer (2026-12-20: "hey hey Ruchi, you
        # new here or just quiet?" — "I am older than you here").
        self.is_regular = is_regular or _known_regular
        self.invited: dict[str, float] = {}
        self.say_lines = Lines(rnd)      # what she says (self.lines is room history)
        self.ai, self.log, self.now, self.rnd = ai, log, now, rnd
        self.ai_per_hour = ai_per_hour
        self.rooms: dict[str, dict] = {}
        self.lines: dict[str, deque] = {}
        self.ai_calls: list[float] = []
        self._last_tick = 0.0

    # ── switch ──────────────────────────────────────────────────────────
    def on(self, chan: str, source: str = "") -> dict:
        k = chan.lower()
        if k in self.rooms:
            self.rooms[k]["source"] = source or self.rooms[k]["source"]
        if k not in self.rooms:
            t = self.now()
            self.rooms[k] = dict(chan=chan, since=t, last_ice=0.0, ice=[], last_greet=0.0,
                                 greet_for=None, last_song=t, song_gap=self._song_gap(),
                                 songs=deque(maxlen=10), greeted=0, icebreakers=0,
                                 played=0, busy=False, dj_missing_logged=False,
                                 source=source, last_invite=0.0, invite_gap=self._invite_gap(),  # first batch at once
                                 invited_n=0)
        return self.rooms[k]

    def off(self, chan: str) -> bool:
        return self.rooms.pop(chan.lower(), None) is not None

    def is_on(self, chan: str) -> bool:
        return chan.lower() in self.rooms

    def status(self, chan: str) -> str:
        s = self.rooms.get(chan.lower())
        if not s:
            return "Host mode is OFF here."
        mins = round((self.now() - s["since"]) / MIN)
        dj = self.dj_in(s["chan"]) or "not in this room"
        src = (f"inviting from {s['source']} ({s['invited_n']} so far)" if s["source"]
               else "not inviting (name a room: .host on #room)")
        return (f"Host mode ON for {mins}m — {s['icebreakers']} icebreakers, {s['greeted']} greetings, "
                f"{s['played']} songs (DJ: {dj}), {src}. Right now: {self._mood(s['chan'])}.")

    # ── input ───────────────────────────────────────────────────────────
    def on_join(self, chan: str, nick: str) -> None:
        s = self.rooms.get(chan.lower())
        if s is None or not nick or self.is_ours(nick):
            return
        s.setdefault("arrivals", []).append((nick, self.now()))

    def on_line(self, chan: str, nick: str, msg: str) -> None:
        """Every line in a room she is in, hers included (so she knows she spoke)."""
        k = chan.lower()
        if k not in self.rooms:
            return
        self.lines.setdefault(k, deque(maxlen=60)).append((self.now(), nick, msg))
        s = self.rooms[k]
        if self.is_ours(nick) or not GREETING.match((msg or "").strip()):
            return
        g = s["greet_for"]
        if g and g[0].lower() != nick.lower() and self.now() - g[1] <= GREET_WITHIN:
            s["greet_for"] = None          # somebody answered the earlier hello
            return
        s["greet_for"] = (nick, self.now())

    # ── helpers ─────────────────────────────────────────────────────────
    def _invite_gap(self) -> float:
        return INVITE_GAP_MIN + self.rnd() * (INVITE_GAP_MAX - INVITE_GAP_MIN)

    def _eligible(self, s: dict) -> list:
        t = self.now()
        home = s["chan"]
        present = {n.lower() for n in self.members(home)}
        out = []
        for src, n in ((r, n) for r in s["source"].split(",") if r for n in self.members(r)):
            k = n.lower()
            # Same judgement as DarkClaw's recruiter: feminine target, never a
            # minor, solicitation, service or bot (utils/nickrules.py).
            if (k in present or self.is_ours(n) or self.prefixed(src, n) or not invitable(n)
                    or t - self.invited.get(k, 0.0) < INVITE_AGAIN_AFTER):
                continue
            out.append(n)
        return out

    def invite_step(self) -> None:
        """Call every few seconds. While a hosted room is not talking, invite one
        person every INVITE_EVERY seconds; once it is talking, stop and let the
        chat carry it. Up to ROOM_TARGET people; nobody twice in 24 hours."""
        if INVITE_EVERY <= 0 or self.invite is None:
            return
        t = self.now()
        if t < getattr(self, "paused_until", 0.0):
            return
        for s in list(self.rooms.values()):
            chan = s["chan"]
            if s.get("busy") or not s["source"] or t - s.get("last_one", 0.0) < INVITE_EVERY:
                continue
            talking = self._flowing(chan) or self._back_seat(chan)
            if talking:
                if not s.get("talk_logged"):
                    s["talk_logged"] = True
                    self.log(f"[host] {chan}: the room is talking — inviting paused")
                continue
            if s.get("talk_logged"):
                s["talk_logged"] = False
                self.log(f"[host] {chan}: the room went quiet — inviting again")
            if len([n for n in self.members(chan) if not self.is_ours(n)]) >= ROOM_TARGET:
                continue
            pool = self._eligible(s)
            s["last_one"] = t
            if not pool:
                if t - s.get("empty_logged", 0.0) > 10 * MIN:
                    s["empty_logged"] = t
                    seen = sum(len(self.members(r)) for r in s["source"].split(",") if r)
                    self.log(f"[host] {chan}: nobody eligible to invite from {s['source']} ({seen} visible there)")
                continue
            who = pool[int(self.rnd() * len(pool)) % len(pool)]
            self.invited[who.lower()] = t
            self.invite(who, chan)
            s["invited_n"] += 1

    def pause_invites(self, seconds: float, why: str) -> None:
        """The server asked us to slow down: stop inviting for a while."""
        self.paused_until = self.now() + seconds
        self.log(f"[host] invites paused for {int(seconds // 60)} min — {why}")

    def _maybe_invite(self, s: dict) -> None:
        if INVITE_EVERY > 0:
            return                      # invite_step() does it, one at a time
        t = self.now()
        if not s["source"] or self.invite is None or t - s["last_invite"] < s["invite_gap"]:
            return
        # No "is anyone talking?" test: the owner wants an empty room FILLED
        # first, then started ("its not inviting people and starting the room").
        humans = [n for n in self.members(s["chan"]) if not self.is_ours(n)]
        if len(humans) >= ROOM_TARGET:
            return
        s["last_invite"], s["invite_gap"] = t, self._invite_gap()
        pool = self._eligible(s)
        n = min(len(pool), INVITE_BATCH)
        picked = []
        for _ in range(n):
            who = pool.pop(int(self.rnd() * len(pool)) % len(pool))
            self.invited[who.lower()] = t
            self.invite(who, s["chan"])
            picked.append(who)
        s["invited_n"] += len(picked)
        if picked:
            self.log(f"[host] {s['chan']}: invited {', '.join(picked)} from {s['source']}")
        else:
            # Never silent: an empty source room looked exactly like a working one.
            seen = sum(len(self.members(r)) for r in s["source"].split(",") if r)
            self.log(f"[host] {s['chan']}: nobody eligible to invite from {s['source']} "
                     f"({seen} people visible there)")

    def _song_gap(self) -> float:
        return SONG_GAP_MIN + self.rnd() * (SONG_GAP_MAX - SONG_GAP_MIN)

    def _human(self, chan: str, within: float) -> list:
        t = self.now()
        return [e for e in self.lines.get(chan.lower(), ()) if t - e[0] <= within and not self.is_ours(e[1])]

    def _ours_within(self, chan: str, within: float) -> bool:
        t = self.now()
        return any(t - e[0] <= within and self.is_ours(e[1]) for e in self.lines.get(chan.lower(), ()))

    def _flowing(self, chan: str) -> bool:
        lines = self._human(chan, FLOW_WINDOW)
        return len(lines) >= FLOW_LINES and len({e[1].lower() for e in lines}) >= 2

    def _back_seat(self, chan: str) -> bool:
        lines = self._human(chan, SEAT_WINDOW)
        return len(lines) >= SEAT_LINES and len({e[1].lower() for e in lines}) >= SEAT_PEOPLE

    def _mood(self, chan: str) -> str:
        if self._back_seat(chan):
            return "the room is busy — taking a back seat, not inviting either"
        if self._flowing(chan):
            return "chat is flowing, staying quiet"
        if self._ours_within(chan, BOT_QUIET):
            return "one of us spoke recently, waiting"
        return "watching for a lull" if self._human(chan, LULL_WINDOW) else "room is silent"

    def _ai_allowed(self) -> bool:
        t = self.now()
        self.ai_calls = [x for x in self.ai_calls if t - x < 60 * MIN]
        if self.ai is None or len(self.ai_calls) >= self.ai_per_hour:
            return False
        self.ai_calls.append(t)
        return True

    def _emit(self, s: dict, text: str) -> None:
        self.say(s["chan"], text)
        self.lines.setdefault(s["chan"].lower(), deque(maxlen=60)).append((self.now(), self.me(), text))

    # ── the minute ──────────────────────────────────────────────────────
    def tick(self, force: bool = False) -> None:
        t = self.now()
        if not force and t - self._last_tick < TICK_EVERY:
            return
        self._last_tick = t
        for s in list(self.rooms.values()):
            s.setdefault("arrivals", [])
            if s["busy"]:
                continue
            try:
                self._tick_room(s)
            except Exception as e:        # noqa: BLE001 — never kill the reader
                self.log(f"[host] tick {s['chan']}: {e}")

    def _tick_room(self, s: dict) -> None:
        t, chan = self.now(), s["chan"]
        # Owner, 2026-11-28: once enough people are in the conversation the host
        # "can take back seat and let others talk". Resumes when it slows.
        if self._back_seat(chan):
            if not s.get("seated"):
                s["seated"] = True
                self.log(f"[host] {chan}: room is busy, taking a back seat")
            return
        if s.get("seated"):
            s["seated"] = False
            self.log(f"[host] {chan}: room slowed down, hosting again")
        # Invitations first, whatever the room is doing (an INVITE never
        # interrupts anyone).
        self._maybe_invite(s)
        quiet = self._flowing(chan) or self._ours_within(chan, BOT_QUIET)

        # People who just arrived — mostly the ones we invited.
        # Only people still in the room — never somebody who already left.
        here = {n.lower() for n in self.members(chan)}
        s["arrivals"] = [a for a in s["arrivals"] if t - a[1] <= ARRIVAL_WITHIN and a[0].lower() in here
                         and not is_minor(a[0]) and not self.is_regular(a[0])]
        # Greet only newcomers who SAY something after arriving, one at a time
        # (2026-12-05: with invites every 5 s, greeting every joiner was a flood).
        spoke_up = [a for a in s["arrivals"]
                    if any(e[1].lower() == a[0].lower() and e[0] >= a[1] for e in self._human(chan, t - a[1] + 1))]
        if not quiet and spoke_up and t - s["last_greet"] >= GREET_GAP:
            names = [spoke_up[-1][0]]
            s["arrivals"] = [a for a in s["arrivals"] if a not in spoke_up]
            s["last_greet"] = t
            s["greeted"] += len(names)
            who = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
            # Hand them to somebody already here: whoever spoke last, else
            # anyone present who is not one of the newcomers.
            new = {n.lower() for n in names}
            spoke = [e[1] for e in reversed(self._human(chan, 30 * MIN))]
            here_now = self._here(chan)
            pool = [n for n in spoke + self.members(chan) if n.lower() not in new and not self.is_ours(n)
                    and n.lower() in here_now and not is_minor(n) and not self.is_owner(n)]
            # Nobody else is named any more (2026-12-04), so nobody else has to be here.
            self._welcome(s, who, "", self._human(chan, LULL_WINDOW))
            return

        g = s["greet_for"]
        if g and t - g[1] > GREET_WITHIN:
            s["greet_for"] = g = None
        if g and not quiet and t - s["last_greet"] >= GREET_GAP:
            s["greet_for"] = None
            answered = any(e[0] > g[1] and e[1].lower() != g[0].lower() for e in self._human(chan, t - g[1]))
            if not answered and g[0].lower() in self._here(chan) and not is_minor(g[0]):
                s["last_greet"] = t
                s["greeted"] += 1
                self._emit(s, random.choice(GREETINGS).replace("{n}", g[0]))
                return

        if not quiet:
            recent = self._human(chan, LULL_WINDOW)
            here = self._here(chan)
            people = [n for n in dict.fromkeys(e[1] for e in recent) if n.lower() in here and not is_minor(n)
                      and not self.is_owner(n)]
            s["ice"] = [x for x in s["ice"] if t - x < 60 * MIN]
            ice_ok = t - s["last_ice"] >= ICE_GAP and len(s["ice"]) < ICE_PER_HOUR
            if (len(people) >= 2 and recent and t - recent[-1][0] >= LULL_AFTER and ice_ok):
                self._icebreak(s, people[-2:], recent)
                return
            # A SILENT room with people in it: start a conversation between two.
            silent_for = t - recent[-1][0] if recent else float("inf")
            present = [n for n in self.members(chan) if not self.is_ours(n) and not is_minor(n)
                       and not self.is_owner(n) and not re.search(r"serv$|^chanbot$|^cloudbot$", n, re.I)]
            if ice_ok and silent_for >= OPENER_SILENCE and len(present) >= 2:
                pair = sorted(present, key=lambda _: self.rnd())[:2]
                self._icebreak(s, pair, recent)
                return

        # A song while people are talking. Not on top of one of our own lines.
        active = {e[1].lower() for e in self._human(chan, ACTIVE_WINDOW)}
        if len(active) >= 2 and t - s["last_song"] >= s["song_gap"] \
                and not self._ours_within(chan, SONG_BOT_QUIET):
            dj = self.dj_in(chan)
            if not dj:
                if not s["dj_missing_logged"]:
                    self.log(f"[host] {chan}: DarkClaw is not in the room — no song this time")
                    s["dj_missing_logged"] = True
                s["last_song"], s["song_gap"] = t, self._song_gap()
                return
            s["dj_missing_logged"] = False
            pool = [x for x in SONGS[_part_of_day(t)] if x not in s["songs"]] or SONGS[_part_of_day(t)]
            song = pool[int(self.rnd() * len(pool)) % len(pool)]
            s["songs"].append(song)
            s["last_song"], s["song_gap"] = t, self._song_gap()
            s["played"] += 1
            if self.play:
                self.play(s["chan"], song)
            else:
                self._emit(s, f",yt {song}")
            self.log(f"[host] {chan}: asked {dj} for '{song}'")

    def _here(self, chan: str) -> set:
        return {n.lower() for n in self.members(chan)}

    def _names_absent(self, chan: str, line: str) -> bool:
        """Does the line name somebody who is NOT in the room? Left (prachi28,
        fifteen minutes gone) or invited and never came (Ananya23, 2026-11-29)."""
        here = self._here(chan)
        known = {e[1].lower() for e in self.lines.get(chan.lower(), ())}     # everyone ever heard here
        s = self.rooms.get(chan.lower()) or {}
        known |= {a[0].lower() for a in s.get("arrivals", [])}
        known |= set(self.invited)                                          # invited, maybe never joined
        for src in (s.get("source") or "").split(","):
            if src:
                known |= {n.lower() for n in self.members(src)}             # the rooms she invites from
        words = [w for w in re.split(r"[^a-z0-9_\-\[\]{}^|`]+", str(line).lower()) if w]
        return any(w in known and w not in here for w in words)

    def _emit_if_here(self, s: dict, names: list, text: str, since: float = 0.0) -> None:
        """Say it only if everyone it names is still in the room when it is sent,
        and the other bot has not spoken since we decided to (double welcomes)."""
        if since and any(e[0] > since and self.is_ours(e[1]) and e[1].lower() != (self.me() or "").lower()
                         for e in self.lines.get(s["chan"].lower(), ())):
            self.log(f"[host] {s['chan']}: dropped a line — another of our bots spoke first")
            return
        here = self._here(s["chan"])
        if not all(n.lower() in here for n in names if n):
            self.log(f"[host] {s['chan']}: dropped a line — {', '.join(names)} no longer all here")
            return
        self._emit(s, text)

    def _dont_repeat(self) -> str:
        r = self.say_lines.recent()
        return f"\nDo NOT ask anything like these, already asked: {' | '.join(r)}" if r else ""

    def _welcome(self, s: dict, who: str, other: str, recent: list) -> None:
        """A newcomer: greet them like a person would, then hand them to someone."""
        canned = self.say_lines.welcome(who, other)
        if not self._ai_allowed():
            self._emit_if_here(s, re.split(r", | and ", who) + ([other] if other else []), canned)
            return
        talk = "\n".join(f"{n}: {m[:140]}" for _, n, m in recent[-6:])
        prompt = (f"{who} just walked into the room."
                  + (f" {other} is here too." if other else " Nobody else is talking right now.")
                  + (f" Recent lines:\n{talk}\n\n" if talk else "\n\n")
                  + f"Write ONE warm, casual line the way a friendly regular would — not a host, not a "
                    f"bot. Greet {who} by name"
                  + (f" and get them talking with {other} (name both): a fresh, personal question for "
                     f"the two of them, or a hook from the recent chat." if other
                     else ", and ask them something fresh and personal.")
                  + " Under 16 words. Never bring up TV shows or serials - food, weather, traffic, music instead, and not chai again. No explanation. Only mention things that are IN the recent lines — "
                    "never invent what anyone said, posted or did." + self._dont_repeat())
        first = re.split(r",| and ", who)[0].strip()
        s["busy"] = True
        started = self.now()

        def done(text):
            s["busy"] = False
            line = " ".join(str(text or "").split())
            ok = (line and first in line and (not other or other in line) and len(line) <= 240
                  and not self._names_absent(s["chan"], line))
            if ok:
                self.say_lines.note_ai(line)
            self._emit_if_here(s, names, line if ok else canned, started)

        names = re.split(r", | and ", who) + ([other] if other else [])
        try:
            self.ai(prompt, done)
        except Exception:                 # noqa: BLE001
            s["busy"] = False
            self._emit_if_here(s, names, canned)

    def _icebreak(self, s: dict, pair: list, recent: list) -> None:
        t = self.now()
        s["last_ice"] = t
        s["ice"].append(t)
        s["icebreakers"] += 1
        a, b = pair
        canned = self.say_lines.pair(a, b)
        if not self._ai_allowed():
            self._emit(s, canned)
            return
        talk = "\n".join(f"{n}: {m[:140]}" for _, n, m in recent[-8:])
        opening = (f"The room went quiet. {a} and {b} were both here just now. Recent lines:\n{talk}\n\n"
                   if talk else f"The room is silent. {a} and {b} are both here; nobody has spoken yet.\n\n")
        prompt = (opening +
                  f"Say ONE short, casual line, like a friendly regular would, to ONE of {a} or {b} (whoever spoke last), never both: "
                  f"a fresh, specific question or a playful observation (use "
                  f"something either said if you can). Name only that one person. Under 12 words. Never TV shows or serials. No greeting, no "
                  f"explanation. Only mention things that are IN the recent lines — never invent what "
                  f"anyone said, posted or did." + self._dont_repeat())
        s["busy"] = True
        started = self.now()

        def done(text):
            s["busy"] = False
            line = " ".join(str(text or "").split())
            # One name is enough now (no pairing strangers); it must name someone here.
            ok = (line and (a in line or b in line) and len(line) <= 220
                  and not self._names_absent(s["chan"], line))
            if ok:
                self.say_lines.note_ai(line)
            self._emit_if_here(s, [a, b], line if ok else canned, started)

        try:
            self.ai(prompt, done)
        except Exception:                 # noqa: BLE001
            s["busy"] = False
            self._emit(s, canned)
