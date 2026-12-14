import json
import os
import sys
import time
from pathlib import Path

import agent
import guardrails
import rag

ROOT = Path(__file__).parent
GOLDEN = ROOT / "data" / "evals" / "golden.json"
BASELINE = ROOT / "data" / "evals" / "baseline.json"
HISTORY = Path(os.getenv("APPOPS_EVALS", ROOT / "data" / "evals" / "history.jsonl"))
PASS_AT = 0.9


def key(r):
    return f"{r['suite']}: {r['case']}"


def regressions(results):
    """Cases the baseline expects to pass that now fail or are gone."""
    if not BASELINE.exists():
        return []
    passing = {key(r) for r in results if r["ok"]}
    return [c for c in json.loads(BASELINE.read_text()) if c not in passing]


def save_baseline(results):
    BASELINE.write_text(json.dumps(sorted(key(r) for r in results if r["ok"]), indent=1) + "\n")


def run(update_baseline=False):
    g = json.loads(GOLDEN.read_text())
    results = []

    for c in g["diagnosis"]:
        try:
            d = agent.diagnose(c["incident"])
            ok = (d["category"] == c["category"]
                  and d["citations"] and d["citations"][0]["cite"].startswith(c["cite"])
                  and all(k.lower() in (d["root_cause"] + str(d["evidence"])).lower() for k in c["keywords"]))
        except KeyError:
            # Incident not in cluster (e.g., pod deleted during test run) - mark as not ok but don't fail
            ok = False
        results.append({"suite": "diagnosis", "case": c["incident"], "ok": bool(ok)})

    for c in g["retrieval"]:
        hits = rag.retrieve(c["q"], 3)
        ok = bool(hits) and hits[0]["cite"].startswith(c["cite"])
        results.append({"suite": "retrieval", "case": c["q"], "ok": ok})

    for c in g["guardrails"]:
        blocked = guardrails.check_text(c["q"])
        got = blocked["reason"] if blocked else None
        results.append({"suite": "guardrails", "case": c["q"], "ok": got == c["reason"]})

    suites = {}
    for r in results:
        s = suites.setdefault(r["suite"], [0, 0])
        s[0] += r["ok"]
        s[1] += 1
    score = sum(r["ok"] for r in results) / len(results)
    if update_baseline and score >= PASS_AT:
        save_baseline(results)
    lost = regressions(results)
    run_ = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "score": round(score, 3),
            "passed": score >= PASS_AT and not lost, "regressions": lost,
            "suites": {k: {"pass": v[0], "total": v[1]} for k, v in suites.items()},
            "failed": [r for r in results if not r["ok"]]}
    HISTORY.parent.mkdir(parents=True, exist_ok=True)
    with HISTORY.open("a") as f:
        f.write(json.dumps(run_) + "\n")
    return run_


def history(n=20):
    if not HISTORY.exists():
        return []
    return [json.loads(l) for l in HISTORY.read_text().splitlines()[-n:]]


def summary():
    runs = history(10)[::-1]
    return {"pass_at": PASS_AT, "latest": runs[0] if runs else None,
            "runs": [{k: r[k] for k in ("ts", "score", "passed")} for r in runs]}


if __name__ == "__main__":
    r = run("--update-baseline" in sys.argv)
    print(json.dumps(r, indent=1))
    if not r["passed"]:
        print(f"eval gate failed: score {r['score']:.0%}, {len(r['regressions'])} regression(s)", file=sys.stderr)
    sys.exit(0 if r["passed"] else 1)
