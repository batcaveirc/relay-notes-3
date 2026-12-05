"""Brownie-point trivia (owner, 2026-12-05): questions learned from #trivia,
asked now and then in #batcave, points that last, praise for the top three."""
import os, sys, time
os.environ["TYPING_MAX_MS"] = "0"
from collections import deque
from utils.quiz import Harvester, Board
from utils.trivia import Trivia
fails = 0
def c(n, ok, d=""):
    global fails
    fails += 0 if ok else 1
    print(f"  [{'PASS' if ok else 'FAIL'}] {n}{'' if ok or not d else ' — ' + d}")
t = [1000.0]
h = Harvester(now=lambda: t[0])
h.feed("TriviaBot", "\x0312Question #12:\x03 What is the capital of Australia?")
h.feed("TriviaBot", "Hint: C _ _ _ _ _ _ _")
t[0] += 40
c("a #trivia question and its revealed answer are learned", h.feed("TriviaBot", "Time's up! The answer was: Canberra.") == ("What is the capital of Australia?", "Canberra"))
h.feed("TriviaBot", "[Geography] Which river flows through Cairo?")
c("…in another bot's format too ('Winner: x! Answer: y')", h.feed("TriviaBot", "Winner: ruchi! Answer: Nile") == ("Which river flows through Cairo?", "Nile"))
h.feed("TriviaBot", "What is the capital of Australia?"); t[0] += 10
c("a question already known is not stored twice", h.feed("TriviaBot", "The answer was Canberra") is None and len(h.bank) == 2)
h.feed("someone", "anyone know a good movie to watch tonight?")
t[0] += 600
c("an answer long after the question is not paired with it", h.feed("someone", "answer is netflix") is None)
tv = Trivia(extra=lambda: h.bank)
c("learned questions join the quiz bank", any(q == "What is the capital of Australia?" for q, _ in tv._bank()))
b = Board()
b.award("ruchi"); b.award("ruchi")
pts, old, new = b.award("meera")
c("points add up and rank", b.rank_of("ruchi") == 1 and b.rank_of("meera") == 2 and pts == 1)
c("climbing into the top 3 gets praise", "#2" in b.praise("meera", old, new) or "top 3" in b.praise("meera", old, new), b.praise("meera", old, new))
c("staying put gets none", b.praise("ruchi", 1, 1) == "")
c(".top shows the board", b.top().startswith("Brownie board: #1 ruchi (2)"), b.top())
b2 = Board(b.dumps())
c("the board survives a restart", b2.rank_of("ruchi") == 1 and b2.scores["meera"][1] == 1)
# the random question in the room: only with people around, never in a busy stretch
from utils.irc_bridge import IRCBridge
br = IRCBridge.__new__(IRCBridge)
br._nick = "Avni25"; br._trivia = Trivia(); br._trivia_channel = ""; br._trivia_timer = None
br._recent = {"#batcave": deque(maxlen=60)}
br._main_room = lambda: "#batcave"; br.is_one_of_ours = lambda n: False; br._may_speak = lambda ch, v: True
asked = []; br._trivia_ask = lambda ch, q: asked.append(q)
br._quiz_next_at = time.time() - 1
br._quiz_tick()
c("no question to an empty room", not asked)
for i, n in enumerate(["meera", "ruchi", "zed", "meera"]):
    br._recent["#batcave"].append((n, "hi"))
br._quiz_next_at = time.time() - 1
br._quiz_tick()
c("a question when a few people are around", len(asked) == 1, str(asked))
c("…and the next one is 40-90 minutes away", 40 * 60 - 5 <= br._quiz_next_at - time.time() <= 90 * 60 + 5)
print(f"\n{fails} FAILED" if fails else "\nALL PASS"); sys.exit(1 if fails else 0)
