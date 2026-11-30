"""Andromeda hosts when she feels like it (owner 2026-11-30): off at login,
random spells, an owner's .host on/off holds three hours. Simulated week."""
import random
import sys

from utils.mood import Mood, MIN

fails = 0
def check(name, ok, detail=""):
    global fails
    fails += 0 if ok else 1
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}{'' if ok else ' — ' + str(detail)}")

t = [0.0]
r = random.Random(7)
m = Mood(now=lambda: t[0], rnd=r.random, log=lambda *_: None)
check("off at login", not m.hosting)
on = spells = longest = cur = 0
for i in range(7 * 24 * 60):
    t[0] = i * MIN
    if m.tick() == "on":
        spells += 1; cur = 0
    if m.hosting:
        on += 1; cur += 1; longest = max(longest, cur)
share = on / (7 * 24 * 60)
check(f"hosts some of the time, not most ({share:.0%})", 0.03 < share < 0.35)
check(f"in separate spells ({spells})", spells >= 5)
check(f"no spell past an hour ({longest}m)", longest <= 61)
t[0] = 0
h = Mood(now=lambda: t[0], rnd=lambda: 0.0, log=lambda *_: None)
h.manual(False)
t[0] = 60 * MIN
check("an owner's .host off holds", h.tick() == "" and not h.hosting)
t[0] = 181 * MIN
check("then the mood decides again", h.tick() == "on")
print(f"\n{fails} FAILED" if fails else "\nALL PASS")
sys.exit(1 if fails else 0)
