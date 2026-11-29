"""Spot disrupters in the shadow rooms, so DarkClaw can keep them out of ours.

Owner, 2026-11-29: "keep the shadow room joins because we can spot a
distrupter that abuses in those room we can automatically kick them when they
enter our room using bots reasoning of trouble causing ip/username".

Andromeda only WATCHES the shadow rooms (she never speaks there). A line is
read with the same patterns DarkClaw uses (clapback.js ABUSE/THREAT/SEVERE and
abuse.js SLURS). Shadow rooms swear casually, so one rude line is not enough:

  - a threat or a slur          → flagged at once
  - abuse twice within 30 min   → flagged

A flag carries the nick, the host (a cloak survives a nick change) and why;
the bridge sends it to DarkClaw as ::flag, and DarkClaw kicks on arrival.
"""
from __future__ import annotations

import re
import time

# Aimed at someone — "kill time", "this song kills" and "acid rock" are chat.
_YOU = r"(?:you|u|tujhe|tumhe)"
THREAT = re.compile(
    r"\b(?:kill|murder|rape|stab|slit)\s+(?:you|u|ur|your|yr|tujhe|tumhe|tere|teri|tera)\b"
    rf"|\b(?:shoot|hang)\s+{_YOU}\b"                                   # not "shoot your shot"
    rf"|\b(?:will|gonna|i'?ll|i\s+will)\s+(?:find|hunt|beat)\s+{_YOU}\b"  # not "find your vibe"
    # Hindi order puts the target first: "teri behen ko rape karunga".
    r"|\b(?:teri|tera|tere|tujhe|tumhe|tumhari|tumhara)\b[^.!?]{0,25}\b(?:rape|maar\s*(?:dunga|denge|daalunga)|kill)\b"
    r"|\b(?:acid\s+attack|doxx?(?:ing)?)\b", re.I)
SLUR = re.compile(r"\b(?:gashti|randi|chinal|bhosdike|bhosdiwale|madarchod|madrchod|behenchod|bhenchod"
                  r"|bahenchod|lundtopi|gaandu|chutmarike)\b", re.I)
ABUSE = re.compile(r"\b(?:bitch|whore|slut|bastard|asshole|arsehole|dickhead|motherfucker|piece\s+of\s+shit"
                   r"|scum|chutiya|chutiye|haramkhor|kutta|kamina|fuck\s+you)\b", re.I)

WINDOW = 30 * 60.0
FLAG_AGAIN_AFTER = 6 * 3600.0


class DisrupterWatch:
    def __init__(self, now=time.time):
        self.now = now
        self.hits: dict[str, list[float]] = {}
        self.flagged: dict[str, float] = {}

    def check(self, nick: str, msg: str) -> str:
        """Return a reason to flag `nick` for this line, or ""."""
        k = (nick or "").lower()
        if not k or not msg:
            return ""
        t = self.now()
        # "Never flagged" must not read as "flagged at time 0".
        if k in self.flagged and t - self.flagged[k] < FLAG_AGAIN_AFTER:
            return ""                                   # already flagged recently
        why = ""
        if THREAT.search(msg):
            why = "threat"
        elif SLUR.search(msg):
            why = "slur"
        elif ABUSE.search(msg):
            recent = [x for x in self.hits.get(k, []) if t - x < WINDOW] + [t]
            self.hits[k] = recent
            if len(recent) >= 2:
                why = "repeated abuse"
        if why:
            self.flagged[k] = t
            self.hits.pop(k, None)
        if len(self.hits) > 2000:
            self.hits = {n: v for n, v in self.hits.items() if v and t - v[-1] < WINDOW}
        return why
