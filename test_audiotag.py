"""Voice links carry the web chat's audio tag (owner 2026-11-30: an mp3 the
web chat uploads shows a player; the bots' links did not)."""
from utils.irc_bridge import IRCBridge

fails = 0
def check(name, ok, detail=""):
    global fails
    fails += 0 if ok else 1
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}{'' if ok else ' — ' + str(detail)}")

b = IRCBridge.__new__(IRCBridge)
sent = []
b._raw = sent.append
clip = {"url": "https://kiwiirc.hybridirc.com/files/abc/voice.mp3", "size": 12, "type": "audio/mpeg"}
b._say_audio("#batcave", "🔊 megha " + clip["url"], clip)
check("no tag before the server ACKs message-tags", sent[-1].startswith("PRIVMSG #batcave :"), sent[-1])

b._follow_on = False
try:
    b._handle_line(":cloud.hybridirc.com CAP Andromeda ACK :server-time message-tags")
except Exception:  # the partial bridge stops later in the handler; the ACK is read first
    pass
check("ACK of message-tags is noticed", getattr(b, "_cap_tags", False))
b._say_audio("#batcave", "🔊 megha " + clip["url"], clip)
check("the audio tag rides in front of the PRIVMSG",
      sent[-1].startswith('@+kiwiirc.com/fileuploader={"size":12,"type":"audio/mpeg"} PRIVMSG #batcave :🔊 megha https://'),
      sent[-1])
check("tag value has no spaces or semicolons (IRCv3 escaping)", " " not in sent[-1].split(" PRIVMSG")[0] and ";" not in sent[-1].split(" PRIVMSG")[0])

# Tags are stripped BEFORE the INVITE check, or a tagged INVITE is never seen.
followed = []
b._follow_on = True
b.is_trusted = lambda n: True
b.is_one_of_ours = lambda n: False
b.follow_add = followed.append
b._handle_line("@msgid=1~2 :Vikram!u@h INVITE Andromeda :#games")
check("a tagged INVITE from a trusted user is followed", followed == ["#games"], followed)

print("ALL PASS" if not fails else f"{fails} FAILED")
raise SystemExit(1 if fails else 0)
