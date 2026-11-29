"""Flood shield HOLDS lines over the cap instead of dropping them (2026-11-29:
the dropped NickServ IDENTIFY meant Andromeda never logged in, never got op).
And hosts are learned from JOINs, so a fellow bot under a new nick is known."""
import time
from utils.irc_bridge import IRCBridge

fails = 0
def c(name, ok, detail=""):
    global fails
    fails += 0 if ok else 1
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}{'' if ok else ' — ' + detail}")

b = IRCBridge.__new__(IRCBridge)
sent = []
class S:
    def sendall(self, data): sent.append((time.time(), data.decode().strip()))
b._sock = S()
for i in range(12): b._raw(f"JOIN #room{i}")
b._raw("PRIVMSG NickServ :IDENTIFY acct pw")
for i in range(5): b._raw(f"PRIVMSG #batcave :line {i}")
time.sleep(4.5)
lines = [d for _, d in sent]
c("nothing dropped: 18 of 18 sent", len(lines) == 18, str(len(lines)))
c("the login jumps the wait (sent 7th, right after the first burst)",
  "PRIVMSG NickServ :IDENTIFY acct pw" in lines and lines.index("PRIVMSG NickServ :IDENTIFY acct pw") == 6, str(lines[:8]))
w = [t for t, _ in sent]
worst = max(sum(1 for x in w if a <= x < a + 1.0) for a in w)
c("the cap still holds: at most 6 lines in any second", worst <= 6, str(worst))

b2 = IRCBridge.__new__(IRCBridge)
b2._hosts = {}
b2._identity = type("I", (), {"record": lambda *a: None, "rename": lambda *a: None})()
b2._follow_on = False
try:
    b2._handle_line(":Sanguine14!dc@Sat.Chit.Ananda JOIN :#batcave")
except Exception:
    pass                                   # later handlers need a full bridge; the host is learned first
c("a JOIN teaches her the host", b2._hosts.get("sanguine14") == "dc@Sat.Chit.Ananda", str(b2._hosts))

print(f"\n{fails} FAILED" if fails else "\nALL PASS")
raise SystemExit(1 if fails else 0)
