"""Kicked or banned from someone else's room = out for good, across restarts,
until the owner says .join; and what the owner should read goes to Discord
#bot-logs, including DarkClaw's reports sent as ::log (owner, 2026-12-22)."""
import asyncio, hashlib, os, tempfile, threading
os.environ.setdefault("AI_STATE_PATH", os.path.join(tempfile.mkdtemp(), "st.json"))
import config, shared_cmds  # noqa: E402
from utils.irc_bridge import IRCBridge  # noqa: E402
from utils.switches import Switches  # noqa: E402
fails = 0
def check(n, ok, d=""):
    global fails
    fails += 0 if ok else 1
    print(f"  [{'PASS' if ok else 'FAIL'}] {n}{'' if ok else ' — ' + str(d)}")
class Ch:
    name = "bot-logs"
    def __init__(self): self.got = []
    async def send(self, m): self.got.append(m)
CH = Ch()
class StubBot:
    guilds = []
    def get_channel(self, _): return None
    def get_cog(self, _): return None
saved = {}
loop = asyncio.new_event_loop()
threading.Thread(target=loop.run_forever, daemon=True).start()
def bridge():
    b = IRCBridge(StubBot()); b.loop = loop; b._nick = "Pallavi_F40"
    b._switches = Switches(raw=saved.get("s", ""), save=lambda j: saved.__setitem__("s", j))
    b._raw = lambda m: sent.append(m)
    b._get_bridge_channel = lambda name=None: CH if (name or "").lstrip("#") == "bot-logs" else None
    b._home_rooms = lambda: {"#batcave"}
    return b
sent = []
shared_cmds.OWNERS_IRC = {"vikram"}
b = bridge()
b._handle_line(":Pallavi_F40!webchat@h JOIN #otherroom")
b._handle_line(":opguy!u@h KICK #otherroom Pallavi_F40 :no bots")
check("kicked from someone else's room: staying out", b._staying_out("#otherroom"))
check("…for good, not a week", b._stay_out_map().get("#otherroom", (1,))[0] == 0, b._stay_out_map())
b2 = bridge()
check("…and still out after a restart", b2._staying_out("#otherroom"), saved)
import time; time.sleep(0.3)
check("#bot-logs was told", any("#otherroom" in m and "opguy" in m for m in CH.got), CH.got)
b2.try_follow_command("#batcave", "Vikram", ".join #otherroom")
check("the owner's .join lets her back in", not b2._staying_out("#otherroom"), b2._stay_out_map())
check("…and that is saved too", not bridge()._staying_out("#otherroom"), saved)
CH.got.clear()
config.OUR_ACCOUNT_HASHES = {hashlib.sha256(b"darkclaw").hexdigest()[:16]}
b2._acct["xhollyx41"] = "DarkClaw"
b2._handle_trust_line("xHollyx41", '::log {"t":"🚪 Staying out of #x for good — kicked by y."}')
b2._handle_trust_line("randomguy", '::log {"t":"fake report"}')
time.sleep(0.3)
check("DarkClaw's report reaches #bot-logs", any("DarkClaw" in m and "#x" in m for m in CH.got), CH.got)
check("…a stranger's ::log does not", not any("fake report" in m for m in CH.got), CH.got)
n = len(CH.got)
for _ in range(3):
    b2._handle_trust_line("xHollyx41", '::log {"t":"same line"}')
time.sleep(0.3)
check("the same line is posted once, not three times", len(CH.got) - n == 1, CH.got[n:])
print("ALL PASS" if not fails else f"{fails} FAILED")
raise SystemExit(1 if fails else 0)
