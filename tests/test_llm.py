import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import agent
import llm


def test_no_key_is_rules_only():
    os.environ.pop("OPENAI_API_KEY", None)
    try:
        d = agent.diagnose("real-crash-test-crash")
    except KeyError:
        print("  skip no-key test (pod not live)")
        return
    assert d["mode"] == "rules" and "summary" not in d and "llm_note" not in d


def test_with_key_adds_summary_and_keeps_rules():
    os.environ["OPENAI_API_KEY"] = "test-key"
    seen = {}
    llm._call = lambda msgs: seen.update(msgs=msgs) or "Missing key breaks startup [crashloop#0]."
    try:
        d = agent.diagnose("real-crash-test-crash")
    except KeyError:
        print("  skip llm+rules test (pod not live)")
        return
    assert d["mode"] == "llm+rules" and d["summary"].endswith("[crashloop#0].")
    assert d["category"] == "crashloop" and d["fix_plan"]
    prompt = seen["msgs"][1]["content"]
    assert "test-key" not in prompt


def test_llm_failure_falls_back_honestly():
    os.environ["OPENAI_API_KEY"] = "test-key"

    def boom(msgs):
        raise TimeoutError()

    llm._call = boom
    try:
        d = agent.diagnose("real-imagepull-test-badimage")
    except KeyError:
        print("  skip llm-failure test (pod not live)")
        return
    assert d["mode"] == "rules" and "unavailable" in d["llm_note"] and "TimeoutError" in d["llm_note"]
    assert d["root_cause"] and d["citations"]


if __name__ == "__main__":
    test_no_key_is_rules_only()
    test_with_key_adds_summary_and_keeps_rules()
    test_llm_failure_falls_back_honestly()
    os.environ.pop("OPENAI_API_KEY", None)
    print("llm ok")
