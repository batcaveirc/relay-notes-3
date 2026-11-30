"""The owner's song (utils/serenade.py): found in Discord, owner-only, rare."""
import asyncio
import datetime as dt
from types import SimpleNamespace as NS

import config
from utils import serenade as sm

fails = 0
def check(name, ok, detail=""):
    global fails
    fails += 0 if ok else 1
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}{'' if ok else ' — ' + str(detail)}")

def att(name="Untitled.mp3", ct="audio/mpeg", size=164434, data=b"ID3song"):
    async def read():
        return data
    return NS(filename=name, content_type=ct, size=size, read=read)

def msg(author_id=1, name="owner", bot=False, content="serenade", atts=None, when=0, ch="bot-logs"):
    return NS(author=NS(id=author_id, name=name, bot=bot), content=content,
              attachments=[att()] if atts is None else atts,
              created_at=dt.datetime(2026, 11, 30, tzinfo=dt.timezone.utc) + dt.timedelta(minutes=when),
              channel=NS(name=ch))

ids, names = {1}, {"k1ngofgoodtimes"}
check("owner + 'serenade' + mp3 is the track", sm.is_track_message(msg(), ids, names))
check("owner by username also counts", sm.is_track_message(msg(author_id=9, name="K1ngOfGoodTimes"), ids, names))
check("a stranger posting an mp3 is ignored", not sm.is_track_message(msg(author_id=7, name="rando"), ids, names))
check("no 'serenade' word -> ignored", not sm.is_track_message(msg(content="lol"), ids, names))
check("no audio attachment -> ignored", not sm.is_track_message(msg(atts=[att("pic.jpg", "image/jpeg")]), ids, names))
check("a bot's message is ignored", not sm.is_track_message(msg(bot=True), ids, names))

# load(): newest owner track across channels, bytes kept in memory
class Hist:
    def __init__(self, ms): self.ms = ms
    def __aiter__(self):
        async def gen():
            for m in self.ms:
                yield m
        return gen()
def chan(name, ms):
    return NS(name=name, history=lambda limit=150: Hist(ms))
old = msg(when=0); new = msg(when=5, atts=[att(data=b"NEWER")], ch="general")
guild = NS(text_channels=[chan("bot-logs", [old]), chan("general", [new])])
bot = NS(get_guild=lambda i: guild, guilds=[guild])
config.OWNER_IDS = {1}
config.DISCORD_GUILD_ID = 123
s = sm.Serenade(rnd=lambda: 0.0)
asyncio.run(s.load(bot))
check("the newest owner recording is loaded", s.data == b"NEWER", s.data)
check("ready on a lucky turn", s.ready())
s.sent = True
check("at most once per run", not s.ready())
s2 = sm.Serenade(rnd=lambda: 0.9); s2.data = b"x"
check("most turns stay normal voice (chance)", not s2.ready())
empty = sm.Serenade(); asyncio.run(empty.load(NS(get_guild=lambda i: NS(text_channels=[]), guilds=[])))
check("nothing posted yet -> no song, retries later", empty.data is None and not empty.want_load())
check("a line names the person", "megha" in sm.Serenade(rnd=lambda: 0.3).line("megha"))

# The bridge plays the song instead of a spoken line when ready.
src = open("utils/irc_bridge.py").read()
check("bridge uses the song path", "sere.ready()" in src and "post_bytes(sere.data" in src and "sere.sent = True" in src)

print("ALL PASS" if not fails else f"{fails} FAILED")
raise SystemExit(1 if fails else 0)
