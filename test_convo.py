"""Live 2026-11-30: "hi umbra9" -> "Vikram: No need to feel blue..."; then
"how will we do that" went unanswered until he said her name again, and the
answer read "Vikram: Vikram, the night is young". A conversation carries on
without her name; her name for them only when needed."""
import asyncio
import os
os.environ["TYPING_MAX_MS"] = "0"   # replies wait to look human live; tests want them now
import sys
import threading
import time
from collections import deque

os.environ.setdefault("LUNA_OWNERS_IRC", "Vikram")
import cogs.ai_cog as ai_cog
from utils.irc_bridge import IRCBridge

fails = 0
def check(name, ok, detail=""):
    global fails
    fails += 0 if ok else 1
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}{'' if ok else ' — ' + str(detail)}")

loop = asyncio.new_event_loop()
threading.Thread(target=loop.run_forever, daemon=True).start()
REPLY = ["Vikram, the night is young"]
async def fake_ask(*a, **k): return REPLY[0]
ai_cog.ask = fake_ask

b = IRCBridge.__new__(IRCBridge)
b.loop, b._nick = loop, "Umbra9"
b._ai_disabled_rooms, b._ai_cooldown, b._ai_last_channel = set(), {}, 0.0
b._recent = {"#batcave": deque(maxlen=40)}
b._memory_for = lambda n: ""
b._facts_for_prompt = lambda *a: ""
b._nsfw = type("N", (), {"room_is_adult": lambda self, ch: False})()
b.get_channel_nicks = lambda ch="": {"@Vikram", "Umbra9", "Ridhima", "Claire24"}
b.is_one_of_ours = lambda n: str(n).lower() in ("claire24", "umbra9")
said = []
b._say_mirrored = lambda ch, text: said.append(text)

def human(nick, text):
    b._recent["#batcave"].append((nick, text))

human("Vikram", "hi umbra9")
b.ask_luna("#batcave", "Vikram", "hi umbra9"); time.sleep(0.5)
check("no 'Vikram: Vikram, …' — the reply already names him", said and not said[-1].startswith("Vikram:"), said)
REPLY[0] = "we wing it, obviously"
human("Vikram", "how will we do that")
check("his next line, without her name, is still hers to answer", b._in_convo("#batcave", "Vikram", "how will we do that"))
b._ai_cooldown.clear(); b._ai_last_channel = 0.0
b.ask_luna("#batcave", "Vikram", "how will we do that"); time.sleep(0.5)
check("and nobody else spoke, so no name in front", said[-1] == "we wing it, obviously", said)
check("a line that turns to someone else is not hers", not b._in_convo("#batcave", "Vikram", "ridhima what do you think"))
human("Claire24", "Hey Vikram! How's it going?")
check("once DarkClaw answers him, the conversation moved on", not b._in_convo("#batcave", "Vikram", "all good you"))
# Her own lines are in the history she reads (she "didn't remember" the moon line).
b._queue = lambda ch, text: None
b.get_discord_for_irc = lambda ch: None
IRCBridge._say_mirrored(b, "#batcave", "honestly no idea, but I am in")
check("her own line goes into the room history she reads",
      ("Umbra9", "honestly no idea, but I am in") in list(b._recent["#batcave"]), list(b._recent["#batcave"]))
import utils.irc_bridge as ib
check("'stop talking to me now' is recognised", bool(ib._TOLD_TO_STOP.search("stop talking to me now")))
check("'im good' is an acknowledgement, not a question for her", bool(ib._ACK_ONLY.match("im good")))
check("'how will we do that' is not", not ib._ACK_ONLY.match("how will we do that"))
# Owner's chat 2026-12-01: MaverickSpirit turned to Vikram ("Vikram", "Bat
# karoge?"); his "konsi baat" was to him, not a follow-up to her.
b._convo = {"vikram": ("#batcave", time.time(), None)}
b._recent["#batcave"].append(("MaverickSpirit90", "Vikram why bored"))
b.get_channel_nicks = lambda ch="": {"@Vikram", "Umbra9", "MaverickSpirit90"}
mark = b._recent["#batcave"][-2] if len(b._recent["#batcave"]) > 1 else None
b._convo = {"vikram": ("#batcave", time.time(), mark)}
check("'konsi baat' after somebody else turned to him is not hers", not b._in_convo("#batcave", "Vikram", "konsi baat"))

# 2026-12-01: once anyone else has spoken since her answer, a line without her
# name is not hers ("getting confused when i talk to some other user").
b._recent["#batcave"].append(("Umbra9", "ok sure"))
mark = b._recent["#batcave"][-1]
b._convo = {"vikram": ("#batcave", time.time(), mark)}
b._recent["#batcave"].append(("Ruchi", "lol same"))
check("after someone else spoke, his next line is not taken as hers", not b._in_convo("#batcave", "Vikram", "haha true"))

print(f"\n{fails} FAILED" if fails else "\nALL PASS")
sys.exit(1 if fails else 0)
