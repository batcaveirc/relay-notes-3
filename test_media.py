""".speak and .img for Andromeda (owner, 2026-12-01). Drives the real bridge
handler with the network calls faked: a clip and a picture are posted, the
refusals and limits answer, and a missing key says so instead of silence."""
import asyncio
import os
import sys
import threading
import time

os.environ.setdefault("LUNA_OWNERS_IRC", "Vikram")
import config
from utils import media
from utils import autovoice
from utils.irc_bridge import IRCBridge

fails = 0
def check(name, ok, detail=""):
    global fails
    fails += 0 if ok else 1
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}{'' if ok else ' — ' + str(detail)}")

loop = asyncio.new_event_loop()
threading.Thread(target=loop.run_forever, daemon=True).start()
b = IRCBridge.__new__(IRCBridge)
b.loop, b._nick = loop, "Cynthia"
b._nsfw = type("N", (), {"room_is_adult": lambda self, ch: False})()
room, notices, audio = [], [], []
b._queue = lambda ch, text, verb="PRIVMSG": room.append(text)
b._notice = lambda n, t: notices.append((n, t))
b._say_audio = lambda ch, text, clip: audio.append((text, clip))
b.get_channel_nicks = lambda ch="": {"@Vikram", "meera"}
p = config.PREFIX

async def fake_clip(text, rnd=None): return {"url": "https://k/voice.mp3", "size": 9, "type": "audio/mpeg"}
async def fake_img(prompt): return "https://t/img.jpg"
autovoice.make_clip, media.image = fake_clip, fake_img

check(f"{p}speak posts a playable clip", b.try_media_command("#batcave", "meera", f"{p}speak hello there") and (time.sleep(0.3) or True)
      and audio and audio[-1][0] == "meera: 🔊 https://k/voice.mp3" and audio[-1][1]["type"] == "audio/mpeg", audio)
check(f"{p}img posts the picture link, plain", b.try_media_command("#batcave", "meera", f"{p}img a red fox in snow") and (time.sleep(0.3) or True)
      and room and room[-1] == "meera: 🎨 https://t/img.jpg", room)
notices.clear()
b.try_media_command("#batcave", "meera", f"{p}img")
check("no description: usage, not silence", any("Usage" in t for _, t in notices), notices)
notices.clear(); room.clear()
b.try_media_command("#batcave", "meera", f"{p}img sexy schoolgirl")
check("sexual + minor is refused", any("minors" in t for _, t in notices) and not room, notices)
notices.clear()
b.try_media_command("#batcave", "meera", f"{p}img nude woman")
check("explicit outside an adult room is refused", any("adult room" in t for _, t in notices), notices)
for i in range(2):
    b.try_media_command("#batcave", "meera", f"{p}img cat {i}")
notices.clear(); time.sleep(0.3)
b.try_media_command("#batcave", "meera", f"{p}img one more cat")
check("a fourth picture in the hour hits the limit", any("for this hour" in t for _, t in notices), notices)
check(f"another bot's doubled prefix ({p}{p}img) is not ours", not b.try_media_command("#batcave", "x", f"{p}{p}img cat"))
check("ordinary chat is not a command", not b.try_media_command("#batcave", "x", "speak up guys"))

async def no_key(prompt): raise media.SetupError("pictures are not set up (CLOUDFLARE_API_TOKEN / CLOUDFLARE_ACCOUNT_ID missing)")
media.image = no_key
notices.clear()
b.try_media_command("#batcave", "Vikram", f"{p}img a lighthouse"); time.sleep(0.3)
# CHANGED ON PURPOSE 2026-12-01 (owner: "it shouldnt show what ai it uses"):
# the owner is told a key is missing, never which service or its raw error.
check("no key: the owner is told a key is missing, without naming the service",
      any("key is missing" in t for n, t in notices if n == "Vikram") and not any("CLOUDFLARE" in t.upper() for n, t in notices), notices)
async def nsfw(prompt): raise RuntimeError('Cloudflare HTTP 400 {"errors":[{"message":"AiError: AiError: Input prompt contains NSFW content."}]}')
media.image = nsfw
notices.clear()
b.try_media_command("#batcave", "Vikram", f"{p}img something"); time.sleep(0.3)
check("a refused picture says why in plain words, no service name, no JSON",
      any("too explicit" in t for n, t in notices) and not any(("cloudflare" in t.lower()) or ("{" in t) for n, t in notices), notices)
media.image = no_key
notices.clear()
b.try_media_command("#batcave", "meera", f"{p}speak x") ; b._media_limits = media.Limiter()
b.try_media_command("#batcave", "meera", f"{p}img a lighthouse"); time.sleep(0.3)
check("…and anyone else a plain line, no key names", any("not available" in t for n, t in notices if n == "meera")
      and not any("CLOUDFLARE" in t for n, t in notices if n == "meera"), notices)

print(f"\n{fails} FAILED" if fails else "\nALL PASS"); sys.exit(1 if fails else 0)
