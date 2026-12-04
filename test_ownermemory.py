"""What the owner tells her is remembered, linked, sealed and shown by .memory
(owner, 2026-12-04). Needs the cryptography package (requirements.txt)."""
import os, sys
os.environ["MEMORY_KEY"] = "a" * 64
from utils.ownermemory import OwnerMemory, seal, unseal
fails = 0
def c(n, ok, d=""):
    global fails
    fails += 0 if ok else 1
    print(f"  [{'PASS' if ok else 'FAIL'}] {n}{'' if ok or not d else ' — ' + d}")
known = {"ruchi", "shazzu", "xyz"}
saved = []
m = OwnerMemory(is_known=lambda w: w in known, save=saved.append, now=lambda: 5, log=lambda x: None)
c("'remember ruchi likes old songs' is a note about ruchi", m.tell("remember ruchi likes old songs")["entry"]["kind"] == "person")
c("'never talk to xyz' links to ignoring them", m.tell("never talk to xyz")["entry"]["link"] == "ignore:xyz" and "xyz" in m.linked("ignore"))
c("'be nice to newcomers' is a plain instruction", m.tell("be nice to newcomers")["entry"]["kind"] == "rule")
c("ordinary chat is not an instruction", m.tell("how are you babe") is None)
p = m.prompt_lines(["ruchi"])
c("her prompt gets the instructions and notes on who is in the line", "newcomers" in p and "old songs" in p)
c("…but not notes on people who are not", "old songs" not in m.prompt_lines(["zed"]))
c(".memory summarises it", m.summary()[0].startswith("Memory: 2 instructions, 1 note"), m.summary()[0])
m.flush()
c("it is saved SEALED, never readable in the public logs", saved and saved[0].startswith("enc:") and "ruchi" not in saved[0])
back = OwnerMemory(load=lambda: saved[0], is_known=lambda w: w in known, log=lambda x: None)
c("after a restart it is all still there", len(back.entries) == 3 and "xyz" in back.linked("ignore"))
c("'forget ruchi' forgets her", "forgot 1" in back.tell("forget ruchi")["reply"] and "old songs" not in back.prompt_lines(["ruchi"]))
c("sealing round-trips; a plain older value still reads", unseal(seal("hello")) == "hello" and unseal("[1]") == "[1]")
print(f"\n{fails} FAILED" if fails else "\nALL PASS"); sys.exit(1 if fails else 0)
