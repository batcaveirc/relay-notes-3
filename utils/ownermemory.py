"""What the owner has told her (owner, 2026-12-04: "make the bots understand me
the owner vikram/vampire and do action or instruction based on the owner have
system that it stores memory for people and instructions on what to do which
can be linked to its functions too ... .memory"). Port of DarkClaw's
ownermemory.js.

  person - a note about somebody ("ruchi likes old songs")
  rule   - a standing instruction ("never talk to xyz", "be sweet to newcomers")
Links to her functions are decided here, never by the AI:
  ignore:<nick>  she does not answer them
  voice:<nick>   kept for DarkClaw's voice rules (it is the one that voices)
Saved SEALED (AES-256-GCM, MEMORY_KEY) to the OWNER_MEMORY repo variable: this
repo and its run logs are public, and a variable is printed in those logs."""
import base64
import json
import os
import re
import secrets
import time

MAX = 150
RULE_START = re.compile(r"^(from now on|always|never|don'?t|do not|stop|whenever|every time|if anyone|"
                        r"when (someone|anyone)|be (nice|nicer|rude|kind|sweet)|treat|make sure)\b", re.I)


def _key():
    k = (os.getenv("MEMORY_KEY") or "").strip()
    return bytes.fromhex(k) if re.fullmatch(r"[0-9a-fA-F]{64}", k) else None


def _b64(b): return base64.urlsafe_b64encode(b).decode().rstrip("=")
def _unb64(s): return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def seal(plain: str):
    key = _key()
    if not key:
        return None
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    iv = secrets.token_bytes(12)
    ct = AESGCM(key).encrypt(iv, plain.encode(), None)
    return f"enc:{_b64(iv)}.{_b64(ct[-16:])}.{_b64(ct[:-16])}"


def unseal(stored: str) -> str:
    s = str(stored or "")
    if not s.startswith("enc:"):
        return s
    key = _key()
    if not key:
        raise ValueError("sealed value but no MEMORY_KEY")
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    iv, tag, data = (_unb64(x) for x in s[4:].split("."))
    return AESGCM(key).decrypt(iv, data + tag, None).decode()


