"""Who Andromeda may invite — the SAME judgement DarkClaw's recruiter makes.

The word lists live in batcave-vampire recruit.js and are exported to
nickrules.json by its scripts/export-nickrules.js; this file is the logic of
recruit.js's looksFeminine() and unwelcome(), line for line. test_nickrules.py
checks this port against the answers recruit.js itself gave for every probe in
the JSON, so the two bots cannot drift apart silently.
"""
from __future__ import annotations

import json
import pathlib
import re

_R = json.loads((pathlib.Path(__file__).parent / "nickrules.json").read_text())

HINTS: list[str] = [h for h in _R["hints"] if isinstance(h, str)]
UNWELCOME: list[str] = _R["unwelcome"]
SOLICIT = set(_R["solicit"])
SOLICIT_SUFFIX: list[str] = _R["solicitSuffix"]
SUBJECT = set(_R["subject"])
OFFER = set(_R["offer"])
NEVER = set(_R["never"])
FEM_WORD = re.compile(_R["femWord"], re.I)
FEM_AGE = re.compile(_R["femAge"], re.I)
FEM_MARK = re.compile(_R["femMark"], re.I)
UNDERAGE_TEEN = re.compile(_R["underageTeen"], re.I)
UNDERAGE_SINGLE = re.compile(_R["underageSingle"], re.I)
UNDERAGE_WORD = re.compile(_R.get("underageWord", r"$^"), re.I)
BAIT: list[str] = _R.get("bait", [])     # DarkClaw roomguard.js NICK_BAIT


def fold_nick(nick: str) -> str:
    """roomguard.js foldNick: leetspeak back to letters, separators and digits out."""
    s = str(nick or "").lower()
    s = s.replace("0", "o").replace("3", "e")
    s = re.sub(r"[1!|]", "i", s)
    s = re.sub(r"[5$]", "s", s)
    return re.sub(r"[^a-z]", "", s)


def nick_bait(nick: str) -> str:
    f = fold_nick(nick)
    if f.endswith("incst"):
        return "incst"
    return next((w for w in BAIT if w in f), "")


def nick_tokens(nick: str) -> list[str]:
    s = re.sub(r"([a-z])([A-Z])", r"\1 \2", str(nick or ""))
    return [t.lower() for t in re.split(r"[^A-Za-z]+", s) if t]


def looks_feminine(nick: str) -> bool:
    if FEM_WORD.search(nick) or FEM_AGE.search(nick) or FEM_MARK.search(nick):
        return True
    raw = nick.lower()
    m = re.match(r"^[a-z]+", raw)
    head = m.group(0) if m else ""
    tokens = [t for t in re.split(r"[^a-z]+", raw) if t]
    if not head and not tokens:
        return False

    def surnamed(h: str) -> bool:
        return len(h) >= 5 and head.startswith(h) and len(head) - len(h) >= 3

    return any(head == h or h in tokens or surnamed(h) for h in HINTS)


def is_minor(nick: str) -> bool:
    """A nick that advertises being under 18 ("f16", "nitika13f", "female14")."""
    s = str(nick or "")
    return bool(UNDERAGE_TEEN.search(s) or UNDERAGE_SINGLE.search(s) or UNDERAGE_WORD.search(s))


def unwelcome(nick: str) -> bool:
    s = str(nick or "")
    if is_minor(s) or nick_bait(s):
        return True
    tok = nick_tokens(s)
    if any(t in SOLICIT for t in tok):
        return True
    low = re.sub(r"[^a-z]", "", s.lower())
    if any(low.endswith(w) for w in SOLICIT_SUFFIX):
        return True
    if any(t in SUBJECT for t in tok) and any(t in OFFER for t in tok):
        return True
    n = re.sub(r"[^a-z0-9]", "", s.lower())
    return any(w in n for w in UNWELCOME)


def invitable(nick: str, target: str = "feminine") -> bool:
    """The recruiter's test: never a service/bot, never unwelcome, and of the target half."""
    if nick.lower() in NEVER or unwelcome(nick):
        return False
    if target == "all":
        return True
    fem = looks_feminine(nick)
    return (not fem) if target == "other" else fem
