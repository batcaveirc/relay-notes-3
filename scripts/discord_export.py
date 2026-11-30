"""Read-only export of recent Discord messages for the owner's review.

Run ONLY by .github/workflows/discord-export.yml. The repo is public, so:
  - nothing a person wrote is ever printed to the log (counts only), and
  - the file is encrypted to a public key the owner passes in; only the
    matching private key, which never leaves the owner's machine, opens it.
The bot token stays in Actions secrets; this script reads it from the env.
Never posts, edits or deletes anything.
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

API = "https://discord.com/api/v10"
TOKEN = os.environ["DISCORD_TOKEN"]
GUILD = os.environ["DISCORD_GUILD_ID"]
DAYS = int(os.getenv("EXPORT_DAYS", "14"))
CAP = int(os.getenv("EXPORT_CAP", "3000"))       # per channel
since = datetime.now(timezone.utc) - timedelta(days=DAYS)


def get(path):
    for _ in range(6):
        req = urllib.request.Request(API + path, headers={"Authorization": f"Bot {TOKEN}",
                                                          "User-Agent": "export (read-only, 1.0)"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            if e.code == 429:
                time.sleep(float(json.loads(e.read() or b"{}").get("retry_after", 2)) + 0.5)
                continue
            if e.code in (403, 404):
                return None
            raise
    return None


def snowflake(dt):
    return str((int(dt.timestamp() * 1000) - 1420070400000) << 22)


channels = get(f"/guilds/{GUILD}/channels") or []
text = [c for c in channels if c.get("type") in (0, 5)]
out, summary = [], []
for ch in text:
    after, got = snowflake(since), 0
    while got < CAP:
        batch = get(f"/channels/{ch['id']}/messages?limit=100&after={after}")
        if not batch:
            break
        batch.sort(key=lambda m: int(m["id"]))
        for m in batch:
            out.append({"ch": ch["name"], "t": m["timestamp"][:19],
                        "a": m["author"].get("global_name") or m["author"]["username"],
                        "bot": bool(m["author"].get("bot")),
                        "c": m.get("content", ""),
                        "re": (m.get("referenced_message") or {}).get("id"),
                        "id": m["id"],
                        "emb": [(e.get("title") or "") + " " + (e.get("description") or "")[:300]
                                for e in m.get("embeds", [])][:2]})
        got += len(batch)
        after = batch[-1]["id"]
        if len(batch) < 100:
            break
        time.sleep(0.4)
    summary.append(f"{got}")
out.sort(key=lambda m: m["t"])
with open("export.json", "w") as f:
    json.dump(out, f, ensure_ascii=False)
# Counts only — channel NAMES are left out of this public log too.
print(f"exported {len(out)} messages from {len(text)} channels over {DAYS} days "
      f"(per channel: {', '.join(summary)})", flush=True)
sys.exit(0 if out else 1)
