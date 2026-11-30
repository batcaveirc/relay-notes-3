""".find <nick|host> (owner, 2026-11-29): hosts, other nicks and renames from
every room she is in, plus the Discord join log — for operators only."""
import asyncio
import threading
from datetime import datetime, timedelta, timezone

from utils.identity import IdentityIndex
from utils.irc_bridge import IRCBridge
import cogs.memory_cog as mc

fails = 0


def c(name, ok, detail=""):
    global fails
    fails += 0 if ok else 1
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}{'' if ok or not detail else ' — ' + detail}")


print("— the index, fed real IRC lines through the bridge —")
b = IRCBridge.__new__(IRCBridge)
b._identity = IdentityIndex(); b._follow_on = False
b._handle_line_rest = None
lines = [
    ":troll!t@abc.def.IP JOIN #desiadda * :x",
    ":troll!t@abc.def.IP PRIVMSG #chatsansar :hello",
    ":troll!t@abc.def.IP NICK :Riya_22",
    ":Riya_22!t@abc.def.IP PRIVMSG #batcave :hi all",
    ":other!o@abc.def.IP JOIN #batcave * :y",
    ":megha!m@clean.host JOIN #batcave * :z",
]
idx = b._identity
for ln in lines:
    try:
        IRCBridge._handle_line(b, ln)
    except Exception:
        pass                               # the rest of the handler needs a full bridge; the index runs first
r = idx.lookup("troll")
c("a nick shows the host it used", "abc.def.ip" in r, r)
c("…the other nicks on that host", "Riya_22" in r and "other" in r, r)
c("…the rename", "troll→Riya_22" in r, r)
c("…and the rooms it was seen in", "#desiadda" in r and "#chatsansar" in r, r)
r = idx.lookup("abc.def")
c("a host/IP fragment lists every nick seen on it", all(n in r for n in ("troll", "Riya_22", "other")), r)
c("an unknown name returns nothing (falls back to text search)", idx.lookup("nobody") == "")
c("a clean host is not mixed in", "megha" not in idx.lookup("abc.def"))

print("\n— the Discord join log is searched too —")
class Msg:
    def __init__(self, content, mins): self.content, self.created_at = content, datetime.now(timezone.utc) - timedelta(minutes=mins)
class Chan:
    async def _gen(self):
        for m in [Msg("➡️ `troll` joined #batcave — `t@abc.def.IP` · unregistered", 90),
                  Msg("↔️ `troll` is now `Riya_22`", 80), Msg("➡️ `megha` joined #batcave — `m@clean.host`", 5)]:
            yield m
    def history(self, **kw): return self._gen()
cog = mc.MemoryCog.__new__(mc.MemoryCog)
async def nofind(n): return "TEXT SEARCH"
cog.irc_find = nofind
out = asyncio.run(cog.irc_identity("troll", idx.lookup("troll"), Chan()))
c("the answer has the live index AND the log history", out.startswith("Now: ") and "Log: " in out and "t@abc.def.IP" in out, out)
c("lines about other people are left out", "megha" not in out, out)
out = asyncio.run(cog.irc_identity("zzz_unknown", "", Chan()))
c("nothing known anywhere → the ordinary text search", out == "TEXT SEARCH", out)

print("\n— operators only —")
src = open("utils/irc_bridge.py").read()
c("only operators get identity answers; others get the text search",
  # CHANGED ON PURPOSE 2026-11-30: operators now go through _owner_find, which
  # asks the server (WHOIS/WHOWAS) before the index and join log
  # (test_findserver.py). Still gated on is_irc_owner; others still text-search.
  # CHANGED AGAIN 2026-11-30: it is also told who asked and where, so trusted /
  # registered / whitelisted targets can be kept for owners and admins.
  "if is_irc_owner(nick, self, irc_ch):" in src and "coro = self._owner_find(cog, args, nick, irc_ch)" in src
  and "coro = cog.irc_find(args)" in src)
print(f"\n{fails} FAILED" if fails else "\nALL PASS")
raise SystemExit(1 if fails else 0)
