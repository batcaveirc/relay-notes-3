""".find <nick> asks the server (owner 2026-11-30: ".find vikram_" gave a text
search; "it should also be able to find the ip from the nick name and try to
find if the person was using any other nick in the same ip"). Replies below
are the shapes the live server returned to a probe that day."""
import asyncio

from utils.identity import IdentityIndex
from utils.irc_bridge import IRCBridge

fails = 0
def check(name, ok, detail=""):
    global fails
    fails += 0 if ok else 1
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}{'' if ok else ' — ' + str(detail)}")

ME, H = "Cynthia68", "5ohb7k.20f4.omh7.8004.2001.ip"
SERVER = {
    "WHOIS vikram_": [f":cloud 401 {ME} vikram_ :No such nick", f":cloud 318 {ME} vikram_ :End of /WHOIS list."],
    "WHOWAS vikram_ 1": [f":cloud 314 {ME} vikram_ webchat {H} * :real", f":cloud 369 {ME} vikram_ :End of WHOWAS"],
    "WHOIS megha": [f":cloud 311 {ME} megha webchat {H} * :real", f":cloud 318 {ME} megha :End of /WHOIS list."],
    "WHO #batcave": [f":cloud 352 {ME} #batcave webchat {H} cloud megha H :0 real",
                     f":cloud 352 {ME} #batcave webchat other.host.ip cloud trishna H :0 real",
                     f":cloud 315 {ME} #batcave :End of /WHO list."],
    "WHO #games": [f":cloud 352 {ME} #games u {H} cloud rani_2 H :0 real",
                   f":cloud 315 {ME} #games :End of /WHO list."],
}

import threading

def bridge(prefixes=None, trusted=()):
    b = IRCBridge.__new__(IRCBridge)
    b._identity = IdentityIndex()
    b._nicks_lock = threading.Lock()
    b._prefixes = dict(prefixes or {"#batcave|vikram": "~"})
    b._trusted = set(trusted)
    b._hosts = {}
    b._LOOKUP_WAIT = 1.0
    b.sent = []
    def raw(line):
        b.sent.append(line)
        for r in SERVER.get(line, []):
            b._lookup_numeric(r)
    b._raw = raw
    b._joined_rooms = lambda: ["#batcave", "#games"]
    b._joinlog_channel = lambda: None
    return b

class Cog:
    async def irc_identity(self, needle, local, chan):
        return f"Now: {local}" if local else await self.irc_find(needle)
    async def irc_find(self, needle):
        return f"0 for {needle}"

def find(b, q, asker="Vikram"):
    return asyncio.run(b._owner_find(Cog(), q, asker, "#batcave"))

b = bridge()
ans = find(b, "vikram_")
check("offline nick: WHOIS first, then WHOWAS", b.sent[:2] == ["WHOIS vikram_", "WHOWAS vikram_ 1"], b.sent)
check("answers with the host from WHOWAS, marked offline", f"(offline, unregistered) — host {H}" in ans, ans)
check("lists other nicks on that host from her rooms", "megha" in ans and "rani_2" in ans, ans)
check("does not list someone on a different host", "trishna" not in ans, ans)
check("not a text search", "Text matches" not in ans, ans)

b = bridge()
ans = find(b, "megha")
check("online nick: WHOIS only", "WHOWAS megha 1" not in b.sent, b.sent)
check("online: marked online", "(online, unregistered)" in ans, ans)
check("others on the host, not the nick itself", "rani_2" in ans and "nicks: megha" not in ans, ans)
# Owner 2026-11-30: "too much information ... keep the important things only".
check("short: one line, no log dump", len(ans) < 250 and "Log:" not in ans and "Now:" not in ans, ans)

SERVER["WHOIS ghost"] = [f":cloud 401 {ME} ghost :No such nick"]
SERVER["WHOWAS ghost 1"] = [f":cloud 406 {ME} ghost :There was no such nickname"]
b = bridge()
ans = find(b, "ghost")
check("unknown everywhere: says so, then text matches", ans.startswith("ghost: not on the server"), ans)

# Owner 2026-11-30: "noone can do this command thing on trusted register
# whitelisted users except for owner or admins".
SERVER["WHOIS reggie"] = [f":cloud 311 {ME} reggie webchat {H} * :real",
                          f":cloud 330 {ME} reggie reggie :is logged in as",
                          f":cloud 318 {ME} reggie :End of /WHOIS list."]
ops = {"#batcave|vikram": "~", "#batcave|modguy": "@", "#batcave|admina": "&"}
b = bridge(ops)
ans = find(b, "reggie", "modguy")
check("registered nick: an @ op is refused", "registered — only the owner or an admin" in ans and H not in ans, ans)
b = bridge(ops)
ans = find(b, "reggie", "admina")
check("registered nick: an & admin may", f"(online, registered) — host {H}" in ans, ans)
b = bridge(ops, trusted={"megha"})
ans = find(b, "megha", "modguy")
check("trusted nick: an @ op is refused", "trusted — only the owner" in ans, ans)
b = bridge(ops)
ans = find(b, "megha", "modguy")
check("ordinary unregistered nick: an @ op still may", f"host {H}" in ans, ans)
import os
os.environ["LUNA_WHITELIST_IRC"] = "rani_2"
b = bridge(ops)
b._identity.record("rani_2", f"u@{H}")
ans = asyncio.run(b._owner_find(Cog(), H[:12], "modguy", "#batcave"))
check("host lookup that would expose a whitelisted nick: refused", "whitelisted — only the owner" in ans, ans)
del os.environ["LUNA_WHITELIST_IRC"]

# The answer goes to the asker by NOTICE, not to the room.
src = open("utils/irc_bridge.py").read()
check("find replies are private", 'private=cmd in ("find", "search")' in src
      and "self._notice(nick, text)" in src)

print("ALL PASS" if not fails else f"{fails} FAILED")
raise SystemExit(1 if fails else 0)
