"""Auto voice (owner, 2026-11-29: "make sure the bots also send auto speech to
people in room to be funny and witty").

Now and then, while people talk, one short witty line aimed at one of them
goes out as a VOICE CLIP: Groq speech -> a temporary file host -> the link.
Same rules as DarkClaw's autovoice.js, so the two never pile on:

  - at most one per AUTOVOICE_GAP_MIN (default 90) minutes, AUTOVOICE_PER_DAY (5)
  - only when 2+ people spoke in the last 10 minutes
  - never right after one of our bots spoke, nor within 20 min of a clip by the
    other bot; never twice at one person in a row
  - never at a minor-looking nick, an owner, or a bot
"""
from __future__ import annotations

import os
import random
import re
import time

import aiohttp

MIN = 60.0
VOICE_MODEL = os.getenv("GROQ_TTS_MODEL", "canopylabs/orpheus-v1-english")
VOICE = os.getenv("GROQ_TTS_VOICE", "autumn")

# Her own clips are SPOKEN in Hindi (owner, 2026-12-04: "the hindi bot is still
# sending english voices on its own sometimes ... it is hindi speaking bot").
# Typing stays English; nobody reads a clip, they hear it.
CANNED_HI = (
    "{n}, तुम ऐसे बात करते हो जैसे कभी कोई बहस हारी ही नहीं। बड़ा शक होता है।",
    "अच्छा {n}, ये तो बड़ा smooth था। किसने सिखाया?",
    "{n}, ज़रा फिर से बोलो, आराम से, मुझे बाद में quote करना है।",
    "{n}, तुम मुसीबत हो। मज़ेदार वाली। शायद।",
    "सब सुनो, आज रात की main character {n} है।",
    "सच बताओ {n}, ये लाइन पहले से सोच के आए थे ना?",
    "{n} के आने से room थोड़ा मज़ेदार हो गया। बस थोड़ा सा।",
)

CANNED = (
    "{n}, you talk like someone who has never lost an argument. Suspicious.",
    "Okay {n}, that was smooth. Who taught you that?",
    "{n}, say that again but slower, I want to quote you later.",
    "{n}, you are trouble. The fun kind. Probably.",
    "Attention everyone, {n} is officially the main character tonight.",
    "{n}, be honest, you rehearsed that before typing it.",
    "{n}, the room got more interesting when you showed up. Slightly.",
)


class AutoVoice:
    def __init__(self, now=time.time, rnd=random.random):
        self.now, self.rnd = now, rnd
        self.gap = float(os.getenv("AUTOVOICE_GAP_MIN") or 120) * MIN   # 2026-12-05: was 90
        self.per_day = int(os.getenv("AUTOVOICE_PER_DAY") or 4)          # 2026-12-05: was 5
        self.enabled = os.getenv("AUTOVOICE", "on").strip().lower() not in ("off", "0", "no", "false")
        self.lines: list[tuple[float, str, str, bool]] = []
        self.sent: list[float] = []
        self.last_target = ""
        self.busy = False
        self.failed_logged = False

    def note(self, nick: str, msg: str, ours: bool = False) -> None:
        self.lines.append((self.now(), nick, str(msg or ""), ours))
        del self.lines[:-80]

    def pick(self, skip) -> dict | None:
        t = self.now()
        if not self.enabled or self.busy:
            return None
        self.sent = [x for x in self.sent if t - x < 24 * 60 * MIN]
        if len(self.sent) >= self.per_day or (self.sent and t - self.sent[-1] < self.gap):
            return None
        recent = [e for e in self.lines if t - e[0] <= 10 * MIN]
        if any(e[3] and t - e[0] < 60 for e in recent):
            return None
        if any(e[3] and "🔊" in e[2] and t - e[0] < 20 * MIN for e in recent):
            return None
        people = list(dict.fromkeys(e[1] for e in recent if not e[3]))
        if len(people) < 2:
            return None
        pool = [n for n in people if not skip(n) and n.lower() != self.last_target]
        if not pool:
            return None
        nick = pool[int(self.rnd() * len(pool)) % len(pool)]
        said = next((e[2] for e in reversed(recent) if e[1] == nick), "")
        return {"nick": nick, "said": said[:160]}

    def sent_to(self, nick: str) -> None:
        self.sent.append(self.now())
        self.last_target = str(nick).lower()

    def canned(self, nick: str) -> str:
        return CANNED[int(self.rnd() * len(CANNED)) % len(CANNED)].replace("{n}", nick)

    def canned_hindi(self, nick: str) -> str:
        return CANNED_HI[int(self.rnd() * len(CANNED_HI)) % len(CANNED_HI)].replace("{n}", nick)

    @staticmethod
    def prompt(nick: str, said: str) -> str:
        return (f"Say ONE short, witty, playful line (max 18 words) out loud to {nick} in a chat room"
                + (f', reacting to what they just said: "{said}"' if said else "")
                + ". Teasing and warm, never mean, nothing sexual. Use their name. "
                  "Plain words only, no emoji, no quotes. In English only, even if they wrote Hinglish.")


