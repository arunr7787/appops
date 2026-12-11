"""Thumbs on answers. One line per vote; the latest line for an id wins."""
import json
import os
import secrets
import time
from pathlib import Path

FILE = Path(os.getenv("APPOPS_FEEDBACK", Path(__file__).parent / "data" / "feedback.jsonl"))


def votes():
    if not FILE.exists():
        return {}
    rows = (json.loads(l) for l in FILE.read_text().splitlines())
    return {r["id"]: r for r in rows}


def record(kind, ref, vote, fid=None):
    if fid:
        old = votes().get(fid)
        if not old:
            raise KeyError(fid)
        kind, ref = old["kind"], old["ref"]
    entry = {"id": fid or secrets.token_hex(8), "kind": kind, "ref": ref, "vote": vote,
             "ts": time.strftime("%Y-%m-%dT%H:%M:%S")}
    FILE.parent.mkdir(parents=True, exist_ok=True)
    with FILE.open("a") as f:
        f.write(json.dumps(entry) + "\n")
    return entry


def summary():
    rows = sorted(votes().values(), key=lambda r: r["ts"], reverse=True)
    down = [r for r in rows if r["vote"] == "down"]
    return {"up": len(rows) - len(down), "down": len(down),
            "recent_down": [{k: r[k] for k in ("ts", "kind", "ref")} for r in down[:5]]}
