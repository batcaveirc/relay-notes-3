"""Cross-bot command test (owner, 2026-11-29: "make andromeda test darkclaw
commands and let darkclaw test andromeda command").

Both REAL bots connect to a fake IRC server on 127.0.0.1 — nothing reaches the
real network, so kick/ban/mass commands are safe to drive. Then:

  1. each bot's help is read as the owner, every section, to learn what it
     ADVERTISES;
  2. every advertised command is sent to the other bot FROM that bot's own
     identity (its nick and its real host), the way one bot typing to the
     other would arrive;
  3. anything that answers with silence is retried as the owner, so "ignores
     bots on purpose" is told apart from "broken";
  4. each bot must ignore the OTHER bot's prefix (",help" is not Andromeda's).

Silence is a failure. Exit status is the number of broken commands.

    python3 scripts/crossbots.py            (DarkClaw repo at ../batcave-vampire-live)
"""
from __future__ import annotations

import asyncio
import os
import pathlib
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
DC_DIR = pathlib.Path(os.getenv("DARKCLAW_DIR", ROOT.parent / "batcave-vampire-live"))
CHAN = "#batcave"
HOSTS = {"DarkClaw": "dc@Sat.Chit.Ananda", "Andromeda": "an@Keeping.The.Night.Company",
         "Vikram": "v@one.example"}
# Never driven: they end the process or take the bot out of the room, which
# would turn every later command into a false "silent".
NEVER = re.compile(r"^(quit|restart|die|reboot|reconnect|part|leave|ircpart|ircleave|nick|ircnick|"
                   r"unfollow|follow|mass|hardban|shutdown|exit)$")
WAIT = float(os.getenv("CROSS_WAIT", "1.6"))


class Server:
    """Just enough IRC: registration, one room, NAMES, PRIVMSG/NOTICE routing."""

    def __init__(self):
        self.srv = socket.socket()
        self.srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(5)
        self.port = self.srv.getsockname()[1]
        self.clients: dict[str, socket.socket] = {}
        self.members: list[str] = ["Vikram"]
        self.host: dict[str, str] = {}                        # nick -> user@host, set from USER
        self.sent: list[tuple[float, str, str]] = []          # (time, from-nick, line)
        self.lock = threading.Lock()
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while True:
            c, _ = self.srv.accept()
            threading.Thread(target=self._client, args=(c,), daemon=True).start()

    def write(self, c, line):
        try:
            c.sendall((line + "\r\n").encode())
        except OSError:
            pass

    def deliver(self, src, line, target):
        """Route a line FROM src: a room goes to every member but src."""
        with self.lock:
            if target.startswith("#"):
                for n, c in self.clients.items():
                    if n.lower() != src.lower():
                        self.write(c, line)
            else:
                c = self.clients.get(next((n for n in self.clients if n.lower() == target.lower()), ""))
                if c:
                    self.write(c, line)

    def forge(self, who, text, target=CHAN):
        """A line that arrives as if `who` (with their real host) typed it."""
        self.deliver(who, f":{who}!{self.hostof(who)} PRIVMSG {target} :{text}", target)

    def hostof(self, nick):
        return self.host.get(nick) or HOSTS.get(nick, nick.lower() + "@h")

    def nick_of(self, role):
        """Current nick of a bot, whatever rotation renamed it to."""
        want = HOSTS[role]
        return next((n for n, h in self.host.items() if h == want and n in self.clients), role)

    def _client(self, c):
        nick, buf = "?", b""
        c.settimeout(None)
        while True:
            try:
                d = c.recv(65536)
            except OSError:
                return
            if not d:
                return
            buf += d
            while b"\r\n" in buf or b"\n" in buf:
                sep = b"\r\n" if b"\r\n" in buf else b"\n"
                raw, buf = buf.split(sep, 1)
                line = raw.decode("utf-8", "replace")
                if not line:
                    continue
                with self.lock:
                    self.sent.append((time.time(), nick, line))
                cmd = line.split(" ", 1)[0].upper()
                if cmd == "NICK":
                    new = line.split(" ", 1)[1].lstrip(":").strip()
                    if nick == "?":
                        nick = new
                        with self.lock:
                            self.clients[nick] = c
                        self.write(c, f":srv 001 {nick} :Welcome")
                        self.write(c, f":srv 005 {nick} PREFIX=(qaohv)~&@%+ NICKLEN=30 :are supported")
                        self.write(c, f":srv 376 {nick} :End of MOTD")
                    else:
                        with self.lock:
                            self.clients[new] = self.clients.pop(nick, c)
                            if nick in self.host:
                                self.host[new] = self.host.pop(nick)
                        nick = new
                elif cmd == "USER":
                    ident = line.split(" ")[1]
                    self.host[nick] = HOSTS.get(ident, ident.lower() + "@h")
                elif cmd == "PING":
                    self.write(c, f":srv PONG srv :{line.split(' ', 1)[1].lstrip(':')}")
                elif cmd == "JOIN":
                    for room in line.split(" ", 1)[1].lstrip(":").split(","):
                        room = room.strip()
                        if room.lower() != CHAN:
                            continue
                        if nick not in self.members:
                            self.members.append(nick)
                        host = self.hostof(nick)
                        self.deliver("", f":{nick}!{host} JOIN {CHAN}", CHAN)
                        names = " ".join(("@" + m) for m in self.members)
                        self.write(c, f":srv 353 {nick} = {CHAN} :{names}")
                        self.write(c, f":srv 366 {nick} {CHAN} :End of NAMES")
                elif cmd in ("PRIVMSG", "NOTICE"):
                    m = re.match(r"^\S+\s+(\S+)\s+:?(.*)$", line)
                    if m:
                        self.deliver(nick, f":{nick}!{self.hostof(nick)} {cmd} {m.group(1)} :{m.group(2)}",
                                     m.group(1))
                elif cmd == "WHO":
                    self.write(c, f":srv 315 {nick} {line.split(' ')[1]} :End of WHO")

    def said_by(self, nick, since):
        with self.lock:
            return [l for t, n, l in self.sent if t >= since and n.lower() == nick.lower()
                    and l.split(" ", 1)[0].upper() in ("PRIVMSG", "NOTICE", "KICK", "MODE", "INVITE")]


