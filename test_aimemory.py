"""She remembers what she judges worth remembering (owner, 2026-12-22)."""
import sys
from utils.aimemory import parse, note, Noticer
from utils.autofacts import Facts
fails = 0
def c(n, ok, d=""):
    global fails
    fails += 0 if ok else 1
    print(f"  [{'PASS' if ok else 'FAIL'}] {n}{'' if ok or not d else ' — ' + d}")
spoke = {"wolfman", "Ruchi", "LiBu"}
got = parse("wolfman | says his roommate is the funniest person he knows\nRuchi | hated bitter gourd as a kid, loves it now\n"
            "Hazel | is moving to pune\nLiBu | 29, female, from delhi\nLiBu | her insta is libu_99", spoke)
c("facts about people who spoke are kept", ("ruchi", "hated bitter gourd as a kid, loves it now") in got and any(n == "wolfman" for n, _ in got), str(got))
c("nothing pinned on someone who did not speak", not any(n == "hazel" for n, _ in got))
c("age and socials are never kept", not any(n == "libu" for n, _ in got), str(got))
f = Facts("")
c("a new note is stored once", note(f, "ruchi", "loves bitter gourd now") and not note(f, "ruchi", "she loves bitter gourd now"))
c("…and reaches the reply prompt", "ruchi: loves bitter gourd now" in f.prompt_line(["Ruchi"]).lower())
t = [1e9]; calls = []
n = Noticer(lambda s, l: (calls.append(1), "wolfman | has an exam on friday")[1], now=lambda: t[0], min_lines=3)
n.hear("wolfman", "exam on friday ugh"); n.hear("Ruchi", "good luck")
c("not before enough lines", not n.due())
n.hear("wolfman", "thanks")
c("one pass keeps what the AI noticed", n.pass_(f) == [("wolfman", "has an exam on friday")])
for x in "abc": n.hear("LiBu", x)
c("then waits", not n.due() and len(calls) == 1)
t[0] += 16 * 60
c("then goes again", n.due())
# .memory through the real handler shows what she noticed herself.
import shared_cmds, utils.irc_bridge as ib
from utils.irc_bridge import IRCBridge
br = IRCBridge.__new__(IRCBridge)
br._nick = "Avni25"; out = []
br._queue = lambda ch, line: out.append(line); br._notice = lambda n, line: out.append(line)
br.__dict__["_noticer_obj"] = n; br._facts = lambda: f
shared_cmds.is_irc_owner = lambda *a: True
ib.TRUST_CHANNEL = "#batcave-trust"
br.try_owner_memory("#batcave-trust", "Vikram", ".memory")
c(".memory lists what she noticed herself", any("Auto-memory:" in l and "wolfman — has an exam on friday" in l for l in out), str(out))
print(f"\n{fails} FAILED" if fails else "\nALL PASS"); sys.exit(1 if fails else 0)
