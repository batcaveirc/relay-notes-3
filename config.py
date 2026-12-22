"""Luna Bot — Configuration. All secrets via environment variables."""
import os
from pathlib import Path

# Auto-load .env from same directory — works when run directly or via bot manager
_env_file = Path(__file__).parent / ".env"
if _env_file.exists():
    with open(_env_file) as _f:
        for _line in _f:
            _line = _line.strip()
            if not _line or _line.startswith("#") or "=" not in _line:
                continue
            _k, _, _v = _line.partition("=")
            _k = _k.strip()
            if _k not in os.environ:   # don't override vars already in env
                os.environ[_k] = _v.strip().strip("'\"")

# ── Discord ───────────────────────────────────────────────────────────────────
DISCORD_TOKEN      = os.getenv("DISCORD_TOKEN", "")
try:
    DISCORD_GUILD_ID = int(os.getenv("DISCORD_GUILD_ID", "0") or 0)
except ValueError:
    print("[config] WARNING: DISCORD_GUILD_ID is not a number — set it to your server ID in Secrets. Defaulting to 0.")
    DISCORD_GUILD_ID = 0
BRIDGE_CHANNEL     = os.getenv("BRIDGE_CHANNEL", "batcave")   # Discord channel name to bridge
NSFW_CHANNEL       = os.getenv("NSFW_CHANNEL",   "nsfw")      # NSFW channel name

# Owner Discord user IDs (comma-separated) — can use owner-only commands
OWNER_IDS = {
    int(x) for x in os.getenv("OWNER_IDS", "").split(",")
    if x.strip().isdigit()
}

# ── IRC Bridge ────────────────────────────────────────────────────────────────
# Hosted AI for the ,ai command. No localhost anywhere: the bot must run
# unchanged on any host, so the key is a secret and the model an env var.
GROQ_API_KEY        = os.getenv("GROQ_API_KEY", "")
GROQ_MODEL          = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile")
GROQ_MODEL_FALLBACK = os.getenv("GROQ_MODEL_FALLBACK", "openai/gpt-oss-20b")

IRC_SERVER        = os.getenv("IRC_SERVER",   "irc.hybridirc.com")
IRC_PORT          = int(os.getenv("IRC_PORT", "6697"))
IRC_SSL           = True
IRC_NICK          = os.getenv("IRC_NICK",          "Luna")
IRC_NICKSERV_PASS = os.getenv("IRC_NICKSERV_PASS", "")
IRC_NICKSERV_ACCOUNT = os.getenv("IRC_NICKSERV_ACCOUNT", "") or IRC_NICK
IRC_CHANNEL       = os.getenv("IRC_CHANNEL",       "#BatCave")
# What most of the room shows (WHO of #batcave, 2026-12-22): webchat / Kiwi IRC User.
# A fixed line of our own ("Here for the vibes") marked the bots.
IRC_REALNAME      = os.getenv("IRC_REALNAME", "") or "Kiwi IRC User"
IRC_IDENT         = os.getenv("IRC_IDENT", "") or "webchat"
# No vhost unless VHOST=on (2026-12-22); rooms that banned the old one are kept
# out of by utils/banwatch.py.
IRC_VHOST         = os.getenv("VHOST", "off").strip().lower() in ("1", "on", "true", "yes")
# Our bots' login accounts, hashed (the repo is public): with vhosts off and nicks
# random, the account is the one thing a sibling cannot change.
OUR_ACCOUNT_HASHES = {h.strip() for h in (os.getenv("OUR_ACCOUNT_HASHES", "") or "6582eb2b8a029a21,09b6d2197b2ee848").split(",") if h.strip()}

# ── AI ────────────────────────────────────────────────────────────────────────

# ── BatBot monitoring ────────────────────────────────────────────────────────
# Optional health URL for the Vampire bot. Unset = .batstatus reports the
# IRC side only, which is the useful half anyway.
BATBOT_REPLIT_URL     = os.getenv("BATBOT_REPLIT_URL", "")
# Optional link shown in Discord when the Vampire bot looks down.
BATBOT_REPLIT_PROJECT = os.getenv("BATBOT_REPLIT_PROJECT", "")
# BatBot's IRC nick to watch for in #BatCave
BATBOT_IRC_NICK       = os.getenv("BATBOT_IRC_NICK", "Vampire")

# Owner-set 2026-10-07: a dedicated Discord channel that mirrors chatter from
# every IRC room Luna is in that is NOT a home room — recruit rooms, shadow
# rooms, follow rooms. Rate-limited per source room (6 lines/60s) so a busy
# recruit room cannot flood Discord. Empty = feature off (bot does not pipe
# non-home chatter anywhere; watch alerts still go to the home channels).
LUNA_ADMIN_CHANNEL    = os.getenv("LUNA_ADMIN_CHANNEL", "")

