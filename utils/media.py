""".img and .speak for Andromeda (owner, 2026-12-01: "i want .speak and .img
for andromeda"). Same rules as DarkClaw's ,img / ,speak (media.js):

- never anything sexual next to anything that says "minor";
- explicit pictures only in an adult room;
- per-person limits (3 pictures, 5 clips an hour) and 40 pictures a day for
  the room, because the free image quota is shared.

Pictures come from Cloudflare Workers AI (CLOUDFLARE_API_TOKEN +
CLOUDFLARE_ACCOUNT_ID); clips from utils.autovoice.make_clip (edge-tts for
Hindi, Wit.ai, then Groq). Pure apart from the network calls."""
import base64
import os
import re
import time

MINOR = re.compile(r"\b(child|children|kid|kids|minor|minors|underage|teen|teens|teenage|schoolgirl|schoolboy|"
                   r"loli|shota|preteen|toddler|baby|babies|1[0-7]\s?(yo|y/o|years?\s?old))\b", re.I)
SEXUAL = re.compile(r"\b(nude|naked|nsfw|sex|sexy|porn|explicit|topless|lingerie|bikini|erotic|boobs?|breasts?|"
                    r"nipples?|genital|penis|vagina|aroused|horny|seductive|strip(ping)?)\b", re.I)
IMG_MODEL = os.getenv("CF_IMAGE_MODEL") or "@cf/black-forest-labs/flux-1-schnell"
HOUR = 3600


class SetupError(RuntimeError):
    """The feature has no key yet — the owner is told which; others are not."""


def refuse(prompt: str, adult_room: bool) -> str:
    """Why this prompt is refused, or '' if it may go ahead."""
    p = str(prompt or "")
    if MINOR.search(p) and SEXUAL.search(p):
        return "never anything sexual involving minors."
    if not adult_room and SEXUAL.search(p):
        return "explicit pictures only in an adult room."
    return ""


class Limiter:
    def __init__(self, now=time.time):
        self.now, self.per, self.day = now, {}, []

    def ok(self, kind: str, nick: str, per_hour: int, per_day: int = 0) -> str:
        t = self.now()
        k = f"{kind}|{nick.lower()}"
        mine = [x for x in self.per.get(k, []) if t - x < HOUR]
        if len(mine) >= per_hour:
            return f"that's your {per_hour} for this hour — try again later"
        if per_day:
            self.day = [x for x in self.day if t - x < 24 * HOUR]
            if len(self.day) >= per_day:
                return "the room has used today's free pictures — back tomorrow"
            self.day.append(t)
        mine.append(t)
        self.per[k] = mine
        return ""


async def image(prompt: str) -> str:
    """Draw it, upload it, return the link. Raises SetupError / RuntimeError with the reason."""
    import aiohttp
    from utils.autovoice import upload_clip
    acct, token = os.getenv("CLOUDFLARE_ACCOUNT_ID", "").strip(), os.getenv("CLOUDFLARE_API_TOKEN", "").strip()
    if not acct or not token:
        raise SetupError("pictures are not set up (CLOUDFLARE_API_TOKEN / CLOUDFLARE_ACCOUNT_ID missing)")
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=90)) as s:
        async with s.post(f"https://api.cloudflare.com/client/v4/accounts/{acct}/ai/run/{IMG_MODEL}",
                          headers={"Authorization": f"Bearer {token}"},
                          json={"prompt": str(prompt)[:900], "steps": 6}) as r:
            if r.status != 200:
                raise RuntimeError(f"Cloudflare HTTP {r.status} {(await r.text())[:120]}")
            j = await r.json(content_type=None)
        b64 = ((j or {}).get("result") or {}).get("image") or (j or {}).get("image")
        if not b64:
            raise RuntimeError("Cloudflare returned no image")
        clip = await upload_clip(s, base64.b64decode(b64), "img.jpg", "image/jpeg")
        return clip["url"]


def fail_line(e: Exception, is_img: bool, owner: bool) -> str:
    """A plain reason for a failed .img / .speak — never the service or its raw error."""
    m = str(e or "")
    what = "picture" if is_img else "voice clip"
    if re.search(r"nsfw|explicit|unsafe|safety|policy|flagged", m, re.I):
        return f"That {what} got blocked as too explicit — try wording it differently."
    if isinstance(e, SetupError):
        return (f"{'Pictures' if is_img else 'Voice'} are not set up yet — a key is missing (details in the run log)."
                if owner else "That is not available right now.")
    if re.search(r"\b(402|429)\b|quota|rate.?limit|credit|balance|too many", m, re.I):
        return f"Out of free {what}s for now — try again later."
    return f"The {what} did not come out — try again in a minute."
