import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import tools


def test_allowlist_only():
    for bad in ("kubectl_delete", "exec", "get_secrets", "rm"):
        try:
            tools.call_tool(bad, "inc-101")
            raise AssertionError(bad)
        except PermissionError:
            pass


def test_tools_return_synthetic_state():
    assert tools.call_tool("get_logs", "inc-101")["lines"][-1].startswith("FATAL")
    assert tools.call_tool("get_endpoints", "inc-107")["addresses"] == []
    assert tools.call_tool("get_pvc", "inc-105")[0]["status"] == "Pending"
    assert "note" in tools.call_tool("get_logs", "inc-103")
    assert len(tools.call_tool("list_pods", "inc-102")) == 2


def test_unknown_incident_and_pod():
    for fn in (lambda: tools.call_tool("list_pods", "nope"),
               lambda: tools.call_tool("get_logs", "inc-101", pod="other")):
        try:
            fn()
            raise AssertionError
        except KeyError:
            pass


if __name__ == "__main__":
    test_allowlist_only()
    test_tools_return_synthetic_state()
    test_unknown_incident_and_pod()
    print("tools ok")
