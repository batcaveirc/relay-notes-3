"""Is a line Hindi / Hinglish? Picks the voice for a clip (owner, 2026-12-01:
Wit.ai has no Hindi voice, so Hindi and Hinglish go to edge-tts's Hindi voice).

Hindi script decides at once. Roman-script Hinglish is matched on whole
words that are Hindi and never ordinary English — "to", "ho", "ki", "main",
"bus", "hi", "ya" are left out because English uses them. Validated both ways on real
room lines (test_lang.py)."""
import re

_DEVANAGARI = re.compile(r"[ऀ-ॿ]")
_HINGLISH = frozenset("""
hai hain hu hoon tha thi tum itni der nahi nhi nahin kya kyu kyun kyon kaise kaisa kaisi kaun kab kahan kidhar
yaar yar arre arey acha accha achha theek thik bhai behen didi bhaiya ji haan han haa matlab
mera meri mere tera teri tere tumhara tumhari aap apna apni hum humko mujhe mujhko tujhe tumhe tumko usko isko
kar karo karna karta karti kare kiya kiye raha rahi rahe gaya gayi gaye aaja aao chal chalo chalte
bol bolo bolna bata batao dekh dekho suno sun samjha samjhi pata maine tune humne
bahut bohot bhut zyada thoda kuch sab sabko kabhi abhi phir fir wala wali wale bilkul sach jhoot
aaj kal parso subah raat din khana pani ghar dost pyaar dil
kyunki lekin magar aur toh bhi sirf wahi yahi waha yaha
ka ke ko se ne mein mai yeh ye woh wo koi jab tak hota hoti hoga hogi hoge ek maa naam haal hn
jaldi jldi idhar udhar jahan kaha wahan yahan uth gya gyi jayega jayegi dega degi karne karke kuchh
nai na bas aisa aise aesi waisa kitna kitni pehle baad sath saath liye wajah
""".split())
_WORD = re.compile(r"[a-z]+")


def is_hindi(text: str) -> bool:
    t = str(text or "")
    if _DEVANAGARI.search(t):
        return True
    words = _WORD.findall(t.lower())
    if not words:
        return False
    hits = sum(1 for w in words if w in _HINGLISH)
    return hits >= 2 or (hits >= 1 and len(words) <= 4)
