"""Brownie-point trivia for #batcave (owner, 2026-12-05: "ask random questions
to users in #batcave that you can fetch from #trivia room and assign points to
them. people can win brownie points and get appreciation and ranking from bots
when they are on upper ranks").

  Harvester — reads the #trivia room's own bot silently and keeps each question
              with the answer it reveals. Formats differ between trivia bots, so
              A question is the poster's line just before "answer space: ---";
              the answer is its "Answer: X" and must fit that shape (see the
              class docstring for why, 2026-12-22).
  Board     — brownie points that survive restarts (sealed, like the owner's
              memory), ranks, and a line of praise when someone climbs into the
              top three.
Pure apart from the injected clock; the bridge does the room I/O and saving."""
from __future__ import annotations

import json
import re
import time

_COLOURS = re.compile(r"\x03\d{0,2}(,\d{1,2})?|[\x02\x0f\x16\x1d\x1f]")
_Q_PREFIX = re.compile(r"^\W*(?:q(?:uestion)?\s*#?\d*\s*[:.)\-]|\d{1,4}\s*[.):\-]|\[[^\]]{1,30}\])\s*", re.I)
_ANS = re.compile(r"(?:the\s+)?(?:correct\s+)?answer\s*(?:was|is|:|=|-)\s*[:\-]?\s*[\"“'«]?\s*([^\"”'».!?\n]{1,60})", re.I)
_SKIP = re.compile(r"\b(hint|clue|points?|score|streak|next question|starting|stopped|time'?s up)\b", re.I)
MAX_BANK = 300


def clean(text: str) -> str:
    return " ".join(_COLOURS.sub("", str(text or "")).split())


class Harvester:
    """Pairs each #trivia question with the answer its bot reveals.

    2026-12-22 (owner: "the trivia answers are not matching with the questions
    sometimes"). Two faults, both from the real room's format:
      * "Winner: Glytch Answer: you have lost Time: 45.734 Streak: 2 ..." was
        kept as "you have lost Time: 45" — the score fields after the answer
        were never cut off, so most learned answers could not be matched.
      * the open question was simply the last line ending in "?". A round whose
        question had no "?" (or ended without a reveal) left the previous one
        open, and the next round's answer was paired with it.
    The room's bot prints "Here's your hint, answer space: -- --- - -----" right
    after each question: the exact shape of the answer. A pair is now kept only
    when the revealed answer fits that shape (word count and word lengths), and
    entries learned before this check are dropped on load (they cannot be
    re-checked)."""

    def __init__(self, bank=None, now=time.time):
        self.now = now
        # [question, [answer], mask] — only shape-checked entries survive a restart.
        self.bank: list[list] = [list(x) for x in (bank or [])
                                 if isinstance(x, (list, tuple)) and len(x) == 3]
        self.last: dict[str, str] = {}                       # poster -> last question-like line
        self.pending: dict[str, tuple[str, str, float]] = {}  # poster -> (question, mask, when)
        self.added = 0

    def feed(self, nick: str, text: str) -> tuple[str, str] | None:
        """A #trivia line. Returns (question, answer) when a pair is learned."""
        t, k = clean(text), str(nick or "").lower()
        m = _MASK.search(t)
        if m:
            q = self.last.pop(k, "")
            if q:
                self.pending[k] = (q, " ".join(m.group(1).split()), self.now())
            return None
        a = _REVEAL.search(t)
        if a:
            got = self.pending.pop(k, None)
            self.last.pop(k, None)
            if not got:
                return None
            q, mask, at = got
            ans = _tidy_answer(a.group(1))
            if self.now() - at <= 300 and ans and fits(ans, mask):
                return self._keep(q, ans, mask)
            return None
        if _HINT.match(t) or len(t.split()) < 3:
            return None
        # Any other line from the poster starts a new round: forget the old one.
        self.pending.pop(k, None)
        q = _Q_PREFIX.sub("", t).strip()
        if 12 <= len(q) <= 220:
            self.last[k] = q
        else:
            self.last.pop(k, None)
        return None

    def _keep(self, q: str, ans: str, mask: str):
        low = q.lower()
        if any(x[0].lower() == low for x in self.bank):
            return None
        self.bank.append([q, [ans], mask])
        self.bank = self.bank[-MAX_BANK:]
        self.added += 1
        return q, ans


_MASK = re.compile(r"answer\s+space\s*:\s*([^\w]*?[-_][^\w]*)$", re.I)
_REVEAL = re.compile(r"(?:the\s+)?(?:correct\s+)?answer\s*(?:was|is|:|=)\s*[:\-]?\s*(.+)$", re.I)
_HINT = re.compile(r"^\W*(?:\d+(?:st|nd|rd|th)\s+)?(?:hint|clue)\b", re.I)
_FIELDS = re.compile(r"\s+(?:time|streak|points?|wpm|rank|winner|score)\s*:.*$", re.I)


def _tidy_answer(raw: str) -> str:
    a = _FIELDS.sub("", raw).strip()
    a = a.strip(" \"“”'«».!:-")
    return a if 1 <= len(a) <= 60 and len(a.split()) <= 8 else ""


def fits(answer: str, mask: str) -> bool:
    """Does the answer have the shape the trivia bot announced?"""
    return [len(w) for w in answer.split()] == [len(w) for w in mask.split()]


class Board:
    """Brownie points. JSON {nick_lower: [display_nick, points]}."""

    def __init__(self, raw: str = ""):
        self.scores: dict[str, list] = {}
        try:
            d = json.loads(raw) if raw else {}
            if isinstance(d, dict):
                self.scores = {k: [str(v[0]), int(v[1])] for k, v in d.items() if isinstance(v, list) and len(v) == 2}
        except (ValueError, TypeError):
            pass
        self.dirty = False

    def ranking(self) -> list[tuple[str, int]]:
        return [(v[0], v[1]) for _, v in sorted(self.scores.items(), key=lambda kv: (-kv[1][1], kv[0]))]

    def rank_of(self, nick: str) -> int:
        k = nick.lower()
        for i, (k2, _) in enumerate(sorted(self.scores.items(), key=lambda kv: (-kv[1][1], kv[0]))):
            if k2 == k:
                return i + 1
        return 0

    def award(self, nick: str, pts: int = 1) -> tuple[int, int, int]:
        """(new points, old rank, new rank)."""
        old = self.rank_of(nick)
        k = nick.lower()
        cur = self.scores.get(k, [nick, 0])
        self.scores[k] = [nick, cur[1] + pts]
        self.dirty = True
        return self.scores[k][1], old, self.rank_of(nick)

    def praise(self, nick: str, old: int, new: int) -> str:
        """A line when someone climbs into the top three, else ''."""
        if not new or new > 3 or (old and old <= new):
            return ""
        return {1: f"and {nick} takes the #1 spot on the brownie board 🍫👑",
                2: f"{nick} climbs to #2 on the brownie board, watch out up top 🍫",
                3: f"{nick} just made the top 3 of the brownie board 🍫"}[new]

    def top(self, n: int = 5) -> str:
        r = self.ranking()[:n]
        return ("Brownie board: " + " · ".join(f"#{i + 1} {nick} ({p})" for i, (nick, p) in enumerate(r))) if r \
            else "Brownie board is empty — answer a trivia question to get on it."

    def dumps(self) -> str:
        return json.dumps(self.scores, separators=(",", ":"))
