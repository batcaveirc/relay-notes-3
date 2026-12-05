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
# 2026-12-05: the gap went from 90 to 120 minutes.
T[0] += 125 * 60; a.note("megha", "x"); a.note("pinto", "y"); T[0] += 61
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
# 2026-12-04 owner: "the hindi bot is still sending english voices on its own".
# Her own clips are spoken in Hindi: every fallback line is Hindi (-> Swara),
# and the clip path goes through to_hindi_speech before make_clip.
from utils.autovoice import CANNED_HI, AutoVoice as _AV
from utils.lang import is_hindi as _hi
check = globals().get("check") or globals().get("c")
_ok = all(_hi(x.replace("{n}", "Ruchi")) for x in CANNED_HI) and _AV().canned_hindi("Ruchi").count("Ruchi") == 1
_src = open("utils/irc_bridge.py").read()
_wired = "spoken = await to_hindi_speech(line) or self._autovoice.canned_hindi(nick)" in _src and "await make_clip(spoken)" in _src
if check:
    check("her own clips fall back to Hindi lines (Swara), never English", _ok)
    check("…and every clip line is turned into Hindi before the voice", _wired)
else:
    print(f"  [{'PASS' if _ok else 'FAIL'}] her own clips fall back to Hindi lines (Swara), never English")
    print(f"  [{'PASS' if _wired else 'FAIL'}] …and every clip line is turned into Hindi before the voice")

print(f"\n{fails} FAILED" if fails else "\nALL PASS")
raise SystemExit(1 if fails else 0)
