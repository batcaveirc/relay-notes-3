"""#batcave only (owner, 2026-11-29): she posts nowhere else until the OWNER's
$ai on #room; $ai and $mod take a #room from anywhere; ops cannot switch it."""
import os
import tempfile
import threading

os.environ["AI_STATE_PATH"] = tempfile.mktemp()
import config
import shared_cmds
from utils.irc_bridge import IRCBridge
from utils.moderation import Moderator

fails = 0


def c(name, ok, detail=""):
    global fails
    fails += 0 if ok else 1
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}{'' if ok or not detail else ' — ' + detail}")


shared_cmds.OWNERS_IRC = {"vikram"}
config.IRC_CHANNEL = "#batcave,#emoji"
b = IRCBridge.__new__(IRCBridge)
b._nick = "Luna1"; b._silent_logged = set(); b._speak_only_where_op = False
b._ai_disabled_rooms = set(); b._speak_rooms = set()
b._is_home_room = lambda ch: ch.lower() in ("#batcave", "#emoji")
notes = []
b._notice = lambda n, t: notes.append((n, t))
P = config.PREFIX

c("#batcave: she speaks", b._may_speak("#batcave", "PRIVMSG"))
c("the emoji room (also a home room): silent by default", not b._may_speak("#emoji", "PRIVMSG"))
c("a person can always be answered privately", b._may_speak("riya", "PRIVMSG"))
b.try_ai_toggle_command("#batcave", "lucifer", f"{P}ai on #emoji")
c("a channel op is refused", notes[-1] == ("lucifer", "Owner only.") and not b._may_speak("#emoji", "PRIVMSG"), str(notes))
b.try_ai_toggle_command("#batcave", "Vikram", f"{P}ai on #emoji")
c("the owner switches #emoji on from #batcave", b._may_speak("#emoji", "PRIVMSG") and "ON" in notes[-1][1], str(notes[-1]))
b.try_ai_toggle_command("#batcave", "Vikram", f"{P}ai off #emoji")
c("…and off again", not b._may_speak("#emoji", "PRIVMSG"))
b.try_ai_toggle_command("#batcave", "Vikram", f"{P}ai on #emoji")
b2 = IRCBridge.__new__(IRCBridge)
import pathlib, json
st = json.loads(pathlib.Path(os.environ["AI_STATE_PATH"]).read_text())
c("the switch is saved", st.get("speak") == ["#emoji"], str(st))

m = Moderator.__new__(Moderator); m.enabled = False; m.rooms_on = set(); m.rooms_off = set()
sc = shared_cmds.SharedCommands.__new__(shared_cmds.SharedCommands)
sc.bridge = type("B", (), {"moderator": m})(); sc._channel = "#batcave"
r = sc.cmd_mod("irc", "lucifer", "on #emoji")
c("$mod on #room: a non-owner is refused and nothing changes", not m.active("#emoji") and "ON" not in r, r)
sc.cmd_mod("irc", "Vikram", "on #emoji")
c("$mod on #emoji turns moderation on there alone", m.active("#emoji") and not m.active("#batcave"))
m.enabled = True; sc.cmd_mod("irc", "Vikram", "off #emoji")
c("$mod off #emoji turns it off there while it stays on elsewhere", not m.active("#emoji") and m.active("#batcave"))
print(f"\n{fails} FAILED" if fails else "\nALL PASS")
raise SystemExit(1 if fails else 0)
