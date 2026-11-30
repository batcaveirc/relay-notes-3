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

def bridge():
    b = IRCBridge.__new__(IRCBridge)
    b._identity = IdentityIndex()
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

b = bridge()
ans = asyncio.run(b._owner_find(Cog(), "vikram_"))
check("offline nick: WHOIS first, then WHOWAS", b.sent[:2] == ["WHOIS vikram_", "WHOWAS vikram_ 1"], b.sent)
check("answers with the host from WHOWAS", f"was last on {H}" in ans, ans)
check("lists other nicks on that host from her rooms", "megha" in ans and "rani_2" in ans, ans)
check("does not list someone on a different host", "trishna" not in ans, ans)
check("not a text search", not ans.startswith("0 for"), ans)

b = bridge()
ans = asyncio.run(b._owner_find(Cog(), "megha"))
check("online nick: WHOIS only", "WHOWAS megha 1" not in b.sent, b.sent)
check("online: 'is on' the host", f"is on {H}" in ans, ans)
check("others on the host, not the nick itself", "rani_2" in ans and "right now: megha" not in ans, ans)

SERVER["WHOIS ghost"] = [f":cloud 401 {ME} ghost :No such nick"]
SERVER["WHOWAS ghost 1"] = [f":cloud 406 {ME} ghost :There was no such nickname"]
b = bridge()
ans = asyncio.run(b._owner_find(Cog(), "ghost"))
check("unknown everywhere: says so, then text matches", ans.startswith("ghost is not on the server now"), ans)

print("ALL PASS" if not fails else f"{fails} FAILED")
raise SystemExit(1 if fails else 0)
