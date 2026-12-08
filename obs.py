import json
import os
import time
from pathlib import Path

LOG = Path(os.getenv("APPOPS_LOG", Path(__file__).parent / "data" / "logs" / "requests.jsonl"))


def write(entry):
    LOG.parent.mkdir(parents=True, exist_ok=True)
    entry["ts"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    with LOG.open("a") as f:
        f.write(json.dumps(entry) + "\n")


def read(limit=1000):
    if not LOG.exists():
        return []
    return [json.loads(l) for l in LOG.read_text().splitlines()[-limit:]]


def pct(vals, p):
    if not vals:
        return 0
    vals = sorted(vals)
    return vals[min(len(vals) - 1, int(len(vals) * p))]


def summary():
    rows = [r for r in read() if r["route"] != "/api/metrics"]
    lat = [r["latency_ms"] for r in rows]
    tool_counts = {}
    for r in rows:
        for t in r.get("tools", []):
            tool_counts[t] = tool_counts.get(t, 0) + 1
    hits = [r["hit_count"] for r in rows if "hit_count" in r]
    return {
        "requests": len(rows),
        "errors": sum(1 for r in rows if r["status"] >= 500),
        "refusals": sum(1 for r in rows if r.get("refused")),
        "latency_p50_ms": pct(lat, 0.5),
        "latency_p95_ms": pct(lat, 0.95),
        "avg_hits": round(sum(hits) / len(hits), 2) if hits else 0,
        "tool_calls": tool_counts,
        "recent": rows[-15:][::-1],
    }
