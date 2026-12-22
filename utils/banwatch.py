"""Does a room's ban list mean US? (2026-12-22) Mirror of DarkClaw's banwatch.js.

With the vhost off and nicks random, a ban set on our old vhost no longer stops
the server letting us in. Walking back into a room whose ops banned us is ban
evasion, the fastest way to a network ban, so after joining someone else's room
we read its bans and leave if one is ours.
"""
from __future__ import annotations

import re
from fnmatch import fnmatch

_NOT_JOIN_BAN = re.compile(r"^~?(m|mute|q|quiet|g|country|t|time|f|forward|n|nickchange):", re.I)


def ban_hits(mask: str, me: dict) -> str:
    m = (mask or "").strip()
    if not m or _NOT_JOIN_BAN.match(m):
        return ""
    ext = re.match(r"^~?([a-z]+):(.*)$", m, re.I)
    if ext:
        k, rest = ext.group(1).lower(), ext.group(2).lower()
        if k in ("a", "account"):
            return f"account {rest}" if any(fnmatch(a.lower(), rest) for a in me.get("accounts", [])) else ""
        if k in ("j", "c", "channel"):
            c = rest.lstrip("~&@%+")
            return f"anyone in {c}" if any(x.lower() == c for x in me.get("channels", [])) else ""
        if k in ("r", "realname"):
            return f"realname {rest}" if me.get("realname") and fnmatch(me["realname"].lower(), rest) else ""
        return ""
    if "!" not in m and "@" not in m:
        m = f"{m}!*@*"
    m = m.lower()
    nick = (me.get("nick") or "").lower()
    ident = (me.get("ident") or "*").lower()
    cur = (me.get("host") or "").lower()
    hp = m.split("@")[-1]
    for h in [cur] + [x.lower() for x in me.get("old_hosts", [])]:
        if not h:
            continue
        old = h != cur
        if fnmatch(f"{nick}!{ident}@{h}", m):
            return f"our old host {h}" if old else "our current address"
        if old and re.search(r"[^*?.]", hp) and fnmatch(h, hp):
            return f"our old host {h}"
    return ""


def banned_us(masks, me: dict):
    for mask in masks or []:
        why = ban_hits(mask, me)
        if why:
            return {"mask": mask, "why": why}
    return None