async def _upload(session: aiohttp.ClientSession, data: bytes, name: str) -> str:
    """Temporary hosts in order; one refusing GitHub's servers must not kill it.
    litterbox/catbox first: they serve the file inline so audio plays in the
    browser; tmpfiles' /dl/ link downloads instead."""
    errs = []
    for url, extra in (("https://litterbox.catbox.moe/resources/internals/api.php", {"time": "72h"}),
                       ("https://catbox.moe/user/api.php", {})):
        try:
            form = aiohttp.FormData()
            form.add_field("reqtype", "fileupload")
            for k, v in extra.items():
                form.add_field(k, v)
            form.add_field("fileToUpload", data, filename=name)
            async with session.post(url, data=form) as r:
                text = (await r.text()).strip()
                if r.status == 200 and text.startswith("https://"):
                    return text
                errs.append(f"{url.split('/')[2]} HTTP {r.status}")
        except Exception as e:  # noqa: BLE001
            errs.append(f"{url.split('/')[2]} {e}")
    try:
        form = aiohttp.FormData()
        form.add_field("file", data, filename=name)
        async with session.post("https://tmpfiles.org/api/v1/upload", data=form) as r:
            j = await r.json(content_type=None) if r.status == 200 else {}
            u = (j.get("data") or {}).get("url", "")
            if u:
                return u.replace("://tmpfiles.org/", "://tmpfiles.org/dl/")
            errs.append(f"tmpfiles HTTP {r.status}")
    except Exception as e:  # noqa: BLE001
        errs.append(f"tmpfiles {e}")
    raise RuntimeError("every upload host refused — " + "; ".join(errs))


# Wit.ai (Meta) speech, tried first when WIT_TOKEN is set (owner, 2026-12-01).
# English voices only; it answers in MP3 directly. A different voice from
# DarkClaw's so the two bots do not sound like one person.
WIT_VOICE = os.getenv("WIT_VOICE") or "wit$Remi"


def wit_extras() -> dict:
    """Wit's own controls from repo variables: WIT_STYLE (default, soft, formal,
    fast, projected), WIT_SPEED and WIT_PITCH (Wit's scale, 100 = normal)."""
    x = {}
    if os.getenv("WIT_STYLE"):
        x["style"] = os.getenv("WIT_STYLE")
    for k, env in (("speed", "WIT_SPEED"), ("pitch", "WIT_PITCH")):
        try:
            if os.getenv(env):
                x[k] = int(float(os.getenv(env)))
        except ValueError:
            print(f"[voice] {env} is not a number — ignored", flush=True)
    return x


async def wit_audio(s: aiohttp.ClientSession, text: str) -> bytes:
    """MP3 bytes from Wit.ai, or b"" (with the reason printed) so Groq answers."""
    token = os.getenv("WIT_TOKEN", "").strip()
    if not token:
        return b""
    try:
        async with s.post("https://api.wit.ai/synthesize?v=20240304",
                          headers={"Authorization": f"Bearer {token}", "Accept": "audio/mpeg"},
                          json={"q": text[:280], "voice": WIT_VOICE, **wit_extras()}) as r:
            if r.status != 200:
                print(f"[voice] Wit.ai refused (HTTP {r.status} {(await r.text())[:90]})", flush=True)
                return b""
            data = await r.read()
    except Exception as e:  # noqa: BLE001
        print(f"[voice] Wit.ai failed ({e})", flush=True)
        return b""
    if len(data) < 100:
        print("[voice] Wit.ai returned no audio", flush=True)
        return b""
    return data


