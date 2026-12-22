"""[WATCH] goes to the mods privately, never to the room (owner, 2026-12-22:
"this shouldnt show in main chat it should go as notice only to mods"), and
Andromeda leaves it to DarkClaw when DarkClaw is in the room."""
import asyncio, hashlib, os, tempfile
os.environ.setdefault("AI_STATE_PATH", os.path.join(tempfile.mkdtemp(), "st.json"))
import config, shared_cmds  # noqa: E402
from utils.irc_bridge import IRCBridge  # noqa: E402
fails = 0
def check(n, ok, d=""):
    global fails
    fails += 0 if ok else 1
    print(f"  [{'PASS' if ok else 'FAIL'}] {n}{'' if ok else ' — ' + str(d)}")
class StubBot:
    guilds = []; loop = None
    def get_channel(self, _): return None
    def get_cog(self, _): return None
class Sock:
    def __init__(self): self.out = []
    def sendall(self, b): self.out.append(b.decode().rstrip("\r\n"))
shared_cmds.OWNERS_IRC = {"vikram"}
b = IRCBridge(StubBot()); b.loop = asyncio.new_event_loop(); s = Sock(); b._sock = s; b._nick = "Pallavi_F40"
b._home_rooms = lambda: {"#batcave"}
b._admin_relay = lambda *a: None
q = []
b._queue = lambda target, text, verb="PRIVMSG": q.append(f"{verb} {target} :{text}")
b._handle_line(":cloud 353 Pallavi_F40 = #batcave :@Pallavi_F40 @Vikram @modx riya")
b._handle_line(":cloud 366 Pallavi_F40 #batcave :End")
T = "@time=2099-01-01T00:00:00.000Z;msgid=x"
b._handle_line(f"{T} :Rublna!u@h PRIVMSG #allindiachat.com :#batcave #batcave #batcave #batcave come join")
out = s.out + q
room = [l for l in out if l.startswith("PRIVMSG #batcave") and "WATCH" in l]
notes = [l for l in out if l.startswith("NOTICE") and "WATCH" in l]
check("nothing about it in the room", not room, room)
check("the owner and the op get it privately", any(l.startswith("NOTICE Vikram ") for l in notes) and any(l.startswith("NOTICE modx ") for l in notes), out)
check("…not an ordinary member", not any(l.startswith("NOTICE riya ") for l in notes), notes)
check("…and it reads properly", any("naming this room 4x" in l for l in notes), notes)
s.out.clear(); q.clear()
b._acct["xhollyx41"] = "DarkClaw"
config.OUR_ACCOUNT_HASHES = {hashlib.sha256(b"darkclaw").hexdigest()[:16]}
b._handle_line(":cloud 353 Pallavi_F40 = #batcave :xHollyx41")
b._handle_line(f"{T} :Rublna2!u@h PRIVMSG #allindiachat.com :#batcave #batcave #batcave #batcave join")
check("with DarkClaw in the room, Andromeda leaves it to her", not any("WATCH" in l for l in s.out + q), s.out + q)
print("ALL PASS" if not fails else f"{fails} FAILED")
raise SystemExit(1 if fails else 0)
