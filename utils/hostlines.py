"""What a host says, built so it never sounds like the same bot twice.

Same material as DarkClaw's hostlines.js (exported to hostlines.json): an
opener, an introduction to someone already here, and a question that is not
asked again until thirty others have been. The AI writes the line first when
the budget allows (host.py); these are the fallback and the variety floor.
"""
from __future__ import annotations

import json
import pathlib
import random
import re

_P = json.loads((pathlib.Path(__file__).parent / "hostlines.json").read_text())
QUESTIONS, OPEN, ONE, NEWBIE_Q = (_P[k] for k in ("QUESTIONS", "OPEN", "ONE", "NEWBIE_Q"))


def _fill(t: str, **v: str) -> str:
    return re.sub(r"\{(\w)\}", lambda m: v.get(m.group(1), m.group(0)), t)


class Lines:
    def __init__(self, rnd=random.random):
        self.rnd = rnd
        self.used_q: list[str] = []
        self.used_t: list[str] = []

    def _pick(self, pool: list[str]) -> str:
        return pool[int(self.rnd() * len(pool)) % len(pool)]

    def question(self) -> str:
        fresh = [q for q in QUESTIONS if q not in self.used_q]
        q = self._pick(fresh or QUESTIONS)
        self.used_q = (self.used_q + [q])[-(len(QUESTIONS) - 1):]   # all used before any repeats
        return q

    def _template(self, pool: list[str]) -> str:
        fresh = [t for t in pool if t not in self.used_t]
        t = self._pick(fresh or pool)
        self.used_t = (self.used_t + [t])[-4:]
        return t

    def welcome(self, n: str, x: str = "") -> str:
        """A short hello to the newcomer ONLY, sometimes one light question (2026-12-04:
        "welcome in, sit with X for a bit" was the commonest bot line; 1 in 10 answered).
        `x` is ignored: nobody else is named. Never the same welcome twice running."""
        line = ""
        for _ in range(6):
            opener = _fill(self._pick(OPEN), n=n)
            line = f"{opener}, {self._pick(NEWBIE_Q)}" if self.rnd() < 0.45 else opener
            if line != getattr(self, "_last_welcome", None):
                break
        self._last_welcome = line
        return line

    def pair(self, a: str, b: str = "") -> str:
        """One person, one question — never two strangers paired by name. `b` is ignored."""
        return _fill(self._template(ONE), a=a, q=self.question())

    def recent(self) -> list[str]:
        return self.used_q[-12:]

    def note_ai(self, line: str) -> None:
        self.used_q = (self.used_q + [str(line)[:160]])[-30:]
