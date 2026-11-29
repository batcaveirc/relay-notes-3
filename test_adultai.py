"""Adult rooms ask the uncensored providers first, in order; ordinary rooms never do."""
import asyncio
import os

import cogs.ai_cog as ai

fails = 0


def c(name, ok, detail=""):
    global fails
    fails += 0 if ok else 1
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}{'' if ok or not detail else ' — ' + detail}")


def run(adult, keys, adult_results, groq=("groq says hi", "stop", 200)):
    calls, prompts = [], []

    async def fake_adult(session, url, key, model, extra, messages, max_tokens):
        calls.append(url.split("/")[2]); prompts.append(messages[0]["content"])
        return adult_results.get(url.split("/")[2], ("", "", 500))

    async def fake_groq(session, *a):
        calls.append("groq")
        return groq
    saved = {k: os.environ.get(k) for k in ("GROQ_API_KEY", "GEMINI_API_KEY", "POLLINATIONS_API_KEY",
                                           "VENICE_API_KEY", "OPENROUTER_API_KEY")}
    for k in saved:
        os.environ.pop(k, None)
    for k in keys:
        os.environ[k] = "x"
    real = (ai._adult, ai._groq)
    ai._adult, ai._groq = fake_adult, fake_groq
    ai._BENCH.clear()
    try:
        out = asyncio.run(ai.ask("hey you", adult=adult))
    finally:
        ai._adult, ai._groq = real
        for k, v in saved.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
    return out, calls, prompts


out, calls, prompts = run(True, ("GROQ_API_KEY", "VENICE_API_KEY", "OPENROUTER_API_KEY"),
                          {"api.venice.ai": ("mmm, come closer", "stop", 200)})
c("an adult room asks Venice first", calls[:1] == ["api.venice.ai"] and out == "mmm, come closer", f"{calls} {out!r}")
c("and tells the model the room is adult (with the minors limit)", "ADULT ROOM" in prompts[0] and "minors" in prompts[0])
out, calls, _ = run(True, ("GROQ_API_KEY", "VENICE_API_KEY", "OPENROUTER_API_KEY"),
                    {"api.venice.ai": ("", "", 402), "openrouter.ai": ("hey there", "stop", 200)})
c("Venice out of credit → OpenRouter", calls[:2] == ["api.venice.ai", "openrouter.ai"] and out == "hey there", f"{calls}")
out, calls, _ = run(True, ("GROQ_API_KEY", "VENICE_API_KEY"), {"api.venice.ai": ("", "", 500)})
c("all adult providers down → the ordinary pool still answers", out == "groq says hi" and "groq" in calls, f"{calls}")
out, calls, prompts = run(False, ("GROQ_API_KEY", "VENICE_API_KEY", "OPENROUTER_API_KEY"), {})
# CHANGED ON PURPOSE 2026-11-29 (owner: use the keys for ordinary chat too).
# An ordinary room may reach OpenRouter's free router, but no adult provider is
# asked FIRST and the prompt carries no ADULT ROOM note (checked below too).
c("an ordinary room asks the ordinary pool first, not an adult provider",
  calls[0] in ("groq", "openrouter.ai") and "ADULT ROOM" not in "".join(prompts), f"{calls}")
src = open("utils/irc_bridge.py").read()
c("the bridge passes adult=room_is_adult(...)", "adult=self._nsfw.room_is_adult(irc_ch)" in src)

print("\n— the same keys in ordinary chat —")
seen = []
async def fa(session, url, key, model, extra, messages, mt):
    seen.append((url.split("/")[2], model)); return ("", "", 500)
async def fg(session, *a):
    seen.append(("groq", "")); return ("", "", 500)
saved = {k: os.environ.get(k) for k in ("GROQ_API_KEY", "GEMINI_API_KEY", "POLLINATIONS_API_KEY", "VENICE_API_KEY", "OPENROUTER_API_KEY")}
for k in saved: os.environ.pop(k, None)
os.environ.update(GROQ_API_KEY="x", OPENROUTER_API_KEY="x", VENICE_API_KEY="x")
ra, rg = ai._adult, ai._groq
ai._adult, ai._groq = fa, fg; ai._BENCH.clear()
try:
    asyncio.run(ai.ask("hi"))
finally:
    ai._adult, ai._groq = ra, rg
    for k, v in saved.items():
        os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
c("an ordinary room uses OpenRouter's FREE router", ("openrouter.ai", "openrouter/free") in seen, str(seen))
c("and Venice (paid) only as the very last resort", seen[-1] == ("api.venice.ai", "qwen-3-8-flash"), str(seen))
c("never the uncensored adult models in an ordinary room",
  not any(m in ("venice-uncensored-1-2", "cognitivecomputations/dolphin-mistral-24b-venice-edition") for _, m in seen), str(seen))
print(f"\n{fails} FAILED" if fails else "\nALL PASS")
raise SystemExit(1 if fails else 0)
