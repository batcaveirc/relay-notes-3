"""What she already knows about each regular (owner, 2026-12-01: "from discord
you now know how every user talks ... use that into your current bots to be
already knowing them like real people").

The notes are built offline from the room's Discord record: language, how they
type, emoji, topics, who they chat with, when they are around. Nothing sexual,
no age/health/politics, no quotes; spam, lewd and age-tagged nicks get none.
They live in the USER_NOTES secret, never in this PUBLIC repo or a variable
(variables are printed in the public run logs). JSON {nick_lower: note}."""
import json
import os
import re

_stem = lambda n: re.sub(r"[^a-z]", "", str(n or "").lower())
_notes: dict | None = None
_by_stem: dict = {}


def _load() -> dict:
    global _notes, _by_stem
    if _notes is None:
        try:
            raw = json.loads(os.getenv("USER_NOTES") or "{}")
            _notes = {str(k).lower(): str(v)[:300] for k, v in raw.items()} if isinstance(raw, dict) else {}
        except (ValueError, TypeError):
            print("[regulars] USER_NOTES is not valid JSON — no notes", flush=True)
            _notes = {}
        _by_stem = {}
        for k, v in _notes.items():
            if len(_stem(k)) >= 4:
                _by_stem.setdefault(_stem(k), v)
    return _notes


def note_for(nick: str) -> str:
    """The note for this nick, or for the same name with other digits/underscores."""
    notes = _load()
    n = str(nick or "").lower()
    return notes.get(n) or (_by_stem.get(_stem(n), "") if len(_stem(n)) >= 4 else "")


def prompt_line(nick: str) -> str:
    v = note_for(nick)
    return (f"You already know {nick} from the room: {v}. Talk to them like someone who knows them - "
            "match their language and vibe - but never recite this or say you keep notes.") if v else ""