# Hindi and Hinglish (owner, 2026-12-01): Wit.ai has no Hindi voice on any of
# our apps (checked with both tokens), so these lines go to edge-tts — the Edge
# browser's read-aloud voices, no key. Unofficial, so it is never the only
# voice: Wit and Groq stay behind it.
EDGE_VOICE_HI = os.getenv("EDGE_VOICE_HI") or "hi-IN-SwaraNeural"
# Her ENGLISH lines too (owner, 2026-12-01: "the indian bot sent voice of english
# woman which is not accurate for her"). Wit.ai only has US/CA/GB voices; Neerja
# is an Indian woman speaking English, and was proven on a GitHub runner.
EDGE_VOICE_EN = os.getenv("EDGE_VOICE_EN") or "en-IN-NeerjaNeural"
_edge_warned = False


async def edge_audio(text: str, voice: str = "") -> bytes:
    """MP3 bytes from edge-tts, or b"" (reason printed once) so the next voice answers."""
    global _edge_warned
    try:
        import edge_tts
    except ImportError:
        if not _edge_warned:
            _edge_warned = True
            print("[voice] edge-tts is not installed — Hindi lines use the English voices", flush=True)
        return b""
    try:
        data = b""
        async for chunk in edge_tts.Communicate(text[:280], voice or EDGE_VOICE_HI).stream():
            if chunk.get("type") == "audio":
                data += chunk["data"]
    except Exception as e:  # noqa: BLE001
        print(f"[voice] edge-tts failed ({str(e)[:90]})", flush=True)
        return b""
    if len(data) < 100:
        print("[voice] edge-tts returned no audio", flush=True)
        return b""
    return data


# Tried in order until one answers (the first choice returned 404 on this account).
TRANSLIT_MODELS = [m for m in [os.getenv("TRANSLIT_MODEL"), "llama-3.3-70b-versatile", "openai/gpt-oss-20b",
                                "openai/gpt-oss-120b"] if m]


async def to_devanagari(text: str) -> str:
    """Hinglish in English letters -> Hindi script, so Swara pronounces it
    (owner, 2026-12-01: "the pronounciation in hindi bot is not accurately
    coming out"). A Hindi voice reading "kya hua" guesses at English letters;
    reading "क्या हुआ" it says it properly. English words stay as they are.
    One small, fast call; on any failure the original text is read."""
    if re.search(r"[\u0900-\u097F]", text):
        return text
    key = (os.getenv("GROQ_API_KEY") or "").strip()
    if not key:
        return text
    msgs = None
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as s:
          for model in TRANSLIT_MODELS:
            body = {"model": model, "temperature": 0, "max_tokens": 200, "messages": msgs or []}
            if "gpt-oss" in model:
                body.update(max_tokens=500, reasoning_effort="low")
            msgs = body["messages"] = msgs or [
                                        {"role": "system", "content":
                                         "Rewrite the user's Hinglish (Hindi typed in English letters) in Devanagari "
                                         "script, word for word, so a Hindi voice can read it. Keep English words, "
                                         "names and emoji exactly as they are. Do not translate, add or remove "
                                         "anything. Output only the rewritten line."},
                                        {"role": "user", "content": text[:280]}]
            async with s.post("https://api.groq.com/openai/v1/chat/completions",
                              headers={"Authorization": f"Bearer {key}"}, json=body) as r:
                if r.status != 200:
                    print(f"[voice] Hindi-script rewrite: {model} said HTTP {r.status}", flush=True)
                    continue
                j = await r.json(content_type=None)
            out = " ".join(str(((j.get("choices") or [{}])[0].get("message") or {}).get("content") or "").split())
            # Sanity: it must actually be Hindi script and about the same length.
            if re.search(r"[\u0900-\u097F]", out) and 0.4 * len(text) <= len(out) <= 2.5 * len(text):
                return out
        print("[voice] Hindi-script rewrite: no model gave a usable answer — reading it as typed", flush=True)
        return text
    except Exception as e:  # noqa: BLE001
        print(f"[voice] Hindi-script rewrite failed ({str(e)[:80]}) — reading it as typed", flush=True)
        return text