# ── Nick rotation ────────────────────────────────────────────────────────────
# Off unless switched on, and it does nothing without a pool: the names the bots
# wear are the owner's to choose. The cap, not the interval, is the safety
# feature — at most this many changes in any rolling hour whatever the timer
# asks for, because this network kills for nick flooding.
# ON by default and needs no configuration: with no pool she builds names from
# the one she already has — Luna47 — so there is nothing to pick and nothing to
# register. A number on the end is what avoids both a collision with a live user
# and, more importantly, a clash with a nick somebody else REGISTERED, which is
# what would have NickServ force-rename her to a Guest. IRC_NICK_ROTATE=0 stops it.
IRC_NICK_ROTATE       = os.getenv("IRC_NICK_ROTATE", "on").strip().lower() not in ("0", "false", "no", "off")
# The names she rotates through. The owner corrected the first version of this:
# "the nick changes with luna and dracula are just changing numbers behind them
# they are not changing their nicks to something different everytime?" — right,
# and the original ask was two things run together. "Change to a different id"
# is the NAME; "add a number on back of it to avoid any conflicts" is what
# happens when that name turns out to be taken. Luna47 every time is only the
# second half. IRC_NICK_POOL replaces this list entirely.
# 2026-12-01 owner: "since one is hindi speaking bot keep those names
# accordingly they should be hindi ones like darkclaw has english ones". Her
# Hindi voice is edge-tts Swara. Every name here was checked against the 3,257
# nicks in the room's Discord record (16-30 Nov): none is worn by a regular, so
# "Gauri42" is never taken for an impostor of somebody — sneha, kavya, priya,
# shreya and the rest were left out for exactly that reason.
IRC_DEFAULT_NAMES     = [
    "Aarohi", "Avni", "Bhavna", "Charu", "Jhanvi", "Kajal", "Vandana", "Chhavi",
    "Damini", "Gauri", "Himani", "Madhuri", "Nandini", "Rhea", "Urvi",
    # "Sanya" dropped 2026-12-22: a real, logged-in #trivia regular uses it, and the
    # room took the bot for her ("Sanya trivia mai bhi hai vampire").
]
IRC_NICK_POOL         = [n.strip() for n in os.getenv("IRC_NICK_POOL", "").split(",") if n.strip()]
# Connect-time nick variation. When ON, each new RUN starts under a random
# pool name instead of IRC_NICK. The honest alternative to visible mid-run
# rename: recruit rooms see different Luna nicks JOIN at different times,
# never "X is now known as Y". Owner can still identify her via /whois
# (realname + account are stable).
IRC_NICK_PICK_AT_CONNECT = os.getenv("IRC_NICK_PICK_AT_CONNECT", "").strip().lower() in ("1", "true", "yes", "on")
if IRC_NICK_PICK_AT_CONNECT:
    import random as _random
    _pool = IRC_NICK_POOL or IRC_DEFAULT_NAMES
    if len(_pool) > 1:
        # ALWAYS append random digits so our nick cannot collide with a real
        # registered user who happens to own the pool name. Dracula was
        # G-lined on 2026-10-09 for picking a bare pool name owned by someone
        # else; the collision pattern tripped the operator even though our
        # IDENTIFY targets the correct account. "Mortis47" has no owner.
        _pick = f"{_random.choice(_pool)}{_random.randint(2, 99)}"
        if not IRC_NICK_POOL:
            from utils.nickmaker import NickMaker
            _pick = NickMaker("indian").next() or _pick
        print(f"[config] Connect-time nick variation: starting as {_pick!r} instead of {IRC_NICK!r}")
        IRC_NICK = _pick
# Longest nick the network accepts; over it the NICK is rejected, which looks
# exactly like the name being taken.
IRC_NICK_MAXLEN       = max(9, int(os.getenv("IRC_NICK_MAXLEN", "30") or 30))
IRC_NICK_ROTATE_MIN   = max(15, int(os.getenv("IRC_NICK_ROTATE_MIN", "90") or 90))
IRC_NICK_MAX_PER_HOUR = max(1, int(os.getenv("IRC_NICK_MAX_PER_HOUR", "2") or 2))

# The vhosts our own bots wear. A vhost belongs to the CONNECTION, not the nick,
# so this is the one way of saying "one of ours" that a rename cannot break —
# BATBOT_IRC_NICK above is a NICK, and a nick is exactly what rotation changes.
IRC_OUR_HOSTS         = [h.strip().lower() for h in os.getenv(
    "IRC_OUR_HOSTS", "Sat.Chit.Ananda,Keeping.The.Night.Company").split(",") if h.strip()]
# Discord channel name for bot-status alerts
ALERT_CHANNEL         = os.getenv("ALERT_CHANNEL", "bot-logs")
# Discord role name required to use mod commands (also accepts users with kick/ban perm)
# `or`, not a getenv default. The workflow passes MOD_ROLE with no fallback, so
# when the secret is unset the variable EXISTS and is empty — and a getenv
# default only applies when the name is absent. The result was config.MOD_ROLE
# == "", so the role check compared every role name against "" and matched
# nothing: the documented "give someone the Moderator role" route silently did
# not work at all, and only Discord kick/ban permissions let anyone through.
MOD_ROLE              = os.getenv("MOD_ROLE") or "Moderator"

# ── Bot identity ──────────────────────────────────────────────────────────────
# "." is Andromeda's alone and "," is DarkClaw's (owner, 2026-11-29: one key,
# easier to type than "$" and "!!"). A shared prefix means two bots answering
# one line — or neither, if they both assume the other took it.
PREFIX    = os.getenv("LUNA_PREFIX", ".")
BOT_NAME  = "Luna"
BOT_COLOR = 0x9B59B6   # Purple — Luna's signature colour
