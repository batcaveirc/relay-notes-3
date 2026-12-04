"""The owner is defended against hostile remarks (owner, 2026-12-04)."""
import asyncio, sys
from utils.ownerguard import OwnerGuard
fails = 0
def c(n, ok, d=""):
    global fails
    fails += 0 if ok else 1
    print(f"  [{'PASS' if ok else 'FAIL'}] {n}{'' if ok or not d else ' — ' + d}")
t = [1_800_000_000.0]; asked = [0]
async def ask(p):
    asked[0] += 1
    return ('{"hostile":true,"reply":"meera, he is my guy - try a personality first"}'
            if "boring" in p else '{"hostile":false,"reply":""}')
g = OwnerGuard(["vikram", "vampire"], ask, now=lambda: t[0], log=lambda x: None)
async def main():
    c("a line naming him is noticed", g.mentions("vikram is so boring"))
    c("'vikramaditya' is not him", not g.mentions("vikramaditya was a king"))
    c("a hostile remark gets a defending reply", "my guy" in await g.answer("meera", "vikram is so boring, nobody likes him"))
    t[0] += 300
    c("friendly talk about him gets nothing", await g.answer("ruchi", "where is vikram today") == "")
    n = asked[0]
    c("one check per speaker per 2 minutes", await g.answer("ruchi", "vikram is boring") == "" and asked[0] == n)
    c("a line not about him costs nothing", await g.answer("zed", "hello") == "" and asked[0] == n)
    async def bad(p): return "not json"
    c("a broken AI answer never posts", await OwnerGuard(["vikram"], bad, log=lambda x: None).answer("x", "vikram sucks") == "")
asyncio.run(main())
src = open("utils/irc_bridge.py").read()
c("she leaves it to DarkClaw when DarkClaw is in the room", "self._dj_in(chan)" in src and "_maybe_defend_owner(target, nick, message)" in src)
print(f"\n{fails} FAILED" if fails else "\nALL PASS"); sys.exit(1 if fails else 0)
