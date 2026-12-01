"""Hindi / Hinglish detection for the voice (utils/lang.py). Real lines from
#batcave (Discord record 16-30 Nov), both directions: Hinglish gets the Hindi
voice, English must not."""
import sys
from utils.lang import is_hindi

MUST_CATCH = [
    "Yeh toh mai direct dekh sakta hu", "Nhi bhai.  Just bhi ghar pouncha hu",
    "hissar ka naam meaning kya hota", "But yeh restart hote bhul jayega", "Jab tak hai dumm",
    "Vikram aap kahan tai", "johnny hai idhar", "kya chal rha", "Mai abhi vpn use kyu nhi kar pa eha",
    "Register marriage karne wale ho tum lucifer?", "aaj bhai broody hai", "uk ka news", "Kuchh dikha nahi rha koi",
    "रोमांटिक और इंटिमेट रिश्ते में दिलचस्पी रखती हैं?", "Haan rehne do", "Yeh kon hai",
]
MUST_NOT = [
    "I love the choice of songs. Thank you", "Hi vikram", "hi", "ya", "how are u", "H r u dear", "H ru babe",
    "did you meet her", "must be late in the uk", "what would u like chatting bout", "Cant use voice",
    "This is a room for decent people", "do you do voice chat ruchi ?", "i bet u waiting for doomsday",
    "and claude is majorly for coding and automation for chat chatgpt it way better", "pls be fast",
]
fails = 0
for l in MUST_CATCH:
    if not is_hindi(l):
        fails += 1; print(f"  [FAIL] missed Hinglish: {l}")
for l in MUST_NOT:
    if is_hindi(l):
        fails += 1; print(f"  [FAIL] English taken for Hindi: {l}")
print(f"  {len(MUST_CATCH)} Hinglish caught, {len(MUST_NOT)} English left alone" if not fails else "")
print(f"\n{fails} FAILED" if fails else "\nALL PASS"); sys.exit(1 if fails else 0)
