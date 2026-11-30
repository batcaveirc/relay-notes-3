"""The owner's own song, played at someone now and then while flirting
(owner 2026-11-30: "use this .mp3 to flirt with someone as it has my own
singing recording ... 'ab yahan se kahan jaye hum, teri bahon mein marr jae
hum' use it in a funny sense when flirting", and "whenever it wants to").

The recording is NOT in this (public) repository. The owner posts it in any
Discord channel Andromeda can read, as an mp3 attachment on a message that
contains the word "serenade". She finds the newest such message from an owner,
keeps the bytes in memory, and posts the song through the same voice path as
auto voice: the room's file service plus the web chat's audio tag, so it
plays in place.

Rate: at most once per run (runs restart every few hours), and only on about
one auto-voice turn in four, so it stays a surprise instead of a jingle.
"""
from __future__ import annotations

import os
import random
import time

import config

LINES = (
    "🎤 {n}, ek gaana sirf tumhare liye 😏🎶",
    "{n}, someone in this room recorded this for you. I am just the delivery girl 🙈🎶",
    "Breaking news: live performance for {n} 🎶 — ear protection not included 😂",
    "{n}, baat bahon mein marne tak pahunch gayi hai… pehle sun lo 😂🎶",
    "Mic check… {n}, this one's for you 🎤😌 (no refunds)",
    "{n}, warning: dangerously romantic content ahead 🚨🎶",
)

MAX_BYTES = 5 * 1024 * 1024


def _owner_names() -> set[str]:
    return {n.strip().lower() for n in os.getenv("OWNER_DISCORD_NAMES", "").split(",") if n.strip()}


def is_track_message(msg, owner_ids=None, owner_names=None) -> bool:
    """An owner's message saying "serenade" with an audio attachment."""
    ids = config.OWNER_IDS if owner_ids is None else owner_ids
    names = _owner_names() if owner_names is None else owner_names
    a = getattr(msg, "author", None)
    if a is None or getattr(a, "bot", False):
        return False
    if a.id not in ids and str(getattr(a, "name", "")).lower() not in names:
        return False
    if "serenade" not in str(getattr(msg, "content", "")).lower():
        return False
    return any(_is_audio(x) for x in getattr(msg, "attachments", []) or [])


def _is_audio(att) -> bool:
    ct = str(getattr(att, "content_type", "") or "")
    return (ct.startswith("audio/") or str(att.filename).lower().endswith(".mp3")) and att.size <= MAX_BYTES


class Serenade:
    def __init__(self, now=time.time, rnd=random.random):
        self.now, self.rnd = now, rnd
        self.data: bytes | None = None
        self.name = "song.mp3"
        self.type = "audio/mpeg"
        self.tried_at = 0.0
        self.loading = False
        self.sent = False
        self.chance = float(os.getenv("SERENADE_CHANCE") or 0.25)
        self.enabled = os.getenv("SERENADE", "on").strip().lower() not in ("off", "0", "no", "false")
        self.missing_logged = False

    def want_load(self) -> bool:
        return (self.enabled and self.data is None and not self.loading
                and self.now() - self.tried_at > 30 * 60)

    def ready(self) -> bool:
        """Play the song this turn instead of a spoken line?"""
        return self.enabled and self.data is not None and not self.sent and self.rnd() < self.chance

    def line(self, nick: str) -> str:
        return LINES[int(self.rnd() * len(LINES)) % len(LINES)].replace("{n}", nick)

    async def load(self, bot) -> None:
        """Newest owner "serenade" message with audio, across the server's channels."""
        self.loading, self.tried_at = True, self.now()
        try:
            guild = bot.get_guild(config.DISCORD_GUILD_ID) if config.DISCORD_GUILD_ID else None
            guilds = [guild] if guild else list(getattr(bot, "guilds", []))
            prefer = {config.ALERT_CHANNEL.lower(), (config.LUNA_ADMIN_CHANNEL or "").lower()}
            best = None
            for g in guilds:
                chans = sorted(g.text_channels, key=lambda c: c.name.lower() not in prefer)[:40]
                for ch in chans:
                    try:
                        async for m in ch.history(limit=150):
                            if is_track_message(m) and (best is None or m.created_at > best.created_at):
                                best = m
                                break
                    except Exception:  # noqa: BLE001 — no read access to that channel
                        continue
            if best is None:
                if not self.missing_logged:
                    self.missing_logged = True
                    print("[serenade] no recording yet: post the mp3 in Discord with the word 'serenade'", flush=True)
                return
            att = next(x for x in best.attachments if _is_audio(x))
            self.data = await att.read()
            self.name = att.filename if att.filename.lower().endswith(".mp3") else "song.mp3"
            self.type = "audio/mpeg" if self.name.endswith(".mp3") else (att.content_type or "audio/mpeg")
            print(f"[serenade] recording loaded from #{best.channel.name} ({len(self.data)} bytes)", flush=True)
        except Exception as e:  # noqa: BLE001
            print(f"[serenade] load failed: {e}", flush=True)
        finally:
            self.loading = False
