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
# Real #trivia lines, 2026-12-22 (owner: "the trivia answers are not matching
# with the questions sometimes").
def say(*lines, who="trivia"):
    out = None
    for ln in lines:
        out = h.feed(who, ln) or out
    return out
got = say("What part of the brain takes its name from the Greek for seahorse?",
          "Here's your hint, answer space: -----------")
h.feed("Sanya", "hippocampus")
got = say("Winner: Sanya Answer: Hippocampus Time: 5.015 Streak: 1 Points: 158870 WPM: 26 Rank: 2nd")
c("the score fields after the answer are cut off", got == ("What part of the brain takes its name from the Greek for seahorse?", "Hippocampus"), str(got))
got = say("what was unusual about stanley steamer, a five-year-old gelding that lost its one-and-only harness race at floridas pompano spark in 1974?",
          "Here's your hint, answer space: -- --- - -----", "1st Hint: -t --s - -e-r-", "2nd Hint: -t was - zebra",
          "Winner: Sanya Answer: it was a zebra Time: 33.109 Streak: 3 Points: 158884 WPM: 5 Rank: 2nd")
c("a several-word answer with hints in between", got and got[1] == "it was a zebra", str(got))
# A round with no "?" whose answer would otherwise land on the previous question.
say("What important internal organ does the ostrich lack?", "Here's your hint, answer space: -----------")
say("Complete the phrase: you have ___", "Here's your hint, answer space: --- ---- ----")
got = say("Winner: Glytch Answer: you have lost Time: 45.734 Streak: 2 Points: 167354 WPM: 3 Rank: 1st")
c("an answer goes with ITS question, not the one before", got == ("Complete the phrase: you have ___", "you have lost"), str(got))
c("…and the unanswered question is not paired with anything", not any(x[0].startswith("What important internal organ") for x in h.bank))
say("which author introduced the word robot into the modern vocabulary?", "Here's your hint, answer space: ----- -----")
got = say("Winner: Glytch Answer: karel capek jr Time: 37.766")
c("an answer that does not fit the announced shape is not kept", got is None, str(got))
h.feed("Sanya", "life?")
c("players' guesses ending in '?' are never questions", not any(x[0] == "life?" for x in h.bank))
say("What is the capital of Australia?", "Here's your hint, answer space: --------"); t[0] += 10
say("Winner: x Answer: Canberra Time: 3")
say("What is the capital of Australia?", "Here's your hint, answer space: --------"); t[0] += 10
c("a question already known is not stored twice", say("Winner: y Answer: Canberra Time: 2") is None
  and sum(x[0] == "What is the capital of Australia?" for x in h.bank) == 1)
say("Which river flows through Cairo?", "Here's your hint, answer space: ----")
t[0] += 600
c("an answer long after the question is not paired with it", say("Winner: z Answer: Nile Time: 2") is None)
old = Harvester([["Who wrote Hamlet?", ["Shakespeare Time: 4"]], ["Q?", ["a"], "-"]])
c("entries learned before the shape check are dropped on load", len(old.bank) == 1, str(old.bank))
tv = Trivia(extra=lambda: h.bank)
c("learned questions join the quiz bank", any(x[0] == "What is the capital of Australia?" for x in tv._bank()))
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
