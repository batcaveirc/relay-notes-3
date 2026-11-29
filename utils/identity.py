"""Who has used which nick and host, across every room Andromeda is in.

Owner, 2026-11-29: ".find username/ip so it can find from its reach in every
room that what ip was the person using or what nick name has the person
changed". Every line that carries nick!user@host (JOIN, PART, QUIT, PRIVMSG,
NICK, NOTICE) is recorded, in any room she sits in. The index lives in memory,
so it starts empty after a restart; the Discord join/leave log holds the older
history and .find searches that too (memory_cog.irc_identity).

Hosts are personal, so this answers operators only (the bridge gates it).
"""
from __future__ import annotations

import time
from collections import OrderedDict

MAX_HOSTS = 5000


class IdentityIndex:
    def __init__(self, now=time.time):
        self.now = now
        self.by_host: "OrderedDict[str, dict]" = OrderedDict()   # host -> {nick: last_seen}
        self.by_nick: dict[str, dict] = {}                         # nick(lower) -> {host: last_seen}
        self.rooms: dict[str, set] = {}                            # nick(lower) -> rooms seen in
        self.renames: list[tuple[float, str, str]] = []            # (t, old, new)
        self.display: dict[str, str] = {}                          # nick(lower) -> as typed

    @staticmethod
    def _host(user_host: str) -> str:
        return (user_host or "").split("@")[-1].lower()

    def record(self, nick: str, user_host: str, room: str = "") -> None:
        if not nick or not user_host or "@" not in user_host:
            return
        t, k, h = self.now(), nick.lower(), self._host(user_host)
        self.display[k] = nick
        self.by_host.setdefault(h, {})[k] = t
        self.by_host.move_to_end(h)
        self.by_nick.setdefault(k, {})[h] = t
        if room and room.startswith("#"):
            self.rooms.setdefault(k, set()).add(room)
        while len(self.by_host) > MAX_HOSTS:
            old_h, nicks = self.by_host.popitem(last=False)
            for n in nicks:
                self.by_nick.get(n, {}).pop(old_h, None)

    def rename(self, old: str, new: str, user_host: str = "") -> None:
        self.renames.append((self.now(), old, new))
        del self.renames[:-500]
        if user_host:
            self.record(new, user_host)

    def lookup(self, q: str) -> str:
        """A one-line answer for a nick or a host/IP fragment, or "" if unknown."""
        q = (q or "").strip()
        if not q:
            return ""
        ql = q.lower().lstrip("*!@")
        # A nick we have seen: its hosts, the other names on them, its renames.
        if ql in self.by_nick:
            hosts = sorted(self.by_nick[ql], key=self.by_nick[ql].get, reverse=True)
            others = []
            for h in hosts:
                others += [n for n in self.by_host.get(h, {}) if n != ql]
            chain = [f"{o}→{n}" for _t, o, n in self.renames if ql in (o.lower(), n.lower())]
            rooms = sorted(self.rooms.get(ql, set()))
            parts = [f"{self.display.get(ql, q)}: host{'s' if len(hosts) > 1 else ''} {', '.join(hosts[:4])}"]
            if others:
                parts.append("same host also: " + ", ".join(self.display.get(n, n) for n in dict.fromkeys(others))[:200])
            if chain:
                parts.append("renamed " + ", ".join(chain[-5:]))
            if rooms:
                parts.append("seen in " + ", ".join(rooms[:6]))
            return " · ".join(parts)
        # A host or IP fragment: every nick seen on a matching host.
        hits = {h: n for h, n in self.by_host.items() if ql in h}
        if hits and ("." in ql or ":" in ql or len(ql) >= 6):
            rows = []
            for h, nicks in list(hits.items())[-6:]:
                rows.append(f"{h}: " + ", ".join(self.display.get(n, n) for n in sorted(nicks, key=nicks.get, reverse=True)[:8]))
            return " · ".join(rows)
        return ""
