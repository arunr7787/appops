#!/usr/bin/env python3
"""Comprehensive test suite for all detection scenarios and UI functionality."""
import json
import subprocess
import sys
import time

APP_URL = "http://127.0.0.1:8810"


def run_cmd(cmd):
    """Run shell command and return output."""
    result = subprocess.run(cmd, shell=True, capture_output=True, text=True)
    return result.stdout.strip(), result.stderr.strip(), result.returncode


def curl_json(endpoint, method="GET", data=None):
    """Curl an endpoint and parse JSON."""
    cmd = f"curl -s -X {method} {APP_URL}{endpoint}"
    if data:
        cmd += f" -H 'Content-Type: application/json' -d '{json.dumps(data)}'"
    out, err, rc = run_cmd(cmd)
    if rc != 0:
        print(f"❌ curl failed: {err}")
        return None
    try:
        return json.loads(out)
    except json.JSONDecodeError as e:
        print(f"❌ JSON parse error: {e}")
        return None


def test_section(title):
    print(f"\n{'='*60}")
    print(f"  {title}")
    print('='*60)


def check(label, condition, expected=None, actual=None):
    """Check a condition and print result."""
    if condition:
        print(f"  ✓ {label}")
        return True
    else:
        print(f"  ✗ {label}")
        if expected is not None or actual is not None:
            print(f"    Expected: {expected}")
            print(f"    Actual:   {actual}")
        return False