async def to_hindi_speech(text: str) -> str:
    """Her own clip line, said in natural spoken Hindi (Devanagari) for Swara.
    '' if it could not be done — the caller then uses a ready-made Hindi line."""
    if re.search(r"[\u0900-\u097F]", text):
        return text
    key = (os.getenv("GROQ_API_KEY") or "").strip()
    if not key:
        return ""
    msgs = [{"role": "system", "content":
             "Say the user's line the way a young woman from Delhi would SAY it out loud in casual spoken "
             "Hindi, written in Devanagari script. Keep names exactly as they are, keep it short and playful, "
             "same meaning. Common English words people use in Hindi (like 'smooth', 'room', 'vibe') may stay "
             "English. Output only the line."},
            {"role": "user", "content": text[:280]}]
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as s:
            for model in TRANSLIT_MODELS:
                body = {"model": model, "temperature": 0.3, "max_tokens": 200, "messages": msgs}
                if "gpt-oss" in model:
                    body.update(max_tokens=500, reasoning_effort="low")
                async with s.post("https://api.groq.com/openai/v1/chat/completions",
                                  headers={"Authorization": f"Bearer {key}"}, json=body) as r:
                    if r.status != 200:
                        continue
                    j = await r.json(content_type=None)
                out = " ".join(str(((j.get("choices") or [{}])[0].get("message") or {}).get("content") or "").split())
                out = re.sub(r'["“”]', "", out)
                if re.search(r"[\u0900-\u097F]", out) and len(out) <= 220:
                    return out
    except Exception as e:  # noqa: BLE001
        print(f"[voice] Hindi line failed ({str(e)[:80]})", flush=True)
    return ""


async def make_clip(text: str, rnd=None) -> dict:
    """edge-tts first (an Indian woman's voice: Swara for Hindi, Neerja for
    English); Wit.ai, then Groq, cover a failure."""
    from utils.lang import is_hindi
    # Always an Indian woman's voice first: Swara for Hindi/Hinglish, Neerja for
    # English. Wit.ai and Groq (American voices) only if edge-tts is down.
    hindi = is_hindi(text)
    spoken = await to_devanagari(text) if hindi else text
    data = await edge_audio(spoken, EDGE_VOICE_HI if hindi else EDGE_VOICE_EN)
    if data:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60)) as s:
            return await upload_clip(s, data, "voice.mp3", "audio/mpeg")
    return await _english_clip(text, rnd)


async def _english_clip(text: str, rnd=None) -> dict:
    """Speech for `text`, uploaded; returns {url, size, type}. Wit.ai and Groq are
    tried first and Groq covers a failure (WIT_SHARE mixes them at random)."""
    import random
    # Wit first, Groq the fallback (owner, 2026-12-01, after first asking for a
    # random mix). WIT_SHARE < 1 brings the mix back; an unset variable is "".
    share = (os.getenv("WIT_SHARE") or "").strip()
    wit_first = (rnd or random.random)() < (float(share) if share else 1.0)
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60)) as s:
        if wit_first:
            wit = await wit_audio(s, text)
            if wit:
                return await upload_clip(s, wit, "voice.mp3", "audio/mpeg")
            return await _groq_clip(s, text)
        try:
            return await _groq_clip(s, text)
        except Exception as e:  # noqa: BLE001
            wit = await wit_audio(s, text)
            if not wit:
                raise
            print(f"[voice] Groq failed ({str(e)[:80]}) — Wit.ai answered", flush=True)
            return await upload_clip(s, wit, "voice.mp3", "audio/mpeg")


