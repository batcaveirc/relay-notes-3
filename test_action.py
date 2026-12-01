"""/me actions (owner, 2026-12-01). The owner's live failure: "roya koji /me
tucking my hair ..." went out as TEXT because the action had a name before it."""
import sys
from collections import deque
from utils.irc_bridge import IRCBridge
fails = 0
def c(n, ok, d=""):
    global fails
    fails += 0 if ok else 1
    print(f"  [{'PASS' if ok else 'FAIL'}] {n}{'' if ok or not d else ' — ' + d}")
b = IRCBridge.__new__(IRCBridge); b._nick = "Avni25"; b._recent = {"#batcave": deque(maxlen=40)}
q = []; b._queue = lambda ch, t, verb="PRIVMSG": q.append(t); b.get_discord_for_irc = lambda ch: None
b.get_channel_nicks = lambda ch="": {"Vikram"}
IRCBridge._say_mirrored(b, "#batcave", "roya koji /me tucking my hair behind my ear and giving him a slow smile")
c("a name before /me: still a real action, the name dropped", q[-1] == "\x01ACTION tucking her hair behind her ear and giving him a slow smile\x01", repr(q[-1]))
c("…and 'my' becomes 'her' (an action is in the third person)", " my " not in q[-1])
IRCBridge._say_mirrored(b, "#batcave", "/me steals vikram's chai")
c("a plain /me line is an action", q[-1] == "\x01ACTION steals vikram's chai\x01", repr(q[-1]))
IRCBridge._say_mirrored(b, "#batcave", "i love /meow cats")
c("'/meow' in ordinary text is not an action", q[-1] == "i love /meow cats", repr(q[-1]))
IRCBridge._say_mirrored(b, "#batcave", "/hugs you tightly babe")
c("'/hugs you tightly babe' is an action, not text (owner, 2026-12-01)", q[-1] == "\x01ACTION hugs you tightly babe\x01", repr(q[-1]))
IRCBridge._say_mirrored(b, "#batcave", "/i think so")
c("'/i think so' loses the stray slash word", q[-1] == "think so", repr(q[-1]))

print(f"\n{fails} FAILED" if fails else "\nALL PASS"); sys.exit(1 if fails else 0)
