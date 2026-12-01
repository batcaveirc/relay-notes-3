"""Andromeda never says the same thing twice (owner's chat 2026-12-01: Urvi51
repeated two lines three times in two minutes). Real lines from that chat."""
import sys
from utils.repeat import is_repeat, trim
from utils.irc_bridge import _names_someone

fails = 0
def c(name, ok, d=""):
    global fails
    fails += 0 if ok else 1
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}{'' if ok or not d else ' — ' + d}")

L = ['Haha, Vikram, aap toh sharoomat krelete ho! Itni jaldi admit kr di? Bichari Emma34 ko kya kehoge, "woh toh bas ek dost thi"? 😏',
     'Arre yaar, "sharoomat" toh batao na? Main toh Vikram ke liye kamaal ka fayda nikal rahi hoon! 😉 Sharoomat matlab toh "ego boost" hai na, save kar rahi hoon aapki!']
c("the same joke again, word for word", is_repeat('Haha, Vikram, itni jaldi admit kr di? Bichari Emma34 ko kya kehoge, "woh toh bas ek dost thi"? 😏', L))
c("a repeat glued to something new is still a repeat",
  is_repeat('Arre yaar, "sharoomat" toh batao na? Main toh aapki ego boost kar rahi hoon! Sharoomat matlab toh "ego boost" hai na, save kar rahi hoon aapki ego! 😉', L))
c("a repeat in a fancy font is still a repeat", is_repeat("Itni jaldi admit kr di? Bichari Emma34 ko kya kehoge", ["𝐈𝐭𝐧𝐢 jaldi admit kr di? Bichari Emma34 ko kya kehoge"]))
for fresh in ["haha acha", "chal theek hai, chai pe milte hain", "lol idk, made that up tbh", "traffic was insane today yaar"]:
    c(f"a new line is fine: {fresh}", not is_repeat(fresh, L))
long = "Haha, Vikram, true that! But I'm sure with such a strong crew, you don't need to worry about a thing. What's on your mind today, boss? Besides the usual mischief, of course!"
c("an overlong reply is cut at a sentence end", len(trim(long, 24).split()) <= 24 and trim(long, 24).endswith("thing."), trim(long, 24))
o = {"maverickspirit90", "m2m_real_meet", "emma34"}
c('"spirit …" is talking to MaverickSpirit90, not to her', _names_someone({"spirit", "sharoomat", "kya", "hota"}, o))
c('"for real tho" names nobody', not _names_someone({"for", "real", "tho"}, o))
print(f"\n{fails} FAILED" if fails else "\nALL PASS"); sys.exit(1 if fails else 0)
