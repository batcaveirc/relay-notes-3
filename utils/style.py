"""How Andromeda's own lines look — the same as DarkClaw's style.js.

The owner's Cool Fonts Typer fonts (fonts only, no effects or combos), exported
to fonts.json from the extension's own code, plus an IRC colour per line.
Never restyled: people's nicks (go bold, plain letters, so they still
highlight), links, #rooms and commands — a command in a font stops working.
"""
from __future__ import annotations

import json
import pathlib
import random
import re
import time

_F = json.loads((pathlib.Path(__file__).parent / "fonts.json").read_text())
FONTS: list[str] = _F["fonts"]
COLORS: list[str] = _F["colors"]
_MAPS: dict = _F["maps"]
_KEEP = re.compile(r"^(https?://\S+|www\.\S+|#\S+|!!\S*|\$\$?\S*|@\S+)$", re.I)
_EDGE = re.compile(r"^([^A-Za-z0-9_\[\]{}^|`\\-]*)(.*?)([^A-Za-z0-9_\[\]{}^|`\\-]*)$")


def font_of_day(ts: float | None = None) -> str:
    return FONTS[int((ts if ts is not None else time.time()) // 86400) % len(FONTS)]


_last_font = ""


def next_font(rnd=random.random) -> str:
    """A different font every line, never the same twice running (owner)."""
    global _last_font
    pool = [f for f in FONTS if f != _last_font]
    _last_font = pool[int(rnd() * len(pool)) % len(pool)]
    return _last_font


def style(text: str, names=(), font: str | None = None, color: str | None = "", rnd=random.random) -> str:
    text = str(text)
    if re.match(r"^\s*(!!|\$\$?|\.|,)\S", text):
        return text                                    # a command must arrive as typed
    keep_names = {n.lower() for n in names}
    m = _MAPS.get(font or next_font(), {})
    toks = re.split(r"(\s+)", text)

    def plain_word(t: str) -> bool:
        return bool(t) and not t.isspace() and not _KEEP.match(t) and not re.search(r"[^\x00-\x7F]", t) \
            and re.sub(r"^[^A-Za-z0-9_]+|[^A-Za-z0-9_]+$", "", t).lower() not in keep_names
    # Only ONE short run of 2-4 words gets the font (owner: fancy letters are 4
    # bytes each and a fully styled line was cut off).
    eligible = [i for i, t in enumerate(toks) if plain_word(t)]
    run = max(1, min(len(eligible), 2 + int(rnd() * 3)))
    start = int(rnd() * (len(eligible) - run + 1)) if len(eligible) > run else 0
    fancy = set(eligible[start:start + run])
    out = []
    for i, tok in enumerate(toks):
        if not tok or tok.isspace():
            out.append(tok)
            continue
        pre, core, post = _EDGE.match(tok).groups()
        if core and core.lower() in keep_names:
            out.append(f"{pre}\x02{core}\x02{post}")
        elif i not in fancy:
            out.append(tok)
        else:
            out.append("".join(m.get(ch, ch) for ch in tok))
    line = "".join(out)
    if color is None:
        return line
    col = color or COLORS[int(rnd() * len(COLORS)) % len(COLORS)]
    return f"\x03{col}{line}\x03"


def plain(text: str) -> str:
    return re.sub(r"\x03\d{0,2}(,\d{1,2})?|[\x02\x0f\x16\x1d\x1f]", "", str(text))
