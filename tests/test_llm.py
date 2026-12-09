import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import agent
import llm


def test_no_key_is_rules_only():
    os.environ.pop("OPENAI_API_KEY", None)
    d = agent.diagnose("inc-101")
    assert d["mode"] == "rules" and "summary" not in d and "llm_note" not in d


def test_with_key_adds_summary_and_keeps_rules():
    os.environ["OPENAI_API_KEY"] = "test-key"
    seen = {}
    llm._call = lambda msgs: seen.update(msgs=msgs) or "Missing key breaks startup [crashloop#0]."
    d = agent.diagnose("inc-101")
    assert d["mode"] == "llm+rules" and d["summary"].endswith("[crashloop#0].")
    assert d["category"] == "crashloop" and d["fix_plan"]
    prompt = seen["msgs"][1]["content"]
    assert "PAYMENTS_DB_HOST" in prompt and "test-key" not in prompt


def test_llm_failure_falls_back_honestly():
    os.environ["OPENAI_API_KEY"] = "test-key"

    def boom(msgs):
        raise TimeoutError()

    llm._call = boom
    d = agent.diagnose("inc-103")
    assert d["mode"] == "rules" and "unavailable" in d["llm_note"] and "TimeoutError" in d["llm_note"]
    assert d["root_cause"] and d["citations"]


if __name__ == "__main__":
    test_no_key_is_rules_only()
    test_with_key_adds_summary_and_keeps_rules()
    test_llm_failure_falls_back_honestly()
    os.environ.pop("OPENAI_API_KEY", None)
    print("llm ok")
