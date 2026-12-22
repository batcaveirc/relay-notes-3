"""The owner's switches and room rules (2026-12-22), through the real bridge:
.off/.on, .off #room, .cmd #room, .autoai, main mods only, stay out of rooms
that refuse, forward, ban or kick us (the 34 rejoins of #friendschatroom.net),
and nothing said on IRC names the platform."""
import asyncio
import os
import tempfile
import time

os.environ.setdefault("AI_STATE_PATH", os.path.join(tempfile.mkdtemp(), "st.json"))
os.environ["AUTOAI_GAP_SEC"] = "1"
import config  # noqa: E402
import shared_cmds  # noqa: E402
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

class Sock:
    def __init__(self): self.out = []
    def sendall(self, b): self.out.append(b.decode().rstrip("\r\n"))

shared_cmds.OWNERS_IRC = {"vikram"}
b = IRCBridge(StubBot()); b.loop = asyncio.new_event_loop()
s = Sock(); b._sock = s; b._nick = "Riya_K42"
b._home_rooms = lambda: {"#batcave"}
saved = []; b._switches.save = saved.append
asked = []; b.ask_luna = lambda room, nick, prompt, note="": asked.append((room, nick, prompt, note)) or True
notes = []; b._notice = lambda n, t: notes.append((n, t))
P = config.PREFIX
T = "@time=2099-01-01T00:00:00.000Z;msgid=x"
sent = lambda: [l for l in s.out]
def fresh(): s.out.clear()

# ── .off / .on ──
b._handle_line(f"{T} :lucifer!u@h PRIVMSG #batcave :{P}off")
check("a non-mod cannot switch her off", not b._switches.off and "Only the owner" in notes[-1][1], notes[-1:])
b._handle_line(f"{T} :Vikram!u@h PRIVMSG #batcave :{P}off")
check(".off from the owner switches her off", b._switches.off and "Off everywhere" in notes[-1][1], notes[-1:])
check("…and is saved for the next run", saved and '"off": true' in saved[-1], saved[-1:])
fresh()
b._raw("PRIVMSG #batcave :hello"); b._raw("NOTICE riya :hi"); b._raw("PONG :x"); b._raw("JOIN #batcave"); b._raw("JOIN #desiadda")
check("while off: nothing said, keepalive and her own room's JOIN still go", sent() == ["PONG :x", "JOIN #batcave"], sent())
asked.clear()
b._handle_line(f"{T} :Vikram!u@h PRIVMSG #batcave :Riya_K42 how are you")
check("while off: she is not even asked to answer", not asked, asked)
b._handle_line(f"{T} :lucifer!u@h PRIVMSG #batcave :{P}on")
check("while off: a non-mod's .on does nothing", b._switches.off)
b._handle_line(f"{T} :Vikram!u@h PRIVMSG #batcave :{P}on")
check(".on brings her back", not b._switches.off and "On again" in notes[-1][1], notes[-1:])

# ── a command for another room, typed in #batcave ──
r, t = b._room_for_command("#batcave", "Vikram", f"{P}off #kiss")
check(".cmd #room is read as that room", (r, t) == ("#kiss", f"{P}off"), (r, t))
r, t = b._room_for_command("#batcave", "lucifer", f"{P}off #kiss")
check("…only for main mods", r == "#batcave", (r, t))
r, t = b._room_for_command("#batcave", "Vikram", f"{P}join #kiss")
check("…but .join #room keeps its own meaning", (r, t) == ("#batcave", f"{P}join #kiss"), (r, t))
b._handle_line(f"{T} :Vikram!u@h PRIVMSG #batcave :{P}off #kiss")
fresh(); b._raw("PRIVMSG #kiss :hey"); b._raw("PRIVMSG #batcave :hey")
check(".off #kiss: silent there, still talks in #batcave", sent() == ["PRIVMSG #batcave :hey"], sent())
b._handle_line(f"{T} :Vikram!u@h PRIVMSG #batcave :{P}on #kiss")
fresh(); b._raw("PRIVMSG #kiss :hey")
check(".on #kiss: back there too", sent() == ["PRIVMSG #kiss :hey"], sent())
b.has_prefix = lambda ch, n: n.lower() == "guestop" and ch.lower() == "#desiadda"
b._handle_line(f"{T} :guestop!u@h PRIVMSG #batcave :{P}off")
check("an op of some other room is not a main mod", not b._switches.off, notes[-1:])

