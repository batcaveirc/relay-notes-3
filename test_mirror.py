"""Andromeda's own lines reach Discord (owner, 2026-11-29); relayed ones don't echo."""
import os
os.environ['FONT_CHANCE'] = '1'   # this file tests the styling itself; live it is 0.3
os.environ['STYLE_LINES'] = 'on'  # 2026-12-01: styling is off by default live; this file tests the styling itself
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
b._say_mirrored("#batcave", ",yt Perfect Ed Sheeran")
# Changed on purpose 2026-11-30: the bots typed 42 commands into the room in
# two weeks, which reads as machinery. A command-shaped line from her is not
# said at all now; songs go to DarkClaw over the bot bus (::play).
c("a command she would have typed is not said in the room", [t for _, t, _v in b._send_q] == [], repr(b._send_q))
posted.clear(); b._say_mirrored("#notbridged", "x")
c("a room with no Discord channel is not mirrored", not posted, str(posted))
posted.clear(); b._queue("#batcave", "<someone on discord> hello")
c("a relayed Discord message (plain _queue) is NOT echoed back", not posted, str(posted))
src = open("utils/irc_bridge.py").read()
c("host lines and AI replies use the mirror",
  # 2026-12-05: host lines go through _host_say (no two in a row), which uses the mirror.
  "say=lambda ch, text: self._host_say(ch, text)" in src and "self._say_mirrored(chan, text)" in src
  # The name prefix is now conditional (2026-11-30, test_convo.py); still mirrored.
  # 2026-12-01: lines are collected, then posted after a human-like delay.
  and 'lines.append(f"{nick}: {ch}" if lead else ch)' in src and "self._say_mirrored(irc_ch, ln)" in src)
print(f"\n{fails} FAILED" if fails else "\nALL PASS")
raise SystemExit(1 if fails else 0)
