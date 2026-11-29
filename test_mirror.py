"""Andromeda's own lines reach Discord (owner, 2026-11-29); relayed ones don't echo."""
import threading
from utils import irc_bridge as ib
from utils.irc_bridge import IRCBridge

fails = 0


def c(name, ok, detail=""):
    global fails
    fails += 0 if ok else 1
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}{'' if ok or not detail else ' — ' + detail}")


b = IRCBridge.__new__(IRCBridge)
b._nick = "Luna1"; b._send_lock = threading.Lock(); b._send_q = []
b._map_lock = threading.Lock(); b._i2d = {"#batcave": "batcave"}; b._d2i = {"batcave": "#batcave"}
posted = []
b._relay_to_discord = lambda text, discord_channel=None: posted.append((discord_channel, text))
b.get_discord_for_irc = lambda ch: "batcave" if ch.lower() == "#batcave" else None
class _RS:
    def is_enabled(self, flag): return True
ib.relay_state = _RS()

b.get_channel_nicks = lambda ch: {"riya", "Luna1"}
b._say_mirrored("#batcave", "hey riya, welcome in")
irc = [t for _, t, _v in b._send_q]
c("her line is queued for IRC in the owner's font and a colour, name bold and plain",
  irc and irc[0].startswith("\x03") and "\x02riya\x02" in irc[0] and "welcome" not in irc[0], repr(irc))
c("and shown in the bridged Discord channel, labelled with her nick, without IRC codes",
  posted and posted[0][0] == "batcave" and "`Luna1`: " in posted[0][1] and " riya, " in posted[0][1]
  and "\x03" not in posted[0][1] and "\x02" not in posted[0][1], repr(posted))
b._send_q.clear(); posted.clear()
b._say_mirrored("#batcave", "!!yt Perfect Ed Sheeran")
c("a command goes out exactly as typed", [t for _, t, _v in b._send_q] == ["!!yt Perfect Ed Sheeran"], repr(b._send_q))
posted.clear(); b._say_mirrored("#notbridged", "x")
c("a room with no Discord channel is not mirrored", not posted, str(posted))
posted.clear(); b._queue("#batcave", "<someone on discord> hello")
c("a relayed Discord message (plain _queue) is NOT echoed back", not posted, str(posted))
src = open("utils/irc_bridge.py").read()
c("host lines and AI replies use the mirror",
  "say=lambda ch, text: self._say_mirrored(ch, text)" in src
  and 'self._say_mirrored(irc_ch, f"{nick}: {ch}" if i == 0 else ch)' in src)
print(f"\n{fails} FAILED" if fails else "\nALL PASS")
raise SystemExit(1 if fails else 0)
