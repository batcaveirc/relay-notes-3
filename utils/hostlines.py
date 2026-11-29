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
QUESTIONS, OPEN, INTRO, ALONE, PAIR = (_P[k] for k in ("QUESTIONS", "OPEN", "INTRO", "ALONE", "PAIR"))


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
        q = self.question()
        rest = _fill(self._template(INTRO), n=n, x=x, q=q) if x else _fill(self._template(ALONE), q=q)
        return f"{_fill(self._pick(OPEN), n=n)}, {rest}"

    def pair(self, a: str, b: str) -> str:
        return _fill(self._template(PAIR), a=a, b=b, q=self.question())

    def recent(self) -> list[str]:
        return self.used_q[-12:]

    def note_ai(self, line: str) -> None:
        self.used_q = (self.used_q + [str(line)[:160]])[-30:]
