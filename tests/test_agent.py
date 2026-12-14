"""Tests for agent diagnosis on live real incidents (requires the appops-test pods)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import agent
import tools

EXPECT = {"real-crash-test-crash": "crashloop", "real-imagepull-test-badimage": "imagepull"}


def test_real_incidents_classified_and_cited():
    for iid, cat in EXPECT.items():
        try:
            d = agent.diagnose(iid)
        except KeyError:
            print(f"  skip {iid} (pod not live)")
            continue
        assert d["category"] == cat, f"{iid}: {d['category']} != {cat}"
        assert d["citations"], f"{iid}: no citations"
        assert d["evidence"] and d["fix_plan"] and d["tools"], f"{iid}: empty fields"


def test_diagnosis_cache_populated_after_diagnose():
    iid = "real-crash-test-crash"
    try:
        agent.diagnose(iid)
    except KeyError:
        print("  skip cache test (pod not live)")
        return
    assert iid in agent._DIAGNOSIS_CACHE


if __name__ == "__main__":
    test_real_incidents_classified_and_cited()
    test_diagnosis_cache_populated_after_diagnose()
    print("agent ok")