def main():
    print("COMPREHENSIVE DETECTION & UI TEST SUITE")
    print("="*60)
    
    test_section("1. INCIDENT DETECTION")
    
    # Get all incidents
    data = curl_json("/api/incidents")
    if not data or not data.get("incidents"):
        print("❌ No incidents found!")
        return 1
    
    incidents = {inc["id"]: inc for inc in data["incidents"]}
    print(f"Found {len(incidents)} incidents")
    
    # Expected incidents
    expected_types = {
        "real-crash-test-crash": "crashloop",
        "real-imagepull-test-badimage": "imagepull", 
        "real-starterror-test-oom": "starterror",
        "real-error-test-perm-denied": "error",
        "real-pending-test-pending-pod": "pending",
        "real-pending-test-pvc-stuck": "pending"
    }
    
    for expected_id, expected_type in expected_types.items():
        check(f"Incident {expected_id} exists", expected_id in incidents)
    
    test_section("2. DIAGNOSIS QUALITY")
    
    for inc_id, expected_category in expected_types.items():
        if inc_id not in incidents:
            continue
        
        diagnosis = curl_json(f"/api/incidents/{inc_id}/diagnose", "POST")
        if not diagnosis:
            check(f"Diagnosis for {inc_id}", False, "JSON", "null")
            continue
        
        category = diagnosis.get("category", "unknown")
        root_cause = diagnosis.get("root_cause", "")
        fix_plan = diagnosis.get("fix_plan", [])
        
        check(f"{inc_id}: has category", category != "unknown", expected_category, category)
        check(f"{inc_id}: has root_cause", len(root_cause) > 0)
        check(f"{inc_id}: has fix_plan", len(fix_plan) > 0, "≥1 step", f"{len(fix_plan)} steps")
        
        if fix_plan:
            for i, step in enumerate(fix_plan):
                check(f"{inc_id}: step {i+1} has text", len(step.get("text", "")) > 0)
                check(f"{inc_id}: step {i+1} has mutating flag", isinstance(step.get("mutating"), bool))
    
    test_section("3. FIX PLAN STRUCTURE")
    
    # Test crashloop fix plan (should be 4 steps)
    diag = curl_json("/api/incidents/real-crash-test-crash/diagnose", "POST")
    if diag:
        fix_plan = diag.get("fix_plan", [])
        check("Crashloop has 4 steps", len(fix_plan) == 4, "4", str(len(fix_plan)))
        check("Crashloop step 1 is read-only", not fix_plan[0].get("mutating", True))
        check("Crashloop step 2 is read-only", not fix_plan[1].get("mutating", True))
        check("Crashloop step 3 is mutating", fix_plan[2].get("mutating", False))
        check("Crashloop step 4 is mutating", fix_plan[3].get("mutating", False))
    
    # Test imagepull fix plan
    diag = curl_json("/api/incidents/real-imagepull-test-badimage/diagnose", "POST")
    if diag:
        fix_plan = diag.get("fix_plan", [])
        check("Imagepull has 3 steps", len(fix_plan) == 3, "3", str(len(fix_plan)))
        # Check step 3 has current image
        if len(fix_plan) >= 3:
            step3_text = fix_plan[2].get("text", "")
            check("Imagepull step 3 shows current image", "current:" in step3_text,
                  "contains 'current:'", step3_text)
    
    test_section("4. ACTIONS API")
    
    # Test action request - diagnose first, then request action for a mutating step
    diag = curl_json("/api/incidents/real-crash-test-crash/diagnose", "POST")
    if diag and diag.get("fix_plan"):
        # Find first mutating step
        mutating_step = None
        for i, step in enumerate(diag["fix_plan"]):
            if step.get("mutating"):
                mutating_step = i
                break
        
        check("Crashloop has mutating step", mutating_step is not None)
        
        if mutating_step is not None:
            # Request action for the mutating step
            action = curl_json("/api/incidents/real-crash-test-crash/actions", "POST", {"step": mutating_step})
            aid = action.get("id") if action else None
            check("Action request returns action_id", aid is not None)
            
            if aid:
                # Test approval with execution
                result = curl_json(f"/api/actions/{aid}/approve", "POST", {})
                check("Mutating step approval works", result is not None)
                if result:
                    check("Has execution sub-object", "execution" in result)
                    check("Has success flag", result.get("execution", {}).get("success") is not None)
                    check("Has returncode", result.get("execution", {}).get("returncode") is not None)
        
        # Action test may have deleted the pod - recreate it for subsequent tests
        run_cmd("kubectl --context lab -n appops-test delete pod test-crash --ignore-not-found")
        run_cmd("kubectl --context lab -n appops-test run test-crash --image=busybox --restart=OnFailure -- sh -c 'exit 1'")
        import time
        time.sleep(50)  # Wait for 3 restarts and detector to pick it up
        # Verify incident is detected before continuing
        for attempt in range(3):
            incidents = curl_json("/api/incidents")
            if incidents and any(i.get("id") == "real-crash-test-crash" for i in incidents.get("incidents", incidents if isinstance(incidents, list) else [])):
                break
            time.sleep(10)
    
    test_section("5. CACHE FALLBACK")
    
    # Test cached diagnosis endpoint
    diag = curl_json("/api/incidents/real-crash-test-crash/diagnose", "POST")
    if diag:
        cached = curl_json("/api/incidents/real-crash-test-crash/diagnosis")
        check("Cached diagnosis endpoint works", cached is not None)
        check("Cached diagnosis matches", cached.get("category") == diag.get("category"))
    
    test_section("6. REAL CLUSTER STATUS")
    
    status = curl_json("/api/realcluster/status")
    if status:
        check("Real cluster status available", True)
        check("Status has running field", "running" in status)
        check("Status has incident_count field", "incident_count" in status)
    
    test_section("7. EVALS GATE")
    
    out, err, rc = run_cmd("cd /Users/arunr/Projects/public/appops && python3 evals.py")
    if rc == 0:
        check("Evals gate passes", True)
        # Extract score
        if "PASS" in out:
            try:
                lines = out.split('\n')
                score_line = next(l for l in lines if 'PASS_AT=' in l)
                print(f"    {score_line.strip()}")
            except:
                pass
    else:
        check("Evals gate passes", False, "exit 0", f"exit {rc}")
        print(f"    {err}")
    
    test_section("8. SMOKE TEST")
    
    out, err, rc = run_cmd("cd /Users/arunr/Projects/public/appops && python3 tests/smoke_test.py")
    check("Smoke test passes", rc == 0, "exit 0", f"exit {rc}")
    if rc != 0:
        print(f"    {err}")
    
    print("\n" + "="*60)
    print("TEST SUITE COMPLETE")
    print("="*60)
    
    return 0


if __name__ == "__main__":
    sys.exit(main())
