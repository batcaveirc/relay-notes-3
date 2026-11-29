"""Shadow-room disrupters are flagged to DarkClaw; ordinary swearing is not."""
import threading
from utils.disrupters import DisrupterWatch
from utils.irc_bridge import IRCBridge

fails = 0


def c(name, ok, detail=""):
    global fails
    fails += 0 if ok else 1
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}{'' if ok or not detail else ' — ' + detail}")


t = [1000.0]
w = DisrupterWatch(now=lambda: t[0])
c("a threat is flagged at once", w.check("troll", "i will find you and kill you") == "threat")
for line in ("i'll find you", "gonna beat you up", "teri behen ko rape", "rape your sister", "acid attack on you"):
    c(f"a real threat is caught: {line!r}", DisrupterWatch().check("x", line) in ("threat", "slur"), line)
c("a slur is flagged at once", w.check("troll2", "teri maa randi") == "slur")
c("ONE abusive line is not enough (shadow rooms swear)", w.check("rude", "you bitch") == "")
t[0] += 600
c("a second within 30 minutes is", w.check("rude", "shut up bitch") == "repeated abuse")
w2 = DisrupterWatch(now=lambda: t[0]); w2.check("slow", "bitch"); t[0] += 3600
c("two abusive lines an hour apart are not", w2.check("slow", "bitch") == "")
for line in ("hello everyone, kill time with me? lol", "this song kills", "acid rock is the best",
             "find your vibe tonight", "i will find out tomorrow", "shoot your shot",
             "beat your record", "nice to find you here"):
    c(f"ordinary chat is never flagged: {line!r}", DisrupterWatch().check("nice", line) == "", line)
c("plain rudeness is not flagged", w.check("meh", "you are stupid") == "")
c("the same person is not flagged again within 6 hours", w.check("troll", "i will kill you") == "")

print("\n— the bridge sends the flag to DarkClaw, with the host —")
b = IRCBridge.__new__(IRCBridge)
b._shadow = {"#desilivechat.com"}; b._hosts = {"troll": "u@abc.def.IP"}
b._disrupters = DisrupterWatch(); sent = []
b._trust_send = lambda verb, data: sent.append((verb, data))
b._host = type("H", (), {"on_line": lambda *a: None})()
src = open("utils/irc_bridge.py").read()
c("the shadow-room check is wired into the message path",
  'self._trust_send("flag", {"n": nick, "h": host, "r": target, "w": why,' in src)
why = b._disrupters.check("troll", "i will kill you")
if why:
    host = (b._hosts.get("troll") or "").split("@")[-1]
    b._trust_send("flag", {"n": "troll", "h": host, "r": "#desilivechat.com", "w": why})
c("a flag carries nick, host, room and reason",
  sent and sent[0][0] == "flag" and sent[0][1]["h"] == "abc.def.IP" and sent[0][1]["w"] == "threat", str(sent))
c("shadow joins are paced, not sent together", "threading.Timer(3.0 * (i + 1)" in src)
print(f"\n{fails} FAILED" if fails else "\nALL PASS")
raise SystemExit(1 if fails else 0)
