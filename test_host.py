""".host: greets, breaks lulls, asks DarkClaw for songs — silent while the
chat flows, while one of our bots just spoke, and in rooms where it is off."""
import os
os.environ["HOST_INVITE_EVERY_SEC"] = "0"   # this file tests the batch mode; the 5-second mode is test_invite_step.py
import utils.host as H

fails = 0


def c(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}{'' if ok or not detail else ' — ' + detail}")


class W:
    def __init__(self, dj="Upir42", ai_reply=None):
        self.t = 1_800_000_000.0
        self.said, self.ai_calls, self.ai_reply = [], 0, ai_reply
        self.dj = dj
        self.h = H.Host(say=lambda ch, x: self.said.append(x),
                        is_ours=lambda n: n.lower() in ("luna1", "upir42", "darkclaw"),
                        me=lambda: "Luna1", dj_in=lambda ch: self.dj,
                        ai=self._ai, log=lambda *_: None, now=lambda: self.t, rnd=lambda: 0.0)
        # Unless a test says who is here, everyone who spoke is still here.
        self.h.members = lambda ch: list(dict.fromkeys(e[1] for e in self.h.lines.get(ch.lower(), ())))

    def _ai(self, prompt, done):
        self.ai_calls += 1
        done(self.ai_reply)

    def talk(self, nick, msg, ago=0.0):
        t = self.t
        self.t -= ago
        self.h.on_line("#room", nick, msg)
        self.t = t

    def tick(self):
        self.h.tick(force=True)


print("— off means off —")
w = W(); w.talk("megha", "hi"); w.tick()
c("nothing in a room without host mode", not w.said)

print("\n— greetings —")
w = W(); w.h.on("#room"); w.talk("megha", "hi everyone"); w.t += 30; w.tick()
c("an unanswered hello is greeted by name", len(w.said) == 1 and "megha" in w.said[0], str(w.said))
w = W(); w.h.on("#room"); w.talk("megha", "hi everyone"); w.t += 10; w.talk("pinto", "heyy megha"); w.t += 20; w.tick()
c("not when a person already answered", not w.said, str(w.said))

print("\n— flowing chat —")
w = W(); w.h.on("#room")
for i, n in enumerate(["megha", "pinto", "megha", "pinto", "megha"]):
    w.talk(n, f"line {i}", ago=60 - i * 10)
w.talk("rahul", "hello")
w.tick()
c("says nothing — the room is doing fine on its own", not w.said, str(w.said))

print("\n— a lull —")
w = W(ai_reply="megha, pinto — so who's picking the next movie?"); w.h.on("#room")
w.talk("megha", "that film was bad", ago=8 * 60); w.talk("pinto", "nah it was fun", ago=7 * 60)
w.tick()
c("one icebreaker naming both", len(w.said) == 1 and "megha" in w.said[0] and "pinto" in w.said[0], str(w.said))
w.t += 120; w.tick()
c("and not another two minutes later", len(w.said) == 1, str(w.said))
w = W(ai_reply="I could not reach the AI right now."); w.h.on("#room")
w.talk("megha", "x", ago=8 * 60); w.talk("pinto", "y", ago=7 * 60); w.tick()
c("an AI error text never reaches the room — canned line instead",
  len(w.said) == 1 and "AI" not in w.said[0] and "megha" in w.said[0], str(w.said))

print("\n— another bot just spoke —")
w = W(); w.h.on("#room")
w.talk("megha", "x", ago=8 * 60); w.talk("pinto", "y", ago=7 * 60); w.talk("Upir42", "▶ song", ago=60)
w.tick()
c("she waits", not w.said, str(w.said))

print("\n— songs —")
w = W(); w.h.on("#room"); w.t += 36 * 60
w.talk("megha", "x", ago=90); w.talk("pinto", "y", ago=60); w.talk("rahul", "z", ago=30); w.talk("megha", "w", ago=10)
w.tick()
c("asks DarkClaw for a song while people talk", len(w.said) == 1 and w.said[0].startswith(",yt "), str(w.said))
w.t += 5 * 60; w.talk("megha", "a"); w.talk("pinto", "b"); w.tick()
c("and not again five minutes later", sum(x.startswith(",yt") for x in w.said) == 1, str(w.said))
w = W(dj=""); w.h.on("#room"); w.t += 36 * 60
w.talk("megha", "x", ago=90); w.talk("pinto", "y", ago=60); w.talk("rahul", "z", ago=30); w.talk("megha", "w", ago=10)
w.tick()
c("no ,yt into a room DarkClaw is not in", not w.said, str(w.said))
w = W(); w.h.on("#room"); w.t += 36 * 60; w.tick()
c("no song into a silent room", not w.said, str(w.said))

print("\n— load —")
w = W(ai_reply="megha and pinto, settle it"); w.h.ai_per_hour = 2; w.h.on("#room")
for _ in range(6):
    w.h.lines.clear()
    w.talk("megha", "x", ago=8 * 60); w.talk("pinto", "y", ago=7 * 60)
    w.tick(); w.t += 11 * 60
