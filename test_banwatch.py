"""Real ban lists, 2026-12-22: does a ban mean us? Must-catch and must-not-catch."""
import sys
from utils.banwatch import ban_hits, banned_us
fails = 0
def c(n, ok, d=""):
    global fails
    fails += 0 if ok else 1
    print(f"  [{'PASS' if ok else 'FAIL'}] {n}{'' if ok else ' — ' + str(d)}")
me = {"nick": "Riya_K42", "ident": "webchat", "host": "abc.def.20.40.IP", "realname": "Kiwi IRC User",
      "old_hosts": ["Sat.Chit.Ananda", "Keeping.The.Night.Company", "Got.My.Eyes.OnU", "Just.Here.For.Fun"],
      "accounts": ["Andromeda"], "channels": ["#batcave", "#allindiachat.com"]}
for m in ["*!*@Got.My.Eyes.OnU", "j:#allindiachat.com", "~a:Andromeda", "*!*@abc.def.20.40.IP", "Riya_K42!*@*"]:
    c(f"means us: {m}", ban_hits(m, me))
for m in ["*!*@Some.Other.Vhost", "G:IN", "m:U:G:IN", "Rude_Nick_99!*@*", "j:#india", "~a:Vampire", "*!*@aaa1bb.ccc2.dddd.11e1.0000.IP"]:
    c(f"not us: {m}", not ban_hits(m, me), ban_hits(m, me))
c("#england's list finds the room ban", banned_us(["G:IN", "j:#allindiachat.com"], me))
print(f"\n{fails} FAILED" if fails else "\nALL PASS"); sys.exit(1 if fails else 0)