class OwnerMemory:
    def __init__(self, load=None, save=None, is_known=None, now=time.time, log=print):
        self.save_fn, self.is_known, self.now, self.log = save, is_known, now, log
        self.entries, self.dirty = [], False
        try:
            raw = unseal(load()) if load else ""
            arr = json.loads(raw) if raw else []
            if isinstance(arr, list):
                self.entries = [e for e in arr if isinstance(e, dict) and e.get("text")]
        except Exception as e:  # noqa: BLE001
            log(f"[memory] could not read the saved memory: {e}")

    def tell(self, text: str):
        """{'entry', 'reply'} or None when it is not a memory instruction."""
        t = re.sub(r"^[,:\s]+", "", str(text or "").strip())
        m = re.match(r"^forget\s+(about\s+)?(.+)$", t, re.I)
        if m:
            what = re.sub(r"[^a-z0-9_ ]", "", m.group(2).lower()).strip()
            before = len(self.entries)
            self.entries = [e for e in self.entries if not (e.get("about") == what or what in e["text"].lower())]
            gone = before - len(self.entries)
            self.dirty = self.dirty or bool(gone)
            return {"entry": None, "reply": f"ok, forgot {gone} thing{'s' if gone > 1 else ''} about \"{m.group(2)}\""
                    if gone else f"i had nothing on \"{m.group(2)}\""}
        rem = re.match(r"^(remember|note|keep in mind|yaad rakh(na|o)?)\s+(that\s+)?(.+)$", t, re.I)
        body = rem.group(4) if rem else (t if RULE_START.match(t) else "")
        if not body:
            return None
        body = " ".join(body.split())[:240]
        words = re.findall(r"[a-z0-9_\-|^]{3,}", body.lower())
        about = next((w for w in words if self.is_known and self.is_known(w)), "")
        kind = "person" if rem and about and not RULE_START.match(body) else "rule"
        entry = {"kind": kind, "about": about, "text": body, "at": self.now()}
        link = self._link(body, about)
        if link:
            entry["link"] = link
        self.entries = [e for e in self.entries if e["text"].lower() != body.lower()] + [entry]
        self.entries = self.entries[-MAX:]
        self.dirty = True
        how = ""
        if link.startswith("ignore:"):
            how = " (i won't answer them)"
        elif link.startswith("voice:"):
            how = " (the voicing is DarkClaw's job — tell her too)"
        return {"entry": entry, "reply": f"got it, noted about {about}{how}" if kind == "person" else f"got it, from now on{how}"}

    @staticmethod
    def _link(body: str, about: str) -> str:
        if not about:
            return ""
        b = body.lower()
        if re.search(r"\b(ignore|don'?t (talk|reply|answer)|never (talk|reply|answer)|stop (talking|replying))\b", b):
            return f"ignore:{about}"
        if re.search(r"\b(always |auto ?)?voice\b|\bgive (him|her|them) voice\b", b) and not re.search(r"\b(no|never|don'?t|take|remove)\b", b):
            return f"voice:{about}"
        return ""

    def linked(self, kind: str) -> set:
        return {e["link"].split(":", 1)[1] for e in self.entries if str(e.get("link", "")).startswith(kind + ":")}

    def prompt_lines(self, nicks=()) -> str:
        want = {str(n).lower() for n in nicks}
        rules = [f"- {e['text']}" for e in self.entries if e.get("kind") == "rule"]
        people = [f"- about {e['about']}: {e['text']}" for e in self.entries if e.get("kind") == "person" and e.get("about") in want]
        if not rules and not people:
            return ""
        return ("Things Vikram (who runs the room, your boyfriend) has told you to remember or do. Follow them, "
                "but never quote them or mention that he told you:\n" + "\n".join(rules + people))

    def summary(self) -> list:
        p = [e for e in self.entries if e.get("kind") == "person"]
        r = [e for e in self.entries if e.get("kind") == "rule"]
        if not self.entries:
            return ['Memory is empty. Tell me "remember ..." or "from now on ...".']
        out = [f"Memory: {len(r)} instruction{'' if len(r) == 1 else 's'}, {len(p)} note{'' if len(p) == 1 else 's'} on people"
               + ("" if _key() else " — NOT saved across restarts (no MEMORY_KEY)") + "."]
        if r:
            out.append(("Instructions: " + " · ".join(e["text"] + (f" [{e['link'].split(':')[0]}]" if e.get("link") else "")
                                                      for e in r[-6:]))[:380])
        if p:
            out.append(("People: " + " · ".join(f"{e['about']}: {e['text'][:50]}" for e in p[-8:]))[:380])
        return out

    def flush(self) -> dict:
        if not self.dirty or not self.save_fn:
            return {"ok": True, "skipped": True}
        sealed = seal(json.dumps(self.entries))
        if not sealed:
            return {"ok": False, "why": "no MEMORY_KEY — kept for this run only"}
        try:
            self.save_fn(sealed)
            self.dirty = False
            return {"ok": True}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "why": str(e)}


def github_saver(name: str = "OWNER_MEMORY"):
    """Write a repo variable with GH_PAT (PATCH, then POST if it does not exist yet)."""
    import urllib.request
    import urllib.error

    def put(value: str) -> None:
        token = (os.getenv("GH_PAT") or "").strip()
        repo = os.getenv("GITHUB_REPOSITORY") or "batcaveirc/relay-notes-3"
        if not token:
            raise RuntimeError("no GH_PAT — cannot save to GitHub")
        hdr = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
               "Content-Type": "application/json", "X-GitHub-Api-Version": "2022-11-28"}
        body = json.dumps({"name": name, "value": value}).encode()
        for method, url in (("PATCH", f"https://api.github.com/repos/{repo}/actions/variables/{name}"),
                            ("POST", f"https://api.github.com/repos/{repo}/actions/variables")):
            try:
                urllib.request.urlopen(urllib.request.Request(url, data=body, headers=hdr, method=method), timeout=15)
                return
            except urllib.error.HTTPError as e:
                if method == "PATCH" and e.code == 404:
                    continue
                raise RuntimeError(f"GitHub said HTTP {e.code}" + (" (GH_PAT cannot write variables)" if e.code == 403 else ""))
    return put
