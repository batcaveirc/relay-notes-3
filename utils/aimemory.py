"""She decides for herself what is worth remembering about people (owner,
2026-12-22: "let them have auto ,memory for things that it thinks are important
on its own ... they know everyone"). Port of DarkClaw's aimemory.js.

Every so often the room's recent lines go to the AI: what would a friend who was
here remember about the people who said these things? Each "nick | fact" answer
is checked before it is kept — the nick must have spoken in those lines, the
fact passes the sensitive-topic filter (autofacts) plus age/socials, and it is
short and new. Pure apart from the injected ask()."""
from __future__ import annotations

import re
import time

from utils.autofacts import _SENSITIVE

SYSTEM = ("You keep the memory of a friendly regular in an IRC chat room. From the lines below, "
          "pick AT MOST 4 things worth remembering about the people who SAID them - what a good friend "
          "would bring up next time: what they do, where they are from, what they are into, plans coming "
          "up (exam friday, trip to goa), a running joke, how they like to be talked to, who they are "
          "close to in the room. ONLY what a person said about THEMSELVES or clearly showed. NEVER: "
          "anything sexual or about bodies, age, health, religion, caste, money, relationships or "
          "marriage, phone numbers, socials, anything about minors, insults. "
          "Output one per line, exactly: nick | fact   (fact under 12 words, third person, no nick in "
          "it). If nothing is worth keeping, output NONE.")

_SOCIALS = re.compile(r"\b(insta|instagram|snap|snapchat|telegram|tg|whatsapp|wa|number|phone|\d{6,})\b", re.I)
_AGE = re.compile(r"\b\d{1,2}\s*(,|/|yo|yrs?|years?)|\b(male|female|asl|years? old|[mf]\d{2})\b", re.I)
_LINE = re.compile(r"^\s*[-*•\d.)]*\s*([^|]{2,40}?)\s*\|\s*(.{4,120})$")


def parse(text: str, speakers) -> list[tuple[str, str]]:
    who = {str(n).lower() for n in speakers}
    out = []
    for raw in str(text or "").splitlines():
        m = _LINE.match(raw)
        if not m:
            continue
        nick = re.sub(r"[`*\"']", "", m.group(1)).strip().lower()
        fact = re.sub(r"[`*\"]", "", m.group(2)).strip().rstrip(". ")
        if nick not in who or not fact or len(fact.split()) > 14:
            continue
        if _SENSITIVE.search(fact) or _SOCIALS.search(fact) or _AGE.search(fact):
            continue
        fact = re.sub(re.escape(nick), "they", fact, flags=re.I).strip()
        out.append((nick, fact.lower()))
        if len(out) >= 4:
            break
    return out


def note(facts, nick: str, fact: str, max_per: int = 8) -> bool:
    """Add a noticed fact to an autofacts.Facts. False if already known."""
    k, f = str(nick or "").lower(), str(fact or "").strip()
    if not k or not f:
        return False
    have = facts.people.get(k, [])
    words = lambda x: {w for w in re.split(r"\W+", x.lower()) if len(w) > 3}  # noqa: E731
    fw = words(f)
    if any(h.lower() == f.lower() or (fw and len(fw & words(h)) >= max(2, len(fw) - 1)) for h in have):
        return False
    facts.people.pop(k, None)
    facts.people[k] = (have + [f])[-max_per:]
    facts.dirty = True
    return True


class Noticer:
    def __init__(self, ask, now=time.time, every: float = 900, min_lines: int = 12, max_lines: int = 80):
        self.ask, self.now, self.every, self.min_lines, self.max = ask, now, every, min_lines, max_lines
        self.buf: list[tuple[str, str]] = []
        self.last = 0.0
        self.busy = False
        self.recent: list[tuple[str, str, float]] = []

    def hear(self, nick: str, msg: str) -> None:
        t = " ".join(str(msg or "").split())
        if nick and t and len(t) <= 300:
            self.buf.append((str(nick), t))
            self.buf = self.buf[-self.max:]

    def due(self) -> bool:
        return not self.busy and len(self.buf) >= self.min_lines and self.now() - self.last >= self.every

    def pass_(self, facts) -> list[tuple[str, str]]:
        if not self.due():
            return []
        self.busy, self.last = True, self.now()
        lines, self.buf = self.buf, []
        try:
            text = self.ask(SYSTEM, "\n".join(f"{n}: {m[:200]}" for n, m in lines))
            kept = [(n, f) for n, f in parse(text, {n for n, _ in lines}) if note(facts, n, f)]
            self.recent = (self.recent + [(n, f, self.now()) for n, f in kept])[-20:]
            return kept
        finally:
            self.busy = False


def groq_ask(system: str, user: str) -> str:
    """Blocking Groq call (run in a thread)."""
    import json
    import os
    import urllib.request
    key = (os.getenv("GROQ_API_KEY") or "").strip()
    if not key:
        return ""
    model = os.getenv("GROQ_MODEL") or "openai/gpt-oss-120b"
    body = {"model": model, "temperature": 0.3, "max_tokens": 600,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
    if re.search(r"gpt-oss|qwen3|reason", model, re.I):
        body["reasoning_effort"] = "low"
    req = urllib.request.Request("https://api.groq.com/openai/v1/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                                          "User-Agent": "relay-notes"})
    with urllib.request.urlopen(req, timeout=30) as r:
        d = json.loads(r.read().decode())
    return ((d.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
