"""The server sends "PART :#batcave" (colon before the room; probed live
2026-11-30). She read the room as ":#batcave", so people who left stayed in
#batcave's member list: icebreakers and voice clips named Rubina and anu_49
minutes after they had gone. Lines below are the live server's exact shape."""
import asyncio
import os
import tempfile

os.environ.setdefault("AI_STATE_PATH", os.path.join(tempfile.mkdtemp(), "st.json"))
from utils.irc_bridge import IRCBridge  # noqa: E402

fails = 0
def check(name, ok, detail=""):
    global fails
    fails += 0 if ok else 1
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}{'' if ok else ' — ' + str(detail)}")

class StubBot:
    guilds = []; loop = None
    def get_channel(self, _): return None
    def get_cog(self, _): return None

b = IRCBridge(StubBot()); b.loop = asyncio.new_event_loop()
b._raw = lambda m: None; b._nick = "Cynthia68"
T = "@time=2026-11-30T15:00:00.000Z;msgid=1"
here = lambda: {n.lower() for n in b.get_channel_nicks("#batcave")}
b._handle_line(":cloud 353 Cynthia68 = #batcave :@Cynthia68 +Vikram Rubina anu_49 megha")
b._handle_line(":cloud 366 Cynthia68 #batcave :End")
b._handle_line(f"{T} :Rubina!webchat@a.IP PART :#batcave")
check('"PART :#batcave" removes her', "rubina" not in here(), sorted(here()))
b._handle_line(f"{T} :anu_49!webchat@b.IP PART :#batcave :bye")
check("with a reason too", "anu_49" not in here(), sorted(here()))
b._handle_line(f"{T} :ChanBot!c@s KICK :#batcave megha :spam")
check("a KICK with the same colon removes them", "megha" not in here(), sorted(here()))
b._handle_line(f"{T} :Rubina!webchat@a.IP JOIN :#batcave")
check("rejoining counts again", "rubina" in here(), sorted(here()))
check("the owner is untouched", "vikram" in here(), sorted(here()))
print("ALL PASS" if not fails else f"{fails} FAILED")
raise SystemExit(1 if fails else 0)
