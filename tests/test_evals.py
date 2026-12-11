import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import evals


def tmp(name):
    return Path(tempfile.mkdtemp()) / name


def test_golden_set_passes():
    evals.HISTORY = tmp("history.jsonl")
    r = evals.run()
    assert r["score"] == 1.0, r["failed"]
    assert set(r["suites"]) == {"diagnosis", "retrieval", "guardrails"}
    assert evals.history()[-1]["score"] == r["score"]


def test_gate_fails_on_regression():
    evals.HISTORY = tmp("history.jsonl")
    real = evals.BASELINE
    try:
        evals.BASELINE = tmp("baseline.json")
        assert evals.run(update_baseline=True)["passed"]
        cases = json.loads(evals.BASELINE.read_text())
        assert cases == json.loads(real.read_text())
        evals.BASELINE.write_text(json.dumps(cases + ["retrieval: dropped case"]))
        r = evals.run()
        assert r["score"] == 1.0 and not r["passed"]
        assert r["regressions"] == ["retrieval: dropped case"]
        s = evals.summary()
        assert s["latest"] == r and [x["passed"] for x in s["runs"]] == [False, True]
    finally:
        evals.BASELINE = real


if __name__ == "__main__":
    test_golden_set_passes()
    test_gate_fails_on_regression()
    print("evals ok")