c("AI capped per hour, canned after that", w.ai_calls == 2, f"ai calls {w.ai_calls}")
w = W(); w.h.on("#room"); w.talk("megha", "hi"); w.h.tick(); w.h.tick()
c("tick() without force runs at most once a minute", len(w.said) <= 1, str(w.said))


print("\n— inviting: only from the room named in the command —")
def iw(source):
    w = W()
    rooms = {"#room": ["megha", "pinto", "Luna1"],
             "#src": ["@opguy", "Upir42", "megha", "riya", "sam16", "teenqueen", "arjun", "NickServ"],
             "#homeshadow": ["neha", "kiran"]}
    w.invites = []
    w.h.members = lambda ch: [n.lstrip("@+") for n in rooms.get(ch.lower(), [])]
    w.h.prefixed = lambda ch, n: any(x.lstrip("@+") == n and x[0] in "@+" for x in rooms.get(ch.lower(), []))
    w.h.invite = lambda n, ch: w.invites.append((n, ch))
    w.h.on("#room", source)
    w.t += 13 * 60
    w.talk("megha", "x", ago=60); w.talk("pinto", "y", ago=30)
    w.h._last_tick = 0; w.tick()
    return w
w = iw("")
c("no source room named → no invitations at all", not w.invites, str(w.invites))
w = iw("#src")
names = {n for n, _ in w.invites}
c("invites someone from the named room", w.invites and all(ch == "#room" for _, ch in w.invites), str(w.invites))
c("only eligible people: never ops, our bots, services, people already here, or minor-looking nicks",
  names and names <= {"riya", "arjun"}, str(names))
c("never anybody from a room she merely sits in", not names & {"neha", "kiran"}, str(names))
n1 = len(w.invites); w.t += 60; w.talk("megha", "z"); w.talk("pinto", "q"); w.tick()
c("and the next batch waits minutes", len(w.invites) == n1, str(w.invites))
# CHANGED ON PURPOSE 2026-11-28 (owner): host fills an EMPTY room first.
w2 = W(); w2.invites = []
w2.h.members = lambda ch: ["riya", "priya7"] if ch == "#src" else []
w2.h.prefixed = lambda ch, n: False
w2.h.invite = lambda n, ch: w2.invites.append(n)
w2.h.on("#room", "#src"); w2.t += 13 * 60; w2.tick()
c("a silent, empty room is invited into too", w2.invites == ["riya", "priya7"] or set(w2.invites) == {"riya", "priya7"},
  str(w2.invites))
c("status names the source", "inviting from #src" in w.h.status("#room"), w.h.status("#room"))


print("\n— a busy room: back seat —")
w = W(); w.invites = []
w.h.members = lambda ch: ["riya", "arjun"]; w.h.prefixed = lambda ch, n: False
w.h.invite = lambda n, ch: w.invites.append(n)
w.h.on("#room", "#src"); w.t += 40 * 60
for i in range(12):
    w.talk(["megha", "pinto", "rahul", "neha"][i % 4], f"l{i}", ago=9 * 60 - i * 40)
w.h.rooms["#room"]["greet_for"] = ("rahul", w.t - 5)
w.tick()
c("no lines, no invites, no songs while 3+ people carry the room", not w.said and not w.invites,
  str((w.said, w.invites)))
c("status says back seat", "back seat" in w.h.status("#room"), w.h.status("#room"))
w.h.lines.clear(); w.talk("megha", "x", ago=8 * 60); w.talk("pinto", "y", ago=7 * 60); w.tick()
c("and resumes once it slows", len(w.said) == 1, str(w.said))
print("\n— command spelling —")


print("\n— the feminine target, in batches of 15 —")
w = W(); w.invites = []
pool = [f"priya{i}" for i in range(20)] + ["arjun", "rahul_22", "f16", "ChanServ"]
w.h.members = lambda ch: pool if ch == "#src" else ["megha", "pinto"]
w.h.prefixed = lambda ch, n: False
w.h.invite = lambda n, ch: w.invites.append(n)
w.h.on("#room", "#src"); w.t += 13 * 60
w.talk("megha", "x", ago=60); w.talk("pinto", "y", ago=30); w.tick()
c("a batch is 15 people", len(w.invites) == 15, f"{len(w.invites)}: {w.invites}")
c("all from the feminine half — never arjun, rahul_22, a minor or a service",
  all(n.startswith("priya") for n in w.invites), str(w.invites))


print("\n— starting the room —")
w = W(); w.h.members = lambda ch: ["megha", "pinto", "Luna1"]; w.h.on("#room"); w.tick()
# CHANGED ON PURPOSE 2026-12-04: one person, one question — never two strangers paired.
c("a silent room with people gets an opener naming one of them",
  len(w.said) == 1 and (("megha" in w.said[0]) != ("pinto" in w.said[0])), str(w.said))
