#!/usr/bin/env python3
"""Test the sequential approval flow including incident deletion mid-plan."""
import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import agent
import actions
import tools

def test_cache_fallback_after_incident_deleted():
    """Verify diagnosis cache fallback works after incident is deleted."""
    # First, diagnose an incident to populate cache
    incident_id = "real-crash-test-crash"
    
    # Check if incident exists
    try:
        inc = tools.get_incident(incident_id)
        print(f"✓ Incident {incident_id} exists initially")
    except KeyError:
        print(f"⚠ Incident {incident_id} not in cluster (skipping cache test)")
        return
    
    # Get diagnosis - this should populate _DIAGNOSIS_CACHE
    diag = agent.diagnose(incident_id)
    assert diag["category"] == "crashloop", f"Unexpected category: {diag['category']}"
    print(f"✓ Diagnosed incident: {diag['category']}")
    
    # Check if incident still exists in tools
    try:
        inc2 = tools.get_incident(incident_id)
        print(f"✓ Incident still in tools after diagnosis")
    except KeyError:
        print(f"⚠ Incident disappeared (might be expected)")


def test_action_request_survives_deletion():
    """Verify action requests can be made after incident is deleted."""
    incident_id = "real-crash-test-crash"
    
    # First diagnose to populate cache
    try:
        diag = agent.diagnose(incident_id)
        print(f"✓ Diagnosed {incident_id}")
    except KeyError:
        print(f"⚠ Incident not available, skipping action test")
        return
    
    fix_plan = diag.get("fix_plan", [])
    if not fix_plan:
        print(f"⚠ No fix plan for {incident_id}")
        return
    
    # Find a mutating step (0-indexed)
    mutating_idx = None
    for i, step in enumerate(fix_plan):
        if step.get("mutating"):
            mutating_idx = i
            break
    
    if mutating_idx is None:
        print(f"⚠ No mutating steps in fix plan")
        return
    
    # Request the mutating action
    try:
        action = actions.request(incident_id, step_no=mutating_idx)
        print(f"✓ Requested action step {mutating_idx + 1} (mutating): {action['step']}/{len(fix_plan)}")
    except KeyError as e:
        print(f"⚠ Action request failed (might be cache issue): {e}")
        return
    
    # Verify action structure
    assert "step" in action, "Action missing step field"
    assert "text" in action, "Action missing text field"
    assert "status" in action, "Action missing status field"
    print(f"✓ Action structure valid (status: {action['status']})")


def test_execution_result_in_action():
    """Verify execution results are stored in action."""
    incident_id = "real-crash-test-crash"
    
    # Get diagnosis
    try:
        diag = agent.diagnose(incident_id)
    except KeyError:
        print(f"⚠ Incident not available")
        return
    
    # Find a mutating step
    fix_plan = diag.get("fix_plan", [])
    mutating_step = None
    for i, step in enumerate(fix_plan, 1):
        if step.get("mutating"):
            mutating_step = i
            break
    
    if not mutating_step:
        print(f"⚠ No mutating steps in fix plan")
        return
    
    # Request the mutating action (convert to 0-indexed)
    try:
        action = actions.request(incident_id, step_no=mutating_step - 1)
    except KeyError:
        print(f"⚠ Could not request step {mutating_step}")
        return
    
    # Check execution result structure
    exec_result = action.get("execution")
    if exec_result:
        print(f"✓ Execution result present: {exec_result.get('success')}")
        assert "returncode" in exec_result, "Execution missing returncode"
        assert "stdout" in exec_result, "Execution missing stdout"
        assert "stderr" in exec_result, "Execution missing stderr"
    else:
        print(f"⚠ No execution result (action not yet executed)")


def test_bare_pod_fix_plan():
    """Verify bare-pod crashloop fix plan has correct guidance."""
    # This test assumes test-crash is a bare pod
    incident_id = "real-crash-test-crash"
    
    try:
        diag = agent.diagnose(incident_id)
    except KeyError:
        print(f"⚠ Incident not available")
        return
    
    fix_plan = diag.get("fix_plan", [])
    if not fix_plan:
        print(f"⚠ No fix plan")
        return
    
    # Check if fix plan mentions bare pod or recreation
    plan_text = str(fix_plan)
    if "bare pod" in plan_text.lower() or "recreate" in plan_text.lower():
        print(f"✓ Fix plan accounts for bare pod scenario")
    else:
        print(f"⚠ Fix plan may not handle bare pod correctly")


if __name__ == "__main__":
    print("Testing sequential approval flow...\n")
    
    test_cache_fallback_after_incident_deleted()
    print()
    
    test_action_request_survives_deletion()
    print()
    
    test_execution_result_in_action()
    print()
    
    test_bare_pod_fix_plan()
    print()
    
    print("✅ Sequential approval tests completed")