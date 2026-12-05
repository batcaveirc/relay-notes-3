"""Brownie-point trivia for #batcave (owner, 2026-12-05: "ask random questions
to users in #batcave that you can fetch from #trivia room and assign points to
them. people can win brownie points and get appreciation and ranking from bots
when they are on upper ranks").

  Harvester — reads the #trivia room's own bot silently and keeps each question
              with the answer it reveals. Formats differ between trivia bots, so
              the parsing is generous: a question is a long line ending in "?"
              from the poster, the answer is the same poster's "answer was X" /
              "Answer: X" / "the answer: X" within a few minutes.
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
    def __init__(self, bank=None, now=time.time):
        self.now = now
        self.bank: list[list] = [list(x) for x in (bank or []) if isinstance(x, (list, tuple)) and len(x) == 2]
        self.pending: dict[str, tuple[str, float]] = {}      # poster -> (question, when)
        self.added = 0

    def feed(self, nick: str, text: str) -> tuple[str, str] | None:
        """A #trivia line. Returns (question, answer) when a pair is learned."""
        t, k = clean(text), str(nick or "").lower()
        a = _ANS.search(t)
        if a and k in self.pending:
            q, at = self.pending.pop(k)
            ans = a.group(1).strip(" -:")
            if self.now() - at <= 300 and 1 <= len(ans) <= 60 and len(ans.split()) <= 6:
                return self._keep(q, ans)
            return None
        if t.endswith("?") and len(t.split()) >= 4 and not _SKIP.search(t):
            q = _Q_PREFIX.sub("", t).strip()
            if 12 <= len(q) <= 220:
                self.pending[k] = (q, self.now())
        return None

    def _keep(self, q: str, ans: str):
        low = q.lower()
        if any(x[0].lower() == low for x in self.bank):
            return None
        self.bank.append([q, [ans]])
        self.bank = self.bank[-MAX_BANK:]
        self.added += 1
        return q, ans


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