# ── .autoai ──
b._handle_line(f"{T} :Vikram!u@h PRIVMSG #batcave :{P}autoai on")
check(".autoai on in #batcave", b._switches.auto("#batcave") and "Auto AI ON" in notes[-1][1], notes[-1:])
b._autoai.rnd = lambda: 0
asked.clear()
for i in range(3):
    b._handle_line(f"{T} :p{i}!u@h PRIVMSG #batcave :lol")
b._handle_line(f"{T} :p9!u@h PRIVMSG #batcave :anyone up for a chat tonight?")
check("with auto AI on she joins in on an open line nobody aimed at her",
      any(a[2].startswith("anyone up") and "SKIP" in a[3] for a in asked), asked)
asked.clear()
b._handle_line(f"{T} :p8!u@h PRIVMSG #batcave :p9 what do you think about it")
check("…but not when someone is talking to someone else", not any(a[1] == "p8" for a in asked), asked)
b._handle_line(f"{T} :Vikram!u@h PRIVMSG #batcave :{P}autoai off")
check(".autoai off", not b._switches.auto("#batcave"))

# ── rooms that do not want us ──
fresh()
b._handle_line(":cloud 470 Riya_K42 #friendschatroom.net #PakChaT :Forwarding to another channel")
b._raw("JOIN #friendschatroom.net")
check("forwarded out of a full room: she will not knock again", "JOIN #friendschatroom.net" not in sent(), sent())
time.sleep(3.3)
check("…and leaves where she was forwarded", "PART #PakChaT" in sent(), sent())
fresh()
b._handle_line(":cloud 474 Riya_K42 #pakindiachat.com :Cannot join channel (+b)")
b._raw("JOIN #pakindiachat.com")
check("banned from someone else's room: no ChanServ, no rejoin",
      not any("ChanServ" in l or "pakindiachat" in l for l in sent()), sent())
b._hosts["riya_k42"] = "webchat@abc.def.IP"
fresh()
b._handle_line(f":Riya_K42!webchat@abc.def.IP JOIN #guest * :Kiwi IRC User")
time.sleep(2.8)
check("joining someone else's room: she reads its bans", "MODE #guest b" in sent(), sent())
# Old vhosts no longer count: both were replaced (owner, 2026-12-22). A ban that
# covers her as she is now (nick, address) still makes her leave, for good.
b._handle_line(":cloud 367 Riya_K42 #guest *!*@Got.My.Eyes.OnU SomeOp 1793378298")
b._handle_line(":cloud 368 Riya_K42 #guest :End of Channel Ban List")
check("…a ban on her OLD vhost no longer counts: she stays", "PART #guest" not in sent() and not b._staying_out("#guest"), sent())
fresh()
b._handle_line(f":Riya_K42!webchat@abc.def.IP JOIN #guest2 * :Kiwi IRC User")
time.sleep(2.8)
b._handle_line(":cloud 367 Riya_K42 #guest2 Riya_K42!*@* SomeOp 1793378298")
b._handle_line(":cloud 368 Riya_K42 #guest2 :End of Channel Ban List")
check("…a ban that covers her now: she leaves and stays out for good",
      "PART #guest2" in sent() and b._staying_out("#guest2") and b._stay_out_map()["#guest2"][0] == 0, sent())
fresh()
b._handle_line(f"{T} :SomeOp!u@h KICK #desiadda Riya_K42 :no bots")
time.sleep(3.3)
check("kicked from someone else's room: she does not walk back in", "JOIN #desiadda" not in sent(), sent())
fresh()
b._handle_line(f"{T} :SomeOp!u@h KICK #batcave Riya_K42 :oops")
time.sleep(3.3)
check("kicked from her own room: she goes back", "JOIN #batcave" in sent(), sent())

# ── no platform names ──
fresh()
b._raw("NOTICE Vikram :could not save to GitHub (GH_PAT cannot write variables) — see the workflow")
b._raw("PRIVMSG #batcave :i run on github actions lol")
check("a notice is reworded", sent() and "github" not in sent()[0].lower() and "gh_pat" not in sent()[0].lower(), sent())
check("a room line naming the platform is dropped", len(sent()) == 1, sent())
# ── the vhost shows up after login: she turns it off ──
fresh()
b._handle_line(":cloud 396 Riya_K42 Got.My.Eyes.OnU :is now your displayed host")
check("the vhost shows up after login: she asks HostServ to turn it off", "PRIVMSG HostServ :OFF" in sent(), sent())
fresh()
b._handle_line(":cloud 396 Riya_K42 a1b.c2d.IP :is now your displayed host")
check("…and leaves a plain cloak alone", "PRIVMSG HostServ :OFF" not in sent(), sent())
print("ALL PASS" if not fails else f"{fails} FAILED")
raise SystemExit(1 if fails else 0)
