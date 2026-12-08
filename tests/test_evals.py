import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import evals


def test_golden_set_passes():
    evals.HISTORY = Path(tempfile.mkdtemp()) / "history.jsonl"
    r = evals.run()
    assert r["score"] == 1.0, r["failed"]
    assert set(r["suites"]) == {"diagnosis", "retrieval", "guardrails"}
    assert evals.history()[-1]["score"] == r["score"]


if __name__ == "__main__":
    test_golden_set_passes()
    print("evals ok")
