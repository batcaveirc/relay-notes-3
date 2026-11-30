"""Auto voice: a witty clip to someone talking — rare, never at owners/bots/
minors/absentees, never on top of our bots (owner, 2026-11-29)."""
import os
from utils.autovoice import AutoVoice, tidy

fails = 0
def c(name, ok, d=""):
    global fails
    fails += 0 if ok else 1
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}{'' if ok else ' — ' + d}")

T = [1_800_000_000.0]
mk = lambda: AutoVoice(now=lambda: T[0], rnd=lambda: 0.0)
skip = lambda n: n.lower() in ("vikram", "darkclaw", "female14")
a = mk(); a.note("megha", "hi")
c("one person talking is not enough", a.pick(skip) is None)
a.note("pinto", "yo megha"); T[0] += 70
p = a.pick(skip)
c("two people talking: someone gets one, with what they said", p and p["nick"] in ("megha", "pinto") and p["said"], str(p))
a.sent_to(p["nick"]); T[0] += 600; a.note("megha", "x"); a.note("pinto", "y")
c("not again within the gap", a.pick(skip) is None)
T[0] += 95 * 60; a.note("megha", "x"); a.note("pinto", "y"); T[0] += 61
q = a.pick(skip)
c("after the gap, never the same person twice running", q and q["nick"] != p["nick"], str(q))
a = mk(); a.note("Vikram", "hi"); a.note("female14", "hey"); a.note("megha", "sup"); T[0] += 61
c("never the owner or a minor-looking nick", (a.pick(skip) or {}).get("nick") == "megha")
a = mk(); a.note("megha", "a"); a.note("pinto", "b"); a.note("DarkClaw", "hello", True)
c("not right after one of our bots spoke", a.pick(skip) is None)
a = mk(); a.note("megha", "a"); a.note("DarkClaw", "🔊 megha https://x", True); T[0] += 300; a.note("pinto", "b")
c("not while the other bot's clip is fresh", a.pick(skip) is None)
os.environ["AUTOVOICE"] = "off"; a = mk(); a.note("megha", "a"); a.note("pinto", "b"); T[0] += 61
c("AUTOVOICE=off turns it off", a.pick(skip) is None); del os.environ["AUTOVOICE"]
c("a model line without their name is refused", tidy("you are funny", "megha") == "")
c("…and quotes are stripped from a good one", tidy('"megha, you are funny"', "megha") == "megha, you are funny")
print(f"\n{fails} FAILED" if fails else "\nALL PASS")
raise SystemExit(1 if fails else 0)
