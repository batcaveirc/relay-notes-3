"""`.autoai` - keep a room talking the way a real regular does (owner, 2026-12-22).
Mirror of DarkClaw's autoai.js: join in on open lines people say to the room, now
and then, never on a conversation between two others, never twice running; a quiet
room with people in it gets one light opener now and then.
"""
from __future__ import annotations

import os
import random
import re
import time

MIN = 60
DEF = dict(gap_after_ours=float(os.getenv("AUTOAI_GAP_SEC", "150")), lines_since_ours=2, per_hour=12,
           p_question=0.6, p_line=0.25, quiet_after=8 * MIN, quiet_humans=3, opener_gap=20 * MIN)
ACK = re.compile(r"^(ok+|okay|k+|hm+|hmm+|lol+|lmao+|haha+|hehe+|ya+|yes+|yeah|yep|no+|nope|nah|acha+|achha|thik|theek|hi+|hey+|hello|bye+|gn|gm|brb|ty|thx|thanks|wow|nice|cool|sure|same|true|right)[\s!.?]*$", re.I)
ASKS_ROOM = re.compile(r"\?|\b(anyone|anybody|someone|everyone|guys|koi|kaun|kisi|who('?s| is)?|what do you|kya (scene|chal|haal))\b", re.I)
JOIN_NOTE = ("Nobody spoke to you: this was said to the whole room and you are joining in, "
             "the way a regular does. One short, natural reaction to what they said - witty or warm, "
             "not a question back every time, never a greeting, never their name at the start. "
             "If there is nothing worth adding, answer with just: SKIP")


class AutoAi:
    def __init__(self, now=time.time, rnd=random.random, **opts) -> None:
        self.o = {**DEF, **opts}
        self.now = now
        self.rnd = rnd
        self.rooms: dict = {}

    def _st(self, room: str) -> dict:
        return self.rooms.setdefault(room.lower(), {"joins": [], "last_opener": 0.0})

    def decide(self, room: str, msg: str, from_us: bool = False, aimed_elsewhere: bool = False,
               last_ours_at: float = 0.0, human_lines_since_ours: int = 0) -> str:
        msg = (msg or "").strip()
        if from_us or not msg or re.match(r"^[,.!$/@]|^\x01", msg):
            return ""
        if ACK.match(msg) or len(msg.split()) < 3 or aimed_elsewhere:
            return ""
        t = self.now()
        if last_ours_at and t - last_ours_at < self.o["gap_after_ours"]:
            return ""
        if last_ours_at and human_lines_since_ours < self.o["lines_since_ours"]:
            return ""
        st = self._st(room)
        st["joins"] = [x for x in st["joins"] if t - x < 60 * MIN]
        if len(st["joins"]) >= self.o["per_hour"]:
            return ""
        q = bool(ASKS_ROOM.search(msg))
        if self.rnd() >= (self.o["p_question"] if q else self.o["p_line"]):
            return ""
        return "an open question to the room" if q else "an open line"

    def joined(self, room: str) -> None:
        self._st(room)["joins"].append(self.now())

    def wants_opener(self, room: str, last_line_at: float, last_was_ours: bool, humans: int) -> bool:
        t = self.now()
        st = self._st(room)
        if last_was_ours or humans < self.o["quiet_humans"] or not last_line_at:
            return False
        return t - last_line_at >= self.o["quiet_after"] and t - st["last_opener"] >= self.o["opener_gap"]

    def opener_said(self, room: str) -> None:
        self._st(room)["last_opener"] = self.now()

    def status(self, room: str) -> str:
        t = self.now()
        n = len([x for x in self._st(room)["joins"] if t - x < 60 * MIN])
        return f"joined in {n}x in the last hour (max {self.o['per_hour']})"
