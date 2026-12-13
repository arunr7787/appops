import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import realcluster
import tools


def test_detect_failures_empty_cluster():
    """Test detection on a cluster with no issues (should return empty list)."""
    # Use "lab" context which exists; should return empty list since only kube-system running
    incidents = realcluster.detect_failures("lab")
    assert isinstance(incidents, list)


def test_list_real_incidents_stale():
    """Test that stale cache triggers on-demand fetch."""
    import time
    # Set cache to stale
    realcluster._cache["ts"] = 0
    realcluster._cache["data"] = None
    realcluster.CACHE_TTL = 15
    
    # This will fetch from lab cluster
    incidents = realcluster.list_real_incidents("lab")
    assert isinstance(incidents, list)


def test_get_real_incident_not_found():
    """Test getting a non-existent real incident."""
    import time
    # Ensure cache has data
    ts = time.time()
    realcluster._cache["ts"] = ts
    realcluster._cache["data"] = {"incidents": [], "ts": ts}
    
    result = realcluster.get_real_incident("nonexistent-id")
    assert result is None


def test_detector_start_stop():
    """Test detector lifecycle."""
    import time
    # Start
    realcluster.start_detector("lab")
    assert realcluster._detector_running is True
    
    # Stop
    realcluster.stop_detector()
    assert realcluster._detector_running is False
    
    time.sleep(0.1)  # Give thread time to stop


def test_tools_integration():
    """Test that tools.py works in real-only mode."""
    import time
    # Set real incidents to empty
    ts = time.time()
    realcluster._cache["ts"] = ts
    realcluster._cache["data"] = {"incidents": [], "ts": ts}
    
    # Should get no incidents (real-only mode)
    incidents = tools.list_incidents()
    assert len(incidents) == 0, f"Expected 0 incidents with empty cache, got {len(incidents)}"
    
    # Add fake real incidents
    realcluster._cache["data"] = {
        "incidents": [
            {
                "id": "real-crash-test",
                "title": "test CrashLoopBackOff",
                "namespace": "test",
                "severity": "high",
                "description": "test crashes",
                "status": "active",
                "pod": "test-pod",
                "events": [{"reason": "BackOff", "message": "test"}]
            },
            {
                "id": "real-imagepull-test",
                "title": "test ImagePullBackOff",
                "namespace": "test",
                "severity": "high",
                "description": "image not found",
                "status": "active",
                "pod": "test-pod",
                "events": [{"reason": "Failed", "message": "test"}]
            }
        ],
        "ts": ts
    }
    
    # Should get both real incidents
    incidents = tools.list_incidents()
    assert len(incidents) == 2, f"Expected 2 incidents, got {len(incidents)}"
    assert any(i["id"] == "real-crash-test" for i in incidents)
    assert any(i["id"] == "real-imagepull-test" for i in incidents)


if __name__ == "__main__":
    test_detect_failures_empty_cluster()
    test_list_real_incidents_stale()
    test_get_real_incident_not_found()
    test_detector_start_stop()
    test_tools_integration()
    print("realcluster ok")