def start_darkclaw(port, state):
    env = {**os.environ, "IRC_SERVER": "127.0.0.1", "IRC_PORT": str(port), "IRC_TLS": "off",
           "IRC_NICK": "DarkClaw", "IRC_CHANNEL": CHAN, "OWNERS": "Vikram", "SENTIENT_ON": "off",
           "GROQ_API_KEY": "", "GROQ_API_KEY_2": "", "FUN_ON": "on", "HOST_ROOMS": "off",
           "DAILY_TOPIC": "off", "AI_STATE_PATH": str(state / "dc-ai.json"), "BANLIST": "",
           "RECRUIT_ROOMS": "", "TRUST_BUS_CHANNEL": "", "NICKSERV_PASS": "", "IRC_NICKSERV_PASS": ""}
    log = open(state / "darkclaw.log", "w")
    return subprocess.Popen(["node", "action-bot.js"], cwd=DC_DIR, env=env, stdout=log, stderr=log)


def start_andromeda(port):
    os.environ.update({"IRC_SERVER": "127.0.0.1", "IRC_PORT": str(port), "IRC_NICK": "Andromeda",
                       "IRC_CHANNEL": CHAN, "LUNA_OWNERS_IRC": "vikram", "LUNA_HOST_ROOMS": "off",
                       "IRC_NICKSERV_PASS": "", "GROQ_API_KEY": ""})
    sys.path.insert(0, str(ROOT))
    import config
    config.IRC_SSL = False
    from utils.irc_bridge import IRCBridge

    loop = asyncio.new_event_loop()
    threading.Thread(target=loop.run_forever, daemon=True).start()

    class StubBot:
        guilds = []
        loop = None
        def get_channel(self, _): return None
        def get_cog(self, _): return None

    b = StubBot()
    b.loop = loop
    bridge = IRCBridge(b)
    bridge.start(loop)
    return bridge


