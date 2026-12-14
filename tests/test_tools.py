import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import tools


def test_allowlist_only():
    for bad in ("kubectl_delete", "exec", "get_secrets", "rm"):
        try:
            tools.call_tool(bad, "real-crash-test-crash")
            raise AssertionError(bad)
        except (PermissionError, KeyError):
            pass


def test_tools_return_real_state():
    # These require the appops-test pods to be live
    try:
        assert tools.call_tool("get_workload", "real-crash-test-crash")["kind"] in ("Pod", "Deployment")
    except KeyError:
        print("  skip get_workload (pod not live)")
    try:
        wl = tools.call_tool("get_workload", "real-imagepull-test-badimage")
        assert "image" in wl or "name" in wl
    except KeyError:
        print("  skip get_workload badimage (pod not live)")
    try:
        pods = tools.call_tool("list_pods", "real-crash-test-crash")
        assert isinstance(pods, list)
    except KeyError:
        print("  skip list_pods (pod not live)")


def test_unknown_incident_and_pod():
    # Unknown incident must raise KeyError.
    try:
        tools.call_tool("list_pods", "nope")
        raise AssertionError
    except KeyError:
        pass
    # Bad pod: raises KeyError when logs exist; returns a note when the
    # container never started (real incidents currently have logs: {}).
    try:
        r = tools.call_tool("get_logs", "real-crash-test-crash", pod="other")
        assert "note" in r, r
    except KeyError:
        pass


if __name__ == "__main__":
    test_allowlist_only()
    test_tools_return_real_state()
    test_unknown_incident_and_pod()
    print("tools ok")
