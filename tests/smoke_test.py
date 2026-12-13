#!/usr/bin/env python3
"""Smoke test for AppOps Desk API endpoints."""
import sys
import requests
import json

BASE = "http://127.0.0.1:8810"


def check_ui(html):
    """Verify basic UI elements."""
    assert "AppOps" in html or "appops" in html.lower(), "Missing app name"


def run_local():
    """Test local instance."""
    c = requests.Session()
    
    # Health check
    r = c.get(f"{BASE}/health")
    assert r.status_code == 200
    data = r.json()
    assert data.get("status") == "ok" or "status" in data
    
    # Real cluster status
    r = c.get(f"{BASE}/api/realcluster/status")
    assert r.status_code == 200
    status = r.json()
    print(f"Real cluster: {status.get('running')} (running: {status.get('running')})")
    
    # Incidents - should be real only
    r = c.get(f"{BASE}/api/incidents")
    assert r.status_code == 200
    incidents = r.json().get("incidents", [])
    print(f"Incidents: {len(incidents)}")
    
    # Check for real incidents (if detector is running)
    if len(incidents) > 0:
        real_ids = [i["id"] for i in incidents if i["id"].startswith("real-")]
        assert len(real_ids) > 0, "Expected real incident IDs"
        print(f"Real incidents: {len(real_ids)}")
        
        # Try to diagnose first real incident
        inc_id = real_ids[0]
        r = c.post(f"{BASE}/api/incidents/{inc_id}/diagnose")
        assert r.status_code == 200
        diag = r.json()
        print(f"Diagnosis {inc_id}: {diag.get('category')}")
        assert "category" in diag
        assert "root_cause" in diag
    
    # Search
    r = c.get(f"{BASE}/api/search", params={"q": "ImagePullBackOff"})
    assert r.status_code == 200
    hits = r.json().get("hits", [])
    print(f"Search hits: {len(hits)}")
    
    # RAG reindex
    r = c.post(f"{BASE}/api/reindex")
    assert r.status_code == 200
    print(f"RAG docs: {r.json().get('docs')}")
    
    print("✅ Smoke test passed")


if __name__ == "__main__":
    try:
        run_local()
    except AssertionError as e:
        print(f"❌ Smoke test failed: {e}", file=sys.stderr)
        sys.exit(1)
    except Exception as e:
        print(f"❌ Smoke test error: {e}", file=sys.stderr)
        sys.exit(1)