def commands_from(lines, prefix):
    out = []
    pat = re.compile(r"(?<![\w%s])%s([a-z][a-z0-9]*)" % (re.escape(prefix), re.escape(prefix)))
    for l in lines:
        text = re.sub(r"\x03\d{0,2}(,\d{1,2})?|[\x02\x0f\x1d\x1f]", "", l.split(" :", 1)[-1])
        out += pat.findall(text)
    return list(dict.fromkeys(out))


def read_help(srv, bot, prefix, sections):
    lines = []
    for sec in sections:
        t = time.time()
        srv.forge("Vikram", f"{prefix}help{(' ' + sec) if sec else ''}")
        time.sleep(WAIT + 0.6)
        lines += srv.said_by(bot, t)
    return commands_from(lines, prefix)


def drive(srv, bot, prefix, cmds, sender):
    silent, answered = [], {}
    for cmd in cmds:
        t = time.time()
        srv.forge(sender, f"{prefix}{cmd}")
        time.sleep(WAIT)
        got = srv.said_by(bot, t)
        if got:
            answered[cmd] = got[0][:110]
        else:
            silent.append(cmd)
    return silent, answered


def main():
    state = pathlib.Path(tempfile.mkdtemp(prefix="crossbots-"))
    srv = Server()
    dc = start_darkclaw(srv.port, state)
    try:
        start_andromeda(srv.port)
        time.sleep(9)
        print(f"connected: {sorted(srv.clients)}  (logs in {state})")
        DC, AN = srv.nick_of("DarkClaw"), srv.nick_of("Andromeda")
        print(f"DarkClaw is {DC}, Andromeda is {AN}")
        if DC not in srv.clients or AN not in srv.clients:
            print("FAIL — a bot never connected")
            return 99
        # Owner switches on fun (DarkClaw) so the fun commands are live.
        srv.forge("Vikram", ",fun on"); time.sleep(1)

        dc_cmds = [c for c in read_help(srv, DC, ",", ["", "fun", "mods", "owner"]) if not NEVER.match(c)]
        an_cmds = [c for c in read_help(srv, AN, ".", ["", "all", "mod", "owner", "fun"]) if not NEVER.match(c)]
        print(f"DarkClaw advertises {len(dc_cmds)}: {' '.join(dc_cmds)}")
        print(f"Andromeda advertises {len(an_cmds)}: {' '.join(an_cmds)}")
        if not dc_cmds or not an_cmds:
            print("FAIL — a help listing came back empty")
            return 98

        broken = 0
        for bot, prefix, cmds, tester in ((DC, ",", dc_cmds, AN), (AN, ".", an_cmds, DC)):
            print(f"\n— {tester} tests {bot}'s commands —")
            silent, ok = drive(srv, bot, prefix, cmds, tester)
            print(f"  {len(ok)} answered {tester} directly")
            if silent:
                retry_silent, retry_ok = drive(srv, bot, prefix, silent, "Vikram")
                if retry_ok:
                    print(f"  ignore {tester} but answer the owner ({len(retry_ok)}): {' '.join(retry_ok)}")
                # The joke commands share a per-person cooldown, so one caller
                # cannot prove them all in a row. A fresh nick for each settles
                # whether it is a cooldown or a dead command.
                still = []
                for i, c in enumerate(retry_silent):
                    s2, ok2 = drive(srv, bot, prefix, [c], f"Tester{i}")
                    still += s2
                cool = [c for c in retry_silent if c not in still]
                if cool:
                    print(f"  cooldown only — answer a fresh caller ({len(cool)}): {' '.join(cool)}")
                for c in still:
                    print(f"  [FAIL] {prefix}{c} — silent for everyone")
                broken += len(still)
        # Each must ignore the other's prefix.
        for bot, foreign in ((AN, ",help"), (DC, ".help")):
            t = time.time()
            srv.forge("Vikram", foreign)
            time.sleep(WAIT + 0.5)
            got = srv.said_by(bot, t)
            mine = [l for l in got if "help" in l.lower()]
            ok = not mine
            print(f"  [{'PASS' if ok else 'FAIL'}] {bot} ignores {foreign}" + ("" if ok else f" — {mine[0][:100]}"))
            broken += 0 if ok else 1
        print(f"\n{broken} BROKEN" if broken else "\nALL ANSWER")
        return broken
    finally:
        dc.terminate()


if __name__ == "__main__":
    raise SystemExit(main())
