"""Owner away (owner, 2026-11-29): Andromeda answers a mention of Vikram only
while no owner nick AND no DarkClaw is in the main room; at most every 2 min."""
import threading
import time

import config
import shared_cmds
from utils.irc_bridge import IRCBridge

fails = 0


def c(name, ok, detail=""):
    global fails
    fails += 0 if ok else 1
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}{'' if ok or not detail else ' — ' + detail}")


shared_cmds.OWNERS_IRC = {"vikram", "vampire"}
config.IRC_CHANNEL = "#batcave"
b = IRCBridge.__new__(IRCBridge)
b._nick = "Luna1"; b._nicks_lock = threading.Lock(); b._hosts = {}
room = {"Luna1", "megha", "pinto"}
b.get_channel_nicks = lambda ch="": set(room)
dj = {"nick": ""}
b._dj_in = lambda ch: dj["nick"]
b.is_one_of_ours = lambda n: n.lower() in ("luna1", "upir42")
room.add("Vikram")
c("owner in the room → no away reply", not b._owner_away_mention("#batcave", "megha", "where is vikram"))
room.discard("Vikram"); dj["nick"] = "Upir42"
c("owner away but DarkClaw present → leave it to DarkClaw", not b._owner_away_mention("#batcave", "megha", "where is vikram"))
dj["nick"] = ""
c("owner away, DarkClaw away → answer the mention", b._owner_away_mention("#batcave", "megha", "where is vikram"))
c("…not again within 2 minutes", not b._owner_away_mention("#batcave", "pinto", "vikram kaha hai"))
b._away_last = time.time() - 200
c("a line that does not mention him → no", not b._owner_away_mention("#batcave", "pinto", "anyone up?"))
c("a word that only contains the name → no", not b._owner_away_mention("#batcave", "pinto", "vikramaditya was a king"))
c("another room → no", not b._owner_away_mention("#emoji", "pinto", "where is vikram"))
src = open("utils/irc_bridge.py").read()
c("the away note reaches the model as a system note", "ask_luna(target, nick, message, note=_AWAY_NOTE)" in src
  # 2026-12-01: the call moved inside answer() (repeat check); the note still goes in.
  and "adult=adult, note=note)" in src)
print(f"\n{fails} FAILED" if fails else "\nALL PASS")
raise SystemExit(1 if fails else 0)
