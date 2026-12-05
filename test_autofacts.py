"""Small things people say about themselves (owner, 2026-12-05: "auto remember
things that can help them communicate in better humanly way"). Real room lines,
both directions: what must be kept, and what must never be."""
import sys
from utils.autofacts import extract, Facts
fails = 0
def c(n, ok, d=""):
    global fails
    fails += 0 if ok else 1
    print(f"  [{'PASS' if ok else 'FAIL'}] {n}{'' if ok or not d else ' — ' + d}")
P = ["Lauren33", "Johnny", "Vikram", "emma34"]
KEEP = {"Chicha main Pakistan se hu": "from pakistan", "Hi I'm from India but settled in USA any one here in USA": "from india",
        "im from pune lol": "from pune", "i love biryani and chai": "likes biryani", "i am a nurse": "works as a nurse",
        "my favourite song is tum hi ho": "favourite song is tum hi ho", "i like pakistani drama more nowadays tanjina": "likes pakistani drama"}
for line, want in KEEP.items():
    c(f"kept: {line[:40]}", want in extract(line, P), str(extract(line, P)))
NEVER = ["I like Lauren better", "i love you emma34", "Vikram ne I love Johnny ka tatto bhi banwa diya hai",
         "as i am from IT background ,, may be i can hack", "I love bdsm", "I like getting humiliated , shamed",
         "i like how you add dots next to every lines", "i am 25 and from delhi", "i love sex"]
for line in NEVER:
    c(f"never: {line[:40]}", extract(line, P) == [], str(extract(line, P)))
f = Facts()
f.hear("ruchi", "im from pune"); f.hear("ruchi", "i live in mumbai")
c("a newer home replaces the old one", f.people["ruchi"] == ["from mumbai"], str(f.people))
c("it survives a restart", Facts(f.dumps()).people == f.people)
c("her prompt hears it only for the people in the line", "mumbai" in f.prompt_line(["Ruchi"]) and f.prompt_line(["zed"]) == "")
print(f"\n{fails} FAILED" if fails else "\nALL PASS"); sys.exit(1 if fails else 0)
