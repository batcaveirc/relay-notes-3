"""Small things people say about themselves, kept so she can bring them up later
the way a regular would (owner, 2026-12-05: "make the bots auto remember things
that can help them communicate in better humanly way possible with people").

Only these, from the person's OWN line: where they are from / live, what they
like or love, their favourite things, their job or studies, their name, their
birthday. Never age, health, religion, relationships, money or anything sexual.
At most 6 facts a person. Same patterns as DarkClaw's autofacts.js."""
from __future__ import annotations

import json
import re
import time

MAX_PER = 8   # 2026-12-22: room for what she notices herself (utils/aimemory.py)
MAX_PEOPLE = 400
_SENSITIVE = re.compile(r"\b(sex\w*|nude|horny|boob\w*|dick|pussy|porn\w*|fuck\w*|lund|chut\w*|depress\w*|cancer|sick|ill|"
                        r"hospital|medicine|pregnan\w*|hindu|muslim|islam|christian|sikh|caste|religion|gay|lesbian|"
                        r"bisexual|trans\w*|married|divorc\w*|wife|husband|boyfriend|girlfriend|salary|money|loan|"
                        r"bdsm|kink\w*|fetish\w*|humiliat\w*|punish\w*|slave\w*|domina\w*|submiss\w*|spank\w*|"
                        r"\d{1,3}\s*(yo|yrs?|years?))\b", re.I)
_PATTERNS = [
    ("from", re.compile(r"\b(?:i'?m|i am|im)\s+from\s+([a-z][a-z .'-]{2,30})", re.I)),
    ("from", re.compile(r"\bi\s+(?:live|stay)\s+in\s+([a-z][a-z .'-]{2,30})", re.I)),
    ("from", re.compile(r"\b(?:main|mai)\s+([a-z][a-z.'-]{2,20})\s+(?:se|me|mein)\s+(?:hu|hoon|hun)\b", re.I)),
    ("likes", re.compile(r"\bi\s+(?:really\s+)?(?:love|like|enjoy|adore)\s+([a-z][a-z0-9 .'&-]{2,40})", re.I)),
    ("favourite", re.compile(r"\bmy\s+fav(?:ou?rite)?\s+([a-z]{3,15})\s+is\s+([a-z0-9][a-z0-9 .'&-]{1,40})", re.I)),
    ("work", re.compile(r"\bi\s+(?:work\s+as\s+an?|work\s+at|am\s+an?|'?m\s+an?)\s+(doctor|nurse|engineer|teacher|student|"
                        r"developer|designer|lawyer|chef|artist|singer|dancer|driver|manager|banker|accountant|"
                        r"photographer|writer|pilot|programmer|coder|freelancer)\b", re.I)),
    ("studies", re.compile(r"\bi\s+(?:study|am studying|'?m studying)\s+([a-z][a-z .&-]{2,30})", re.I)),
    ("name", re.compile(r"\bmy\s+(?:real\s+)?name\s+is\s+([a-z][a-z]{1,15})\b", re.I)),
    ("birthday", re.compile(r"\bmy\s+(?:birthday|bday)\s+is\s+(?:on\s+)?([a-z0-9][a-z0-9 ]{2,20})", re.I)),
]
_TRAIL = re.compile(r"(\s*[.,!?;:]+.*$)|\s+(and|but|so|lol|haha|too|also|bro|yaar|na|hai|tho|though|btw|now|more|"
                   r"better|nowadays|living|settled|when|because|cuz|ka|ki|ke|ko|ne|bhi|se|toh|to|wala|wali)\b.*$", re.I)
# Not about themselves: "i love you", "i like how you...", "i am from it background".
_NOT_A_THING = re.compile(r"^(you|yours?|ur|u|how|it|that|this|when|what|him|her|them|his|it'?s|being|getting|to)\b", re.I)


def extract(text: str, people=()) -> list[str]:
    """Facts in one line, as short phrases ("from pune", "likes biryani"). `people`:
    nicks in the room — "i like lauren" is about a person, not a thing."""
    t = " ".join(str(text or "").split())
    who = {re.sub(r"[^a-z]", "", str(p).lower()) for p in people if p}
    if not t or len(t) > 300 or _SENSITIVE.search(t):
        return []
    out = []
    for kind, rx in _PATTERNS:
        m = rx.search(t)
        if not m:
            continue
        if kind == "favourite":
            what, val = m.group(1).lower(), " ".join(_TRAIL.sub("", m.group(2)).strip(" .,!?").split()[:4])
            if val and not _NOT_A_THING.match(val):
                out.append(f"favourite {what} is {val}")
            continue
        val = " ".join(_TRAIL.sub("", m.group(1)).strip(" .,!?").lower().split()[:3])
        val = re.sub(r"\s+(of|the|in|at|a|an|to|for)$", "", val)
        if not val or len(val) < 3 or _NOT_A_THING.match(val):
            continue
        if any(w and re.sub(r"[^a-z]", "", val.split()[0]) and w.startswith(re.sub(r"[^a-z]", "", val.split()[0])) for w in who):
            continue
        out.append({"from": f"from {val}", "likes": f"likes {val}", "work": f"works as a {val}",
                    "studies": f"studies {val}", "name": f"real name {val.title()}", "birthday": f"birthday {val}"}[kind])
    return out


class Facts:
    def __init__(self, raw: str = "", now=time.time):
        self.now = now
        self.people: dict[str, list] = {}
        try:
            d = json.loads(raw) if raw else {}
            if isinstance(d, dict):
                self.people = {k: [str(x) for x in v][:MAX_PER] for k, v in d.items() if isinstance(v, list)}
        except (ValueError, TypeError):
            pass
        self.dirty = False

    def hear(self, nick: str, text: str, people=()) -> list[str]:
        new = extract(text, people)
        if not new or not nick:
            return []
        k = nick.lower()
        have = self.people.get(k, [])
        kinds = {f.split(" ")[0] for f in new}
        # A newer "from ..." replaces the old one; likes accumulate.
        have = [f for f in have if not (f.split(" ")[0] in kinds and f.split(" ")[0] in ("from", "real", "birthday", "works"))]
        added = [f for f in new if f not in have]
        if not added:
            return []
        self.people.pop(k, None)
        self.people[k] = (have + added)[-MAX_PER:]
        while len(self.people) > MAX_PEOPLE:
            self.people.pop(next(iter(self.people)))
        self.dirty = True
        return added

    def prompt_line(self, nicks) -> str:
        lines = [f"{n}: {', '.join(self.people[n.lower()])}" for n in dict.fromkeys(nicks) if n and n.lower() in self.people]
        if not lines:
            return ""
        return ("Things these people have mentioned about themselves before (bring one up only if it fits "
                "naturally, like a friend who remembers; never list them):\n" + "\n".join(lines))

    def dumps(self) -> str:
        return json.dumps(self.people, separators=(",", ":"))
