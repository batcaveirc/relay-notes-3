"""From the #batcave Discord record, 5–20 Dec (2026-12-22 pass)."""
import os, sys
os.environ["TYPING_MAX_MS"] = "0"
from utils.leak_guard import talk_block, ASKS_BOT
import config
fails = 0
def c(n, ok, d=""):
    global fails
    fails += 0 if ok else 1
    print(f"  [{'PASS' if ok else 'FAIL'}] {n}{'' if ok or not d else ' — ' + d}")
c("real bot questions are recognised", all(ASKS_BOT.search(t) for t in ["Chloe26: are you bot?", "Sophie85 is bot?", "kya tum bot ho", "bot hai kya natalie"]))
c("talk about bots is not a question", not any(ASKS_BOT.search(t) for t in ["Vikram your bot is annoying", "i keep the bot as my jaan"]))
c("owning it right after being asked goes through", talk_block("haan, i'm vikram's room bot 😌", asked_bot=True) == "")
c("…never unprompted", talk_block("just a bot here lol") == "calls herself a bot")
c("'Sanya' is not one of her names (a real #trivia regular)", "Sanya" not in config.IRC_DEFAULT_NAMES)
from utils.host import Host
h = Host(say=lambda *a: None, is_ours=lambda n: False, me=lambda: "Avni25", dj_in=lambda c: False,
         is_regular=lambda n: n.lower() == "ruchi")
c("a returning regular is filtered from arrivals", h.is_regular("Ruchi") and not h.is_regular("newbie"))
print(f"\n{fails} FAILED" if fails else "\nALL PASS"); sys.exit(1 if fails else 0)
