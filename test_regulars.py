"""She already knows the regulars (utils/regulars.py): by nick, and by the same
name with other digits; nothing for strangers; bad JSON never breaks her."""
import importlib, json, os, sys
fails = 0
def c(n, ok, d=""):
    global fails
    fails += 0 if ok else 1
    print(f"  [{'PASS' if ok else 'FAIL'}] {n}{'' if ok or not d else ' — ' + d}")
os.environ["USER_NOTES"] = json.dumps({"maverickspirit": "mixes English and Hinglish; very short lines", "vikram": "types in lowercase"})
import utils.regulars as r
c("a regular is known", "lowercase" in r.prompt_line("Vikram"))
c("…under a changed number too (MaverickSpirit90)", "very short lines" in r.prompt_line("MaverickSpirit90"))
c("a stranger gets nothing", r.prompt_line("newguy123") == "")
c("the prompt says not to recite it", "never recite" in r.prompt_line("vikram"))
os.environ["USER_NOTES"] = "not json"; importlib.reload(r)
c("broken notes never break a reply", r.prompt_line("vikram") == "")
print(f"\n{fails} FAILED" if fails else "\nALL PASS"); sys.exit(1 if fails else 0)
