# AppOps Desk - Real-Cluster Monitoring Implementation

## Overview
AppOps Desk now monitors the local "lab" Kubernetes cluster for failures, creates incidents, and provides interactive fix plans with sequential approval and execution feedback.

## Features

### Real-Cluster Detection
- **Detector**: Background thread polls every 30s, caches to `data/real_cluster_cache.json`
- **Auto-start**: Runs automatically on app launch via `@app.on_event("startup")`
- **Context**: Apple `container` Kubernetes v1.35.5 (context: "lab")
- **Detected failures**:
  - CrashLoopBackOff (checks both current state and last_state with restart_count >= 3 heuristic)
  - ImagePullBackOff
  - OOMKilled
  - Pending PVCs

### Fix Plans
- **Sequential steps**: Clear labeling ("Step X of Y") with guidance
- **Read-only vs Mutating**: Read-only steps show informational note, mutating steps show approval buttons
- **Execution**: Commands run via `subprocess.run()` with 30s timeout
- **Feedback**: Success/failure with stdout/stderr/exit_code captured
- **PATH fix**: Appends `/opt/homebrew/bin`, `/usr/local/bin`, `~/.local/bin` to ensure kubectl is found

### API Endpoints
- `GET /api/incidents` - List all incidents
- `POST /api/incidents/{id}/diagnose` - Get diagnosis and fix plan
- `POST /api/incidents/{id}/actions` - Request approval for mutating step
- `POST /api/actions/{aid}/approve` - Execute approved action
- `POST /api/realcluster/scan` - Manual scan trigger

### Test Workloads
Located in `appops-test` namespace:
- **test-crash**: busybox pod that exits with code 1 (restart=Always)
- **test-badimage**: nonexistent/image:latest (ImagePullBackOff)

## Current State
- **Incidents detected**: 2 (real-imagepull-test-badimage, real-crash-test-crash)
- **Eval score**: 1.0 (14/14 passing: 2 diagnosis, 7 retrieval, 5 guardrails)
- **Smoke test**: ✅ Passing
- **Execution tests**: ✅ 5/5 passing
- **App**: Running at http://127.0.0.1:8810 (http://bots:8810 via Tailscale)

## Recent Commits
- `60df696` - Sequencing UX improvements
- `cf894a3` - PATH fix for kubectl
- `95f8f24` - Crashloop detection fix (checks last_state and restart_count >= 3)

## Architecture
- **tools.py**: Incident data accessors (real-only, no synthetic merge)
- **agent.py**: Deterministic diagnosis (gather → classify → diagnose)
- **rag.py**: Retrieval-augmented generation for incident search
- **realcluster.py**: Live cluster polling, background detector thread, cache management
- **evals.py**: Golden tests vs baseline.json, regression gate (PASS_AT=0.9)
- **actions.py**: Fix plan execution with PATH fix, approve/reject handling
- **app.py**: FastAPI routes, middleware, static files, startup detector hook
- **static/app.js**: Frontend logic for fix-plan rendering, sequential workflow UI

## Known Limitations
- Real incidents have empty `logs: {}` (on-demand log fetch not yet implemented)
- Crashloop detection requires restart_count >= 3 (may miss early failures)
- Fix plan execution uses shell=True (security consideration for untrusted commands)

## Testing
```bash
# Run all tests
python3 tests/smoke_test.py
python3 tests/test_execution.py
python3 evals.py

# Manual scan
curl -X POST http://127.0.0.1:8810/api/realcluster/scan

# Recreate test workloads if deleted
kubectl --context lab -n appops-test run test-crash --image=busybox --restart=Always -- sh -c "exit 1"
kubectl --context lab -n appops-test run test-badimage --image=nonexistent/image:latest --restart=Never
```

## Next Steps
- Implement on-demand log fetching for real incidents
- Add more failure detection patterns (CreateContainerConfigError, etc.)
- Improve crashloop detection to catch early failures (lower restart threshold)
- Add UI for viewing pod logs and events
- Implement fix plan rollback
