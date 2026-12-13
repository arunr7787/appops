# Test Incidents Guide

This document describes 8 real test incidents deployed to help you test AppOps Desk's detection, diagnosis, and fix-plan capabilities.

## Active Test Incidents

### 1. test-crash (default namespace)
- **Type**: CrashLoopBackOff
- **Status**: ✅ Detected
- **Incident ID**: `real-crash-test-crash`
- **Command**: `busybox` running `sh -c "exit 1"` with `--restart=Always`
- **Restarts**: 3+ (currently 4)
- **Namespace**: default
- **Use Case**: Basic crashloop detection

### 2. test-crash-loop (default namespace)
- **Type**: CrashLoopBackOff
- **Status**: ✅ Detected
- **Incident ID**: `real-crash-test-crash-loop`
- **Command**: `busybox` running `echo "Starting..." && sleep 2 && exit 1`
- **Restarts**: 4+ (currently 4)
- **Memory Limit**: 64Mi
- **Namespace**: default
- **Use Case**: Crashloop with startup delay

### 3. test-badimage (appops-test namespace)
- **Type**: ImagePullBackOff
- **Status**: ✅ Detected
- **Incident ID**: `real-imagepull-test-badimage`
- **Image**: `nonexistent/image:latest`
- **Namespace**: appops-test
- **Use Case**: Invalid image reference

### 4. test-badimage2 (default namespace)
- **Type**: ImagePullBackOff
- **Status**: ⏳ Building up
- **Expected ID**: `real-imagepull-test-badimage2`
- **Image**: `nonexistent.io/fake/image:v999`
- **Namespace**: default
- **Use Case**: Invalid registry host

### 5. test-badimage3 (appops-test namespace)
- **Type**: ImagePullBackOff
- **Status**: ✅ Detected
- **Incident ID**: `real-imagepull-test-badimage3`
- **Image**: `registry.k8s.io/does-not-exist:latest`
- **Namespace**: appops-test
- **Use Case**: Invalid image path on valid registry

### 6. test-pvc-stuck (appops-test namespace)
- **Type**: Pending PVC
- **Status**: ✅ Detected
- **Incident ID**: `real-pvc-test-pvc-stuck`
- **Storage Class**: `nonexistent-storage-class`
- **Size**: 5Gi
- **Namespace**: appops-test
- **Use Case**: PVC waiting for non-existent storage class

### 7. test-pending-pod (appops-test namespace)
- **Type**: Pending Pod
- **Status**: ⏳ Not detected yet
- **Image**: `nginx:latest`
- **Issue**: `nodeSelector: {nonexistent-label: "true"}` (no nodes match)
- **Namespace**: appops-test
- **Use Case**: Pod unschedulable due to node selector

### 8. test-oom (default namespace)
- **Type**: StartError (simulated OOM scenario)
- **Status**: ⏳ Not detected as OOM
- **Image**: `polinux/stress`
- **Memory Limit**: 128Mi, trying to allocate 256M
- **Namespace**: default
- **Issue**: Container fails to start (exec format error)
- **Use Case**: Memory pressure (needs proper image)

### 9. test-perm-denied (default namespace)
- **Type**: Error (permission denied simulation)
- **Status**: ⏳ Not detected
- **Image**: `nginx`
- **Issue**: `runAsUser: 999999, fsGroup: 999999`
- **Namespace**: default
- **Use Case**: UID/GID permission issues

### 10. test-exit-zero (default namespace)
- **Type**: Completed (exit 0)
- **Status**: ⏳ Not detected (should not trigger incident)
- **Command**: `busybox` running `sh -c "exit 0"` with `--restart=Always`
- **Restarts**: 3+
- **Namespace**: default
- **Use Case**: Control - successful exit should not create incident

## Detection Status Summary

**Currently Detected (4 incidents):**
1. ✅ `real-crash-test-crash` - CrashLoopBackOff
2. ✅ `real-crash-test-crash-loop` - CrashLoopBackOff  
3. ✅ `real-imagepull-test-badimage` - ImagePullBackOff
4. ✅ `real-imagepull-test-badimage3` - ImagePullBackOff
5. ✅ `real-pvc-test-pvc-stuck` - Pending PVC

**Expected to Detect Soon:**
- `real-imagepull-test-badimage2` - Waiting for detector cycle

**Not Currently Detected (by design):**
- `test-pending-pod` - Detector doesn't scan for unschedulable pods yet
- `test-oom` - Not actually OOMKilled (exec error)
- `test-perm-denied` - Permission errors not in detection rules
- `test-exit-zero` - Correctly not detected (exit 0, not a failure)

## Testing the Fix Plans

Each detected incident has a multi-step fix plan. Test them:

### CrashLoopBackOff Fix Plan (3 steps)
1. **Check logs** (read-only) → auto-executes
2. **Delete pod** (mutating) → requires approval
3. **Check events** (read-only) → auto-executes

### ImagePullBackOff Fix Plan (3 steps)
1. **Verify image** (read-only) → auto-executes
2. **Check registry** (read-only) → auto-executes  
3. **Delete pod to retry** (mutating) → requires approval

### Pending PVC Fix Plan (2 steps)
1. **Check storage classes** (read-only) → auto-executes
2. **Delete PVC** (mutating) → requires approval

## Testing Commands

```bash
# List all detected incidents
curl -s http://127.0.0.1:8810/api/incidents | jq '.incidents[] | {id, title, severity}'

# Get incident details
curl -s http://127.0.0.1:8810/api/incidents/real-crash-test-crash | jq '.'

# Get fix plan
curl -s http://127.0.0.1:8810/api/incidents/real-crash-test-crash/diagnosis | jq '.fix_plan'

# Request approval for step
curl -s -X POST http://127.0.0.1:8810/api/incidents/real-crash-test-crash/actions \
  -H "Content-Type: application/json" \
  -d '{"step": 1}'

# Approve action
curl -s -X POST http://127.0.0.1:8810/api/actions/{aid}/approve | jq '.'

# Trigger manual scan
curl -s -X POST http://127.0.0.1:8810/api/realcluster/scan | jq '.incidents | length'
```

## Monitoring Detection

```bash
# Watch pods in both namespaces
watch -n 5 'kubectl get pods -n default | grep test- && kubectl get pods -n appops-test | grep test-'

# Check detector status
curl -s http://127.0.0.1:8810/api/realcluster/status | jq '.'

# View recent events
kubectl get events -n default --sort-by='.lastTimestamp' | grep test- | tail -20
kubectl get events -n appops-test --sort-by='.lastTimestamp' | grep test- | tail -20
```

## Cleanup

```bash
# Remove all test pods and PVCs
kubectl delete pod test-crash test-crash-loop test-badimage2 test-exit-zero test-oom test-perm-denied -n default
kubectl delete pod test-crash test-badimage test-badimage3 test-pending-pod -n appops-test
kubectl delete pvc test-pvc-stuck -n appops-test

# Or delete individually
kubectl delete pod test-crash -n default
kubectl delete pod test-badimage -n appops-test
kubectl delete pvc test-pvc-stuck -n appops-test
```

## Notes

- Detector polls every 30 seconds
- Crashloop detection requires 3+ restarts (~60-90 seconds after pod creation)
- ImagePullBackOff is detected immediately
- PVC incidents are detected on scan
- Some pod states (Pending, Permission denied) are not yet in detection rules
- Exit 0 correctly does not create an incident

**Total Test Incidents Created**: 10  
**Currently Detected**: 5  
**Not Detected (by design or limitation)**: 5