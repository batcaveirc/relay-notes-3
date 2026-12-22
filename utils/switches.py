"""The owner's switches (2026-12-22), kept across restarts in one small variable.
Mirror of DarkClaw's switches.js.

  .off / .on             - the whole bot does nothing at all, then comes back
  .off #room / .on #room - silent in that one room only
  .autoai #room on|off   - keep the conversation going there (utils/autoai.py)
"""
from __future__ import annotations

import json
import re

_KEEPALIVE = re.compile(r"^(PONG|PING|QUIT|CAP|AUTHENTICATE|USER|PASS|ACCEPT|WHO|WHOIS|NAMES|ISON|USERHOST|PART|NICK)\b", re.I)


class Switches:
    def __init__(self, raw: str = "", save=None, log=print) -> None:
        self.off = False
        self.off_rooms: set[str] = set()
        self.autoai: set[str] = set()
        # Rooms that kicked or banned us, kept across restarts (owner, 2026-12-22).
        # {room: [until_epoch (0 = until the owner says .join), why]}
        self.stay_out: dict = {}
        self.save = save
        self.log = log
        self.bypass = False
        self._saved = ""
        try:
            o = json.loads(raw) if raw else {}
            self.off = bool(o.get("off"))
            self.off_rooms = {str(r).lower() for r in o.get("offRooms", [])}
            self.autoai = {str(r).lower() for r in o.get("autoai", [])}
            self.stay_out = {str(k).lower(): list(v) for k, v in (o.get("stayOut") or {}).items()}
            self._saved = self.json()
        except Exception as e:  # noqa: BLE001
            log(f"[switch] could not read saved switches: {e}")

    def json(self) -> str:
        import time as _t
        now = _t.time()
        stay = {k: v for k, v in self.stay_out.items() if not v[0] or v[0] > now}
        return json.dumps({"off": self.off, "offRooms": sorted(self.off_rooms), "autoai": sorted(self.autoai),
                           "stayOut": stay})

    def persist(self) -> None:
        j = self.json()
        if j == self._saved or not self.save:
            return
        try:
            self.save(j)
            self._saved = j
        except Exception as e:  # noqa: BLE001
            self.log(f"[switch] could not save switches: {e}")

    def silent(self, room: str = "") -> bool:
        return self.off or (bool(room) and room.lower() in self.off_rooms)

    def set_off(self, v: bool, room: str = "") -> None:
        if room:
            (self.off_rooms.add if v else self.off_rooms.discard)(room.lower())
        else:
            self.off = bool(v)
        self.persist()

    def set_auto(self, room: str, v: bool) -> None:
        (self.autoai.add if v else self.autoai.discard)(room.lower())
        self.persist()

    def auto(self, room: str) -> bool:
        return not self.off and bool(room) and room.lower() in self.autoai and room.lower() not in self.off_rooms

    def allows(self, line: str, is_home) -> bool:
        """May this outgoing line go out right now?"""
        if self.bypass:
            return True
        s = re.sub(r"^@\S+ ", "", str(line))
        if self.off:
            if _KEEPALIVE.match(s) or re.match(r"^PRIVMSG (NickServ|HostServ) ", s, re.I) or re.match(r"^MODE [^#]", s):
                return True
            j = re.match(r"^JOIN (\S+)", s, re.I)
            if j:
                return all(is_home(r) for r in j.group(1).split(","))
            return False
        m = re.match(r"^(?:PRIVMSG|NOTICE|INVITE \S+|KICK|TOPIC|MODE) (#\S+)", s, re.I)
        return not (m and m.group(1).lower() in self.off_rooms)
