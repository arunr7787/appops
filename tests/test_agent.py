import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import agent

EXPECT = {"inc-101": ("crashloop", "crashloop#"), "inc-102": ("oom", "oomkilled#"),
          "inc-103": ("imagepull", "imagepull#"), "inc-104": ("probes", "probes#"),
          "inc-105": ("pvc-pending", "pvc-pending#"), "inc-106": ("sts-volume", "statefulset-volume#"),
          "inc-107": ("no-endpoints", "no-endpoints#")}


def test_each_incident_classified_and_cited():
    for iid, (cat, cite) in EXPECT.items():
        d = agent.diagnose(iid)
        assert d["category"] == cat, iid
        assert d["citations"][0]["cite"].startswith(cite), iid
        assert d["evidence"] and d["fix_plan"] and d["tools"]


def test_evidence_comes_from_tools():
    d = agent.diagnose("inc-107")
    assert "payment" in d["root_cause"] and "payments" in d["root_cause"]


if __name__ == "__main__":
    test_each_incident_classified_and_cited()
    test_evidence_comes_from_tools()
    print("agent ok")
