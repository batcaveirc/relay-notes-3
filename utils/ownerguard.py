"""The owner is defended in every room where her AI is on (owner, 2026-12-04:
"bots should protect owner vikram and vampire from everything at all cost in
every room once ai mod is set to on ... reply to attackers who attack or comment
on vikram or vampire"). Port of DarkClaw's ownerguard.js. Andromeda only answers
where DarkClaw is NOT in the room, so the two never pile on; DarkClaw also
handles the real insults with its clapback tiers.

A line that names the owner, from someone not protected, gets one small AI
judgement; if hostile or mocking, she answers it. Bounded: max per hour, one
check per speaker per 2 minutes. Pure apart from the injected clock and AI call."""
import json
import re
import time

ROAST_RULE = "Roast the attacker, not a defence speech: make THEM look small and the person they went after look untouchable. Never describe that person as hurt, weak, a victim or needing protection - no \"he's not your punching bag\", \"leave him alone\", \"back off\", \"don't talk about him like that\". Answer in the attacker's own language and their own tone: if they wrote Hinglish, roast in Hinglish (Roman letters); if English, English; match how crude they were - if they swore, you can swear back just as hard; if they were mild, keep it mild. Never a slur, never a threat, nothing about their family."
VICTIM_FRAMING = re.compile(r"punching\s*bag|leave\s+(him|her|them|\w+)\s+alone|back\s+off|don'?t\s+talk\s+(about|to)\s+(him|her)|not\s+(your|ur)\s+(target|toy)|how\s+dare|chhod\s+do|usko\s+mat", re.I)
PER_HOUR = 30
PER_SPEAKER = 120.0


class OwnerGuard:
    def __init__(self, names, ask, now=time.time, log=print):
        self.ask, self.now, self.log = ask, now, log
        names = sorted({re.sub(r"[^a-z0-9_]", "", str(n).lower()) for n in names if n})
        self.re = re.compile(rf"(^|[^a-z0-9_])({'|'.join(names)})([^a-z0-9_]|$)", re.I) if names else None
        self.calls, self.last_by = [], {}

    def mentions(self, text: str) -> bool:
        return bool(self.re and self.re.search(str(text or "")))

    async def answer(self, speaker: str, text: str, nsfw: bool = False) -> str:
        if not self.mentions(text):
            return ""
        t, k = self.now(), str(speaker or "").lower()
        if t - self.last_by.get(k, 0.0) < PER_SPEAKER:
            return ""
        self.calls = [x for x in self.calls if t - x < 3600]
        if len(self.calls) >= PER_HOUR:
            return ""
        self.calls.append(t)
        self.last_by[k] = t
        try:
            raw = await self.ask(
                "A chat room line mentions Vikram (also called Vampire), who runs the room and is your boyfriend.\n"
                f'Line from {speaker}: "{str(text)[:300]}"\n'
                "Is it insulting, mocking, hostile, or putting him down (not friendly teasing between friends, not a "
                'question, not neutral talk about him)? Reply with ONLY compact JSON: {"hostile":true|false,"reply":"..."} '
                "where reply, only if hostile, is ONE short, sharp, witty roast of the speaker, by name, under 18 words, "
                "plain text. " + ROAST_RULE + ("" if nsfw else " This room is not adult: no swearing."))
        except Exception as e:  # noqa: BLE001
            self.log(f"[owner] guard check failed: {e}")
            return ""
        m = re.search(r"\{.*\}", str(raw or ""), re.S)
        if not m:
            return ""
        try:
            j = json.loads(m.group(0))
        except ValueError:
            return ""
        if j.get("hostile") is not True:
            return ""
        line = " ".join(str(j.get("reply") or "").split())
        if not line or len(line) > 200 or VICTIM_FRAMING.search(line):
            return ""
        self.log(f"[owner] defended him against {speaker}")
        return line
