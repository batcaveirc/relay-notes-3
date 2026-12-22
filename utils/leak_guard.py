"""Nothing about the bot's plumbing is ever said in a room or to a non-owner.

Owner, 2026-11-30, after Pollinations' "This model needs a paid balance ...
[Top up](...)" was posted in #batcave: "never share any kind of details
relating to those things on chat ever". Port of DarkClaw's leakguard.js; keep
the two in step. Two layers use it:
  1. provider_notice(): an AI reply that is really the service talking
     (billing, quota, key) is a failed call — benched, next provider answers.
  2. line_leak(): every outgoing PRIVMSG/NOTICE/TOPIC is checked just before
     the socket (irc_bridge._raw). Lines to an owner are exempt.
Every pattern is shaped like plumbing, not conversation (tests/test_leak_guard.py).
"""
import re
import unicodedata

_NOTICE = [
    ("billing notice", r"paid balance"),
    ("billing notice", r"\binsufficient (balance|credits?|funds|quota)\b"),
    ("billing notice", r"\b(this|the) model (needs|requires) (a )?(paid|credit|balance)"),
    ("account notice", r"if this isn.?t your \w+ account"),
    ("account notice", r"contact whoever runs the (app|service)"),
    ("billing notice", r"\b(add|buy|purchase) (more )?credits\b"),
    ("key notice", r"\b(api[ -]?key|access token|auth(entication)? token)\b.{0,20}\b(invalid|missing|required|expired|revoked|rejected)\b"),
    ("quota notice", r"\brate[ -]?limit(ed)? (exceeded|reached|hit)\b"),
    ("quota notice", r"\bquota (exceeded|exhausted|reached)\b"),
    ("quota notice", r"\btoo many requests\b"),
    ("billing notice", r"\bupgrade (your|to a) (plan|paid|tier)"),
]
_INTERNAL = [
    ("secret", r"\b(sk|gsk|pk|rk|sk-or-v1)[-_][A-Za-z0-9_-]{16,}", 0),
    ("secret", r"\bAIza[0-9A-Za-z_-]{20,}", 0),
    ("secret", r"\b(gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})", 0),
    ("secret", r"\bBearer\s+[A-Za-z0-9._~+/-]{12,}", re.I),
    ("secret", r"\bxox[abpr]-[A-Za-z0-9-]{10,}", 0),
    ("secret", r"\b[MN][A-Za-z\d]{23,25}\.[\w-]{6}\.[\w-]{27,}", 0),   # Discord bot token
    ("service host", r"\b(api\.groq\.com|generativelanguage\.googleapis\.com|openrouter\.ai|pollinations\.ai|api\.venice\.ai|api\.cloudflare\.com|api\.github\.com)\b", re.I),
    ("service error", r"\b(groq|gemini|pollinations|openrouter|venice|cloudflare|github|discord)\b[^.!?]{0,40}\b(HTTP|status|error|failed|benched|quota|credit|balance|key|token|402|401|403|429|5\d\d)\b", re.I),
    ("service error", r"\bHTTP [45]\d\d\b", 0),
    ("error trace", r"\b(TypeError|ReferenceError|SyntaxError|RangeError|KeyError|AttributeError|ValueError|NameError|IndexError|RuntimeError|ClientConnectorError|ClientResponseError|Traceback \(most recent call last\))\b", 0),
    ("error trace", r"\bat (async )?[\w.<>$]+ \((/|node:)[^)]*:\d+:\d+\)", 0),
    ("error trace", r'\bFile "[^"]+\.py", line \d+', 0),
    ("error trace", r"\b(ECONNREFUSED|ECONNRESET|ETIMEDOUT|ENOTFOUND|EAI_AGAIN|EPIPE|Errno \d+)\b", 0),
    ("runner detail", r"/home/runner/|\bos\.environ\b|\bprocess\.env\b|\bGITHUB_TOKEN\b|\b[A-Z]+_API_KEY\b", 0),
]
_NOTICE_RE = [(w, re.compile(p, re.I)) for w, p in _NOTICE]
_INTERNAL_RE = [(w, re.compile(p, f)) for w, p, f in _INTERNAL]
_FMT = re.compile(r"\x03\d{0,2}(,\d{1,2})?|[\x02\x0f\x11\x16\x1d\x1e\x1f]")
_LINE = re.compile(r"^(?:@\S+ )?(PRIVMSG|NOTICE|TOPIC) (\S+) :(.*)$", re.S | re.I)