w = W(); w.h.members = lambda ch: ["megha"]; w.h.on("#room"); w.tick()
c("not with only one person present", not w.said, str(w.said))
w = W(); w.h.members = lambda ch: ["riya", "sana", "Upir42"]; w.h.on("#room")
w.h.on_join("#room", "riya"); w.h.on_join("#room", "sana"); w.h.on_join("#room", "Upir42"); w.h.on_join("#room", "gone_already")
# CHANGED ON PURPOSE 2026-12-05: only a newcomer who SAYS something is greeted,
# one at a time (greeting every joiner, with invites every 5 s, was a flood).
w.talk("sana", "hi"); w.talk("riya", "hello")
w.tick()
c("a newcomer who speaks is welcomed by name, one at a time, never our bots",
  len(w.said) == 1 and (("riya" in w.said[0]) != ("sana" in w.said[0])) and "Upir42" not in w.said[0]
  and "gone_already" not in w.said[0], str(w.said))


print("\n— never name somebody who has left —")
w = W(ai_reply="megha, pinto — and prachi28, karaoke night?"); w.h.on("#room")
w.talk("megha", "x", ago=8 * 60); w.talk("pinto", "y", ago=7 * 60); w.talk("prachi28", "hi", ago=9 * 60)
w.h.members = lambda ch: ["megha", "pinto"]
w.tick()
c("an AI line naming someone who left is replaced", len(w.said) == 1 and "prachi28" not in w.said[0], str(w.said))
w = W(); w.h.on("#room"); w.talk("prachi28", "x", ago=8 * 60); w.talk("pinto", "y", ago=7 * 60)
w.h.members = lambda ch: ["pinto", "rahul"]; w.tick()
c("a lull icebreaker never pairs someone who left", not any("prachi28" in x for x in w.said), str(w.said))
w = W(); w.h.on("#room"); w.h.members = lambda ch: ["riya", "megha"]; w.h.on_join("#room", "riya")
pending = []
w.h.ai = lambda prompt, done: pending.append(done)
w.tick(); w.h.members = lambda ch: ["megha"]
for d in pending: d("hey riya! megha, ask her where she is from")
c("a welcome is dropped if they left while it was being written", not w.said, str(w.said))


print("\n— minors, and the other bot getting there first —")
w = W(); w.h.members = lambda ch: ["female14", "riya", "megha"]; w.h.on("#room")
w.h.on_join("#room", "female14"); w.h.on_join("#room", "riya"); w.tick()
c("a minor-looking nick is never welcomed or introduced", w.said and not any("female14" in x for x in w.said), str(w.said))
w = W(); w.h.members = lambda ch: ["riya", "megha", "Upir42"]; w.h.on("#room"); w.h.on_join("#room", "riya")
pending = []
w.h.ai = lambda prompt, done: pending.append(done)
w.tick(); w.t += 5; w.talk("Upir42", "heyy riya!")
for d in pending: d("hey riya! megha, ask her where she is from")
c("dropped if the other bot welcomed them while it was being written", not w.said, str(w.said))

print("\n— never name someone who is not here; never pair the owner (2026-11-29) —")
w = W(ai_reply="megha, pinto — did Ananya23 ever tell you about goa?"); w.h.on("#room")
w.h.invited["ananya23"] = w.t                 # invited, never came
w.talk("megha", "x", ago=8 * 60); w.talk("pinto", "y", ago=7 * 60); w.tick()
c("an AI line naming an invited-but-absent nick is replaced by a canned one",
  len(w.said) == 1 and "Ananya23" not in w.said[0], str(w.said))
w = W(ai_reply="megha, pinto — did prachi28 leave already?"); w.h.on("#room")
w.talk("prachi28", "bye", ago=3 * 3600)        # spoke hours ago, gone now
w.h.members = lambda ch: ["megha", "pinto"]
w.talk("megha", "x", ago=8 * 60); w.talk("pinto", "y", ago=7 * 60)
w.h.members = lambda ch: ["megha", "pinto"]; w.tick()
c("nor someone who left hours ago", len(w.said) == 1 and "prachi28" not in w.said[0], str(w.said))
w = W(); w.h.on("#room"); w.h.members = lambda ch: ["Vikram", "megha", "pinto"]
w.h.ai = None; w.t += 3600; w.tick()
c("the silent-room opener never pairs the owner", w.said and not any("Vikram" in x for x in w.said), str(w.said))
w = W(); w.h.ai = None; w.h.on("#room")
w.talk("sneha", "anyone?", ago=60)             # spoke, then left
w.h.members = lambda ch: ["riya", "megha"]; w.h.on_join("#room", "riya"); w.talk("riya", "hi"); w.tick()
c("a newcomer is never handed to someone who already left",
  w.said and not any("sneha" in x for x in w.said), str(w.said))

print(f"\n{fails} FAILED" if fails else "\nALL PASS")
raise SystemExit(1 if fails else 0)
