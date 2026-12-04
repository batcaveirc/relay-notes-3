"""Hosting invites (owner, 2026-12-04): "invite every 5 second till the room is
talking then only talk or else continue inviting"."""
import sys
from collections import deque
from utils import host as H
fails = 0
def c(n, ok, d=""):
    global fails
    fails += 0 if ok else 1
    print(f"  [{'PASS' if ok else 'FAIL'}] {n}{'' if ok or not d else ' — ' + d}")
t = [1_800_000_000.0]   # a real clock: "invited 24h ago" counts from 0
invited = []
src = [f"girl{i}" for i in range(40)]
h = H.Host(say=lambda ch, x: None, is_ours=lambda n: n.lower() == "avni25", me=lambda: "Avni25", dj_in=lambda ch: "",
           ai=None, log=lambda x: None, members=lambda ch: (src if ch == "#src" else ["Avni25", "vikram"]),
           prefixed=lambda ch, n: False, invite=lambda n, ch: invited.append(n), now=lambda: t[0])
h.on("#batcave", "#src")
for _ in range(30):            # 30 seconds of a quiet room, stepped each second
    t[0] += 1; h.invite_step()
c("a quiet room gets one invite every 5 seconds", 5 <= len(invited) <= 7, str(len(invited)))
c("nobody is invited twice", len(set(invited)) == len(invited))
# The room starts talking: 4+ lines from 2+ people in 4 minutes.
lines = h.lines.setdefault("#batcave", deque(maxlen=60))
for i in range(6):
    lines.append((t[0], ["meera", "ruchi"][i % 2], "hey"))
n0 = len(invited)
for _ in range(30):
    t[0] += 1; h.invite_step()
c("while the room is talking, no invites", len(invited) == n0, str(len(invited) - n0))
t[0] += 600                    # the talk dies down
for _ in range(10):
    t[0] += 1; h.invite_step()
c("when it goes quiet again, inviting resumes", len(invited) > n0)
h.pause_invites(600, "test")
n1 = len(invited)
for _ in range(20):
    t[0] += 1; h.invite_step()
c("the server saying slow down pauses invites", len(invited) == n1)
print(f"\n{fails} FAILED" if fails else "\nALL PASS"); sys.exit(1 if fails else 0)
