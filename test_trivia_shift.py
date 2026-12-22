"""The answer revealed is the answer to the question asked, even when the bank
of learned questions shifts while the round is open (live 2026-12-22: "nick
rhodes from duran duran produced whose first album?" -> "The answer was July
1st, 1867"). Learned entries are added during play and the oldest drop off."""
import sys
from utils.trivia import Trivia
fails = 0
def c(n, ok, d=""):
    global fails
    fails += 0 if ok else 1
    print(f"  [{'PASS' if ok else 'FAIL'}] {n}{'' if ok else ' — ' + str(d)}")
learned = [[f"learned question number {i}?", [f"answer{i}"], "-"] for i in range(50)]
t = Trivia(extra=lambda: learned)
for rnd in range(200):
    q = t.next_question() if rnd else t.start()
    # the bank changes under the open round: a new one learned, the oldest dropped
    learned.append([f"new question {rnd}?", [f"new{rnd}"], "-"]); learned.pop(0)
    a = t.answer_text()
    pair = next((x for x in [tuple(y) for y in learned] + [tuple(y) for y in __import__('utils.trivia', fromlist=['QUESTIONS']).QUESTIONS] if x[0] == q), None)
    want = (pair[1][0] if pair else None)
    if q.startswith("learned question number "):
        want = "answer" + q.split("number ")[1].rstrip("?")
    elif q.startswith("new question "):
        want = "new" + q.split("question ")[1].rstrip("?")
    if want is not None and a != want:
        c(f"round {rnd}: the answer belongs to the question", False, f"{q!r} -> {a!r}, want {want!r}")
        break
    if want is not None and t.check("riya", want) != "riya":
        c(f"round {rnd}: the right answer wins", False, f"{q!r} / {want!r}")
        break
c("200 rounds while the bank shifts: every answer belongs to its question", fails == 0)
print(f"\n{fails} FAILED" if fails else "\nALL PASS"); sys.exit(1 if fails else 0)
