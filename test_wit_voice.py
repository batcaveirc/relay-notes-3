"""Wit.ai first, Groq the fallback; WIT_SHARE mixes them at random
(owner, 2026-12-01). Fake HTTP session, no network, no real token."""
import asyncio, os, sys
os.environ["WIT_TOKEN"] = "test-token"; os.environ["GROQ_API_KEY"] = "g"
from utils import autovoice as av

fails = 0
def c(name, ok, d=""):
    global fails
    fails += 0 if ok else 1
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}{'' if ok or not d else ' — ' + d}")

class Resp:
    def __init__(self, status, body=b"\x01" * 500): self.status, self.body = status, body
    async def __aenter__(self): return self
    async def __aexit__(self, *a): return False
    async def read(self): return self.body
    async def text(self): return "nope"

class Sess:
    def __init__(self, wit, groq, calls): self.wit, self.groq, self.calls = wit, groq, calls
    async def __aenter__(self): return self
    async def __aexit__(self, *a): return False
    def post(self, url, **kw):
        self.calls.append(url)
        return Resp(self.wit if "wit.ai" in url else self.groq)

async def run(wit, groq, r):
    calls = []
    av.aiohttp.ClientSession = lambda **kw: Sess(wit, groq, calls)
    async def up(s, data, name, typ): return {"url": "https://x/" + name, "size": len(data), "type": typ}
    async def mp3(d): return d
    av.upload_clip, av.to_mp3 = up, mp3
    try: got = await av.make_clip("hello there", rnd=lambda: r)
    except Exception as e: got = {"err": str(e)}
    return got, calls

async def main():
    got, calls = await run(200, 400, 0.0)
    c("Wit picked: an mp3 from Wit, Groq not asked", got.get("type") == "audio/mpeg" and not any("groq" in u for u in calls), str(calls))
    got, calls = await run(401, 200, 0.0)
    c("Wit picked and refusing: Groq covers it", any("groq" in u for u in calls) and "url" in got, str(got))
    os.environ["WIT_SHARE"] = "0.5"   # the random-mix mode
    got, calls = await run(200, 400, 0.9)
    c("Groq picked and refusing: Wit covers it", calls[0].find("groq") >= 0 and calls[-1].find("wit.ai") >= 0 and "url" in got, str(calls))
    got, calls = await run(200, 200, 0.9)
    c("Groq picked and fine: Wit not asked", not any("wit.ai" in u for u in calls))
    os.environ["WIT_SHARE"] = ""
    got, calls = await run(200, 200, 0.99)
    c("by default (no WIT_SHARE) Wit goes first — Groq is the fallback", "wit.ai" in calls[0], str(calls))

async def hindi():
    calls = []
    av.aiohttp.ClientSession = lambda **kw: Sess(200, 200, calls)
    real = av.edge_audio
    async def edge_ok(t, v=""): calls.append("edge"); return b"\x02" * 500
    async def edge_down(t, v=""): calls.append("edge"); return b""
    av.edge_audio = edge_ok
    # 2026-12-01: a Hinglish line is first rewritten in Hindi script, so Swara
    # pronounces it properly ("the pronounciation in hindi bot is not accurate").
    real_tr = av.to_devanagari
    heard = []
    async def tr(t): return "अरे यार क्या हुआ, आज देर क्यों"
    async def edge_hear(t, v=""): heard.append(t); calls.append("edge"); return b"\x02" * 500
    av.to_devanagari, av.edge_audio = tr, edge_hear
    await av.make_clip("arre yaar kya hua, aaj der kyun", rnd=lambda: 0.0)
    c("a Hinglish line goes to the Hindi voice (edge-tts), not Wit", calls == ["edge"], str(calls))
    c("…and Swara is given it in Hindi script", heard and heard[-1].startswith("अरे"), str(heard))
    av.to_devanagari, av.edge_audio = real_tr, edge_ok
    # CHANGED ON PURPOSE 2026-12-01: English lines go to edge-tts too (Neerja,
    # an Indian woman's English voice) - Wit.ai's voices are American/British.
    voices = []
    async def edge_rec(t, v=""): voices.append(v); calls.append("edge"); return b"\x02" * 500
    av.edge_audio = edge_rec
    calls.clear(); await av.make_clip("how was your day", rnd=lambda: 0.0)
    c("an English line gets the Indian English voice (Neerja), not Wit", calls == ["edge"] and voices[-1] == av.EDGE_VOICE_EN, str((calls, voices)))
    await av.make_clip("arre yaar kya hua", rnd=lambda: 0.0)
    c("a Hinglish line gets the Hindi voice (Swara)", voices[-1] == av.EDGE_VOICE_HI, str(voices))
    av.edge_audio = edge_down; calls.clear()
    got = await av.make_clip("तुम कैसे हो", rnd=lambda: 0.0)
    c("edge-tts down: a line still gets a voice (Wit/Groq)", "url" in got and any("wit.ai" in u for u in calls), str(calls))
    av.edge_audio = real

asyncio.run(main())
asyncio.run(hindi())
print(f"\n{fails} FAILED" if fails else "\nALL PASS"); sys.exit(1 if fails else 0)
