"""Andromeda's invite judgement must equal DarkClaw's recruit.js, nick for nick.

nickrules.json carries the answers recruit.js gave for every probe when it was
exported; a single disagreement here means the Python port has drifted.
"""
import json
import pathlib

from utils import nickrules as R

fails = 0
probes = json.loads((pathlib.Path("utils") / "nickrules.json").read_text())["probes"]
bad = []
for nick, want in probes.items():
    got = {"fem": R.looks_feminine(nick), "bad": R.unwelcome(nick)}
    if got != want:
        bad.append(f"{nick}: js={want} py={got}")
ok = not bad
fails += 0 if ok else 1
print(f"  [{'PASS' if ok else 'FAIL'}] all {len(probes)} probes agree with recruit.js"
      + ("" if ok else " — " + "; ".join(bad[:8])))
for nick, want in (("Priya25f", True), ("Nishant", False), ("f16", False), ("_F_Groped", False),
                   ("ChanServ", False), ("Rahul", False)):
    got = R.invitable(nick)
    if got != want:
        fails += 1
    print(f"  [{'PASS' if got == want else 'FAIL'}] invitable({nick!r}) is {want}")
print(f"\n{fails} FAILED" if fails else "\nALL PASS")
raise SystemExit(1 if fails else 0)
