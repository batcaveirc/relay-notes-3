"""Is this reply just something she already said? (owner, 2026-12-01: Urvi51
said "itni jaldi admit kr di? Bichari Emma34 ko kya kehoge" three times and the
same "sharoomat" line three times; Andromeda had no repeat check at all.)
Port of DarkClaw's voice.js isRepeat: exact, contained, or 80% of the longer
words shared. Short lines ("haha", "acha") are never policed."""
import re
import unicodedata


def _flat(t: str) -> str:
    t = unicodedata.normalize("NFKC", str(t or ""))          # fancy letters -> plain
    return re.sub(r"[^a-z0-9 ]", "", " ".join(t.lower().split())).strip()


def _sentences(t: str):
    return [x for x in re.split(r"(?<=[.!?])\s+|\s*[,;]\s+(?=[A-Z])", str(t or "")) if len(_flat(x).split()) >= 4]


def is_repeat(text: str, ours) -> bool:
    """Whole reply repeats one of ours, or any sentence of it repeats one of
    our sentences (a repeat glued to something new is still a repeat)."""
    if _same(text, ours):
        return True
    mine = [s for l in ours or () for s in _sentences(l)]
    return any(_same(s, mine) for s in _sentences(text))


def _same(text: str, ours) -> bool:
    flat = _flat(text)
    if len(flat) < 10:
        return False
    a = {w for w in flat.split() if len(w) > 3}
    for line in ours or ():
        l = _flat(line)
        if len(l) < 10:
            continue
        if l == flat or l in flat or flat in l:
            return True
        b = {w for w in l.split() if len(w) > 3}
        if len(a) >= 3 and len(b) >= 3 and len(a & b) / min(len(a), len(b)) >= 0.8:
            return True
    return False


def trim(text: str, max_words: int = 24) -> str:
    """Over the limit: keep whole sentences up to it (at least the first one)."""
    words = str(text or "").split()
    if len(words) <= max_words:
        return str(text or "").strip()
    parts = re.split(r"(?<=[.!?])\s+", " ".join(words))
    out = parts[0]
    for p in parts[1:]:
        if len((out + " " + p).split()) > max_words:
            break
        out += " " + p
    return out