def plain(text) -> str:
    """IRC colours off, fancy-font letters back to plain (NFKC)."""
    return unicodedata.normalize("NFKC", _FMT.sub("", str(text or "")))


def provider_notice(text) -> bool:
    t = plain(text)
    return any(r.search(t) for _, r in _NOTICE_RE)


def leak_reason(text) -> str:
    t = plain(text)
    for why, r in _NOTICE_RE + _INTERNAL_RE:
        if r.search(t):
            return why
    return ""


def line_leak(line, is_owner=lambda n: False) -> str:
    m = _LINE.match(str(line or ""))
    if not m:
        return ""
    target, text = m.group(2), m.group(3)
    if not target.startswith("#") and is_owner(target):
        return ""
    if re.match(r"^::\w+", text):          # partner-bot bookkeeping
        return ""
    return leak_reason(text)


# ── What she SAYS (owner, 2026-11-30: "the rooms are nsfw so be lenient ...
# stop only the absolute necessary things"). Port of DarkClaw leakguard.js
# talkBlock — keep the two in step. Adult talk is allowed; only these stop:
# sexual next to minor, saying she is a bot, a typed command, an invented action.
_MINOR = re.compile(r"\b(school ?girls?|school ?boys?|school ki|schoolgirl|teen(ager|agers|s)?|under ?age(d)?|minors?|child(ren)?|kids?|little girls?|chhoti (ladki|bachi)|bach?ch?i|nabalig|lolita|loli|jail ?bait|1[0-7] ?(yo|y/o|yrs?|years? old|saal)|class (5|6|7|8|9|10|11|12)(th)?)\b", re.I)
_SEXUAL = re.compile(r"\b(sex\w*|nude\w*|naked|horny|kiss\w*|bed|fuck\w*|chod\w*|chud\w*|boobs?|tits?|ass|dick|cock|pussy|lund|cho+t|chut|rape\w*|seduc\w*|kinky|porn\w*|arous\w*|moan\w*|lingerie|strip\w*|hot(tie)?|naughty|bang\w*|thigh\w*|lust\w*)\b", re.I)
_SELF_BOT = re.compile(r"\b(i'?m|i am|just|only|me,? (a|an|the)) ?(a |an |the )?(bot|chat ?bot|robot|ai|language model)\b|\bthe chat ?bot\b|\bas an ai\b", re.I)
_TYPED_CMD = re.compile(r"^\s*(!!|\$\$?|,|\.)[a-z]{2,}\b", re.I)
_FAKE_ACTION = re.compile(r"\btopic changed to\b|\bhas (kicked|banned|muted) \w+", re.I)


# A slur in HER line (2026-12-01: DarkClaw said "...cock sucking faggot").
# Swearing is allowed in this room; a slur never is — the network bans for it.
_SLUR = re.compile(r"\b(fag+(ot|it|s)?|faggots?|retard(ed|s)?|nigg(a|er|ers|as|az)|tranny|trannies|chink|kike|spic|"
                   r"chamar|bhangi|katu(a|e|we)|katwe)\b", re.I)


# "are you a bot", "Sophie85 is bot?", "kya tum bot ho", "bot hai kya" (2026-12-22).
ASKS_BOT = re.compile(r"\b(are|r|is|ur|you|u)\s+(you|u|she|ya|an?|real|human|\w+\d*)?\s*(a\s+|an\s+)?(bot|ai|robot|chat ?bot)\b\s*\??"
                      r"|\b(bot|ai|robot)\s*(ho|hai|hain|h|he)\b|\b(tum|tu|aap|ye|yeh)\s+(bot|ai|robot)\b|\bare\s+you\s+(real|human)\b", re.I)


def talk_block(text, minor_nick=lambda w: False, asked_bot: bool = False) -> str:
    t = plain(text)
    if _SEXUAL.search(t) and (_MINOR.search(t) or any(w and minor_nick(w) for w in re.split(r"[^\w|^\-]+", t))):
        return "sexual + minor"
    if _SLUR.search(t):
        return "a slur"
    # Unprompted never; right after somebody asked her straight out, she owns it
    # rather than claim to be human (2026-12-22).
    if _SELF_BOT.search(t) and not asked_bot:
        return "calls herself a bot"
    if _TYPED_CMD.search(t):
        return "a typed command"
    if _FAKE_ACTION.search(t):
        return "claims an action"
    return ""
