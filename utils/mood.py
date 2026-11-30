"""When she feels like hosting (owner, 2026-11-30): "keep the host mode off
from now on turn it on randomly if you feel like ... give it free will".

Port of DarkClaw's mood.js, hosting half: off at login; now and then a spell
of 20-60 minutes, then a rest of 40-150. An owner's .host on/off holds for
three hours. Pure apart from the injected clock and dice (test_mood.py).
"""
from __future__ import annotations

import random
import time

MIN = 60.0


class Mood:
    def __init__(self, now=time.time, rnd=random.random, log=print,
                 host_chance=0.25, host_spell=(20 * MIN, 60 * MIN),
                 rest_spell=(40 * MIN, 150 * MIN), override=180 * MIN):
        self.now, self.rnd, self.log = now, rnd, log
        self.host_chance, self.host_spell, self.rest_spell, self.override = host_chance, host_spell, rest_spell, override
        self.hosting = False
        self.manual_until = 0.0
        self.host_until = self.now() + self._span(rest_spell) / 2

    def _span(self, lo_hi) -> float:
        lo, hi = lo_hi
        return lo + self.rnd() * (hi - lo)

    def tick(self) -> str:
        """About once a minute. 'on' / 'off' when hosting should flip, else ''."""
        t = self.now()
        if t < self.manual_until or t < self.host_until:
            return ""
        if self.hosting:
            self.hosting = False
            self.host_until = t + self._span(self.rest_spell)
            self.log(f"[mood] done hosting; resting ~{round((self.host_until - t) / MIN)}m")
            return "off"
        if self.rnd() < self.host_chance:
            self.hosting = True
            self.host_until = t + self._span(self.host_spell)
            self.log(f"[mood] feels like hosting for ~{round((self.host_until - t) / MIN)}m")
            return "on"
        self.host_until = t + self._span(self.rest_spell)
        return ""

    def manual(self, on: bool) -> None:
        self.hosting = bool(on)
        self.manual_until = self.host_until = self.now() + self.override
