import json
import sys
import time
from pathlib import Path

import agent
import guardrails
import rag

ROOT = Path(__file__).parent
GOLDEN = ROOT / "data" / "evals" / "golden.json"
HISTORY = ROOT / "data" / "evals" / "history.jsonl"
PASS_AT = 0.9


def run():
    g = json.loads(GOLDEN.read_text())
    results = []

    for c in g["diagnosis"]:
        d = agent.diagnose(c["incident"])
        ok = (d["category"] == c["category"]
              and d["citations"] and d["citations"][0]["cite"].startswith(c["cite"])
              and all(k.lower() in (d["root_cause"] + str(d["evidence"])).lower() for k in c["keywords"]))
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
    run_ = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "score": round(score, 3), "passed": score >= PASS_AT,
            "suites": {k: {"pass": v[0], "total": v[1]} for k, v in suites.items()},
            "failed": [r for r in results if not r["ok"]]}
    HISTORY.open("a").write(json.dumps(run_) + "\n")
    return run_


def history(n=20):
    if not HISTORY.exists():
        return []
    return [json.loads(l) for l in HISTORY.read_text().splitlines()[-n:]]


if __name__ == "__main__":
    r = run()
    print(json.dumps(r, indent=1))
    sys.exit(0 if r["passed"] else 1)