async def _groq_clip(s: aiohttp.ClientSession, text: str) -> dict:
    """Groq Orpheus speech, converted to MP3 and uploaded. Raises with the reason."""
    # Every key we hold: voice needs the Orpheus terms accepted by the org that
    # OWNS the key, and keys can come from different Groq accounts.
    keys = list(dict.fromkeys(k.strip() for k in (os.getenv("GROQ_API_KEY", ""), os.getenv("GROQ_API_KEY_2", ""),
                                                   os.getenv("GROQ_API_KEY1", "")) if k and k.strip()))
    if not keys:
        raise RuntimeError("no WIT_TOKEN or GROQ_API_KEY")
    data, errs = b"", []
    for i, key in enumerate(keys, 1):
        async with s.post("https://api.groq.com/openai/v1/audio/speech",
                          headers={"Authorization": f"Bearer {key}"},
                          json={"model": VOICE_MODEL, "voice": VOICE, "input": text[:200],
                                "response_format": "wav"}) as r:
            if r.status == 200:
                data = await r.read()
                break
            errs.append(f"key {i}: HTTP {r.status} {(await r.text())[:90]}")
    if not data:
        raise RuntimeError("Groq voice refused on every key — " + " | ".join(errs))
    if len(data) < 100:
        raise RuntimeError("Groq returned no audio")
    # Owner 2026-11-30: a .wav link only offers a download; .mp3 plays.
    # Orpheus only speaks WAV, so convert; post the wav only if that fails.
    name, typ = "voice.wav", "audio/wav"
    try:
        data, name, typ = await to_mp3(data), "voice.mp3", "audio/mpeg"
    except Mp3Error as e:
        print(f"[voice] mp3 conversion failed, posting wav: {e}", flush=True)
    return await upload_clip(s, data, name, typ)


async def upload_clip(s: aiohttp.ClientSession, data: bytes, name: str, typ: str) -> dict:
    """The room's own file service first: with the audio tag the web chat shows
    a player for it, the way it does for its own uploads. Public hosts after."""
    try:
        url = await kiwi_upload(s, data, name, typ)
    except Exception as e:  # noqa: BLE001
        print(f"[voice] room file service refused, using a public host: {e}", flush=True)
        url = await _upload(s, data, name)
    return {"url": url, "size": len(data), "type": typ}


async def post_bytes(data: bytes, name: str, typ: str) -> dict:
    """Upload ready-made audio (the owner's song) the same way as a clip."""
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60)) as s:
        return await upload_clip(s, data, name, typ)


KIWI_FILES = os.getenv("KIWI_FILES_URL", "https://kiwiirc.hybridirc.com/files/")


async def kiwi_upload(session: aiohttp.ClientSession, data: bytes, name: str, typ: str) -> str:
    """tus upload to the web chat's file service (no login); returns the link."""
    import base64
    from urllib.parse import quote, urljoin
    b64 = lambda v: base64.b64encode(v.encode()).decode()  # noqa: E731
    async with session.post(KIWI_FILES, headers={
            "Tus-Resumable": "1.0.0", "Upload-Length": str(len(data)),
            "Upload-Metadata": f"filename {b64(name)},filetype {b64(typ)}"}) as r:
        loc = r.headers.get("Location", "")
        if r.status != 201 or not loc:
            raise RuntimeError(f"kiwi files HTTP {r.status}")
    url = urljoin(KIWI_FILES, loc)
    async with session.patch(url, data=data, headers={
            "Tus-Resumable": "1.0.0", "Upload-Offset": "0",
            "Content-Type": "application/offset+octet-stream"}) as r:
        if r.status != 204:
            raise RuntimeError(f"kiwi files PATCH HTTP {r.status}")
    return f"{url}/{quote(name)}"


class Mp3Error(RuntimeError):
    pass


async def to_mp3(wav: bytes) -> bytes:
    """WAV bytes -> MP3 bytes through ffmpeg (on every GitHub runner)."""
    import asyncio
    try:
        p = await asyncio.create_subprocess_exec(
            os.getenv("FFMPEG_PATH", "ffmpeg"), "-hide_banner", "-loglevel", "error", "-i", "pipe:0",
            "-f", "mp3", "-b:a", "96k", "pipe:1",
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    except OSError as e:
        raise Mp3Error(str(e)) from e
    out, err = await p.communicate(wav)
    if p.returncode != 0 or len(out) < 100:
        raise Mp3Error(f"ffmpeg exit {p.returncode} {err.decode(errors='replace')[:80]}")
    return out


def tidy(line: str, nick: str) -> str:
    """The model's line, or '' if it is unusable for speech."""
    line = re.sub(r'["“”]', "", str(line or "")).strip()
    if not line or len(line) > 160 or nick.lower() not in line.lower():
        return ""
    return line
