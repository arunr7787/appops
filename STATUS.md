# AppOps Desk - System Status (2026-12-13 16:31 UTC)

## ✅ All Systems Operational

### Core Features
- **Health**: `GET /health` → ok (LLM disabled)
- **Detector**: Running, cache age 4.89s, polling every 30s
- **Incidents**: 2 detected (real-crash-test-crash, real-imagepull-test-badimage)
- **Eval Gate**: 1.0 score (14/14 passing: 2 diagnosis, 7 retrieval, 5 guardrails)
- **Smoke Test**: ✅ Passing

### Real-Cluster Monitoring
- **Context**: "lab" (Apple container Kubernetes v1.35.5)
- **Namespace**: appops-test (test-badimage), default (test-crash)
- **Detection**: CrashLoopBackOff (3+ restarts), ImagePullBackOff, OOMKilled, Pending PVCs
- **Auto-start**: Launched via LaunchAgent on port 8810

### Fix-Plan Execution
- **Sequential Steps**: Clear "Step X of Y" labeling
- **Approval Flow**: Read-only steps auto-execute; mutating steps require approval
- **Execution**: `subprocess.run()` with 30s timeout, full stdout/stderr/exit_code capture
- **Status Tracking**: `pending_approval` → `executed`/`failed` with timestamps

### Diagnosis Cache Fallback
- **In-Memory Cache**: `_DIAGNOSIS_CACHE` in agent.py persists diagnoses after incident deletion
- **API Endpoints**:
  - `GET /api/incidents/{id}` → returns cached incident with `resolved: true`
  - `GET /api/incidents/{id}/diagnosis` → returns cached diagnosis (not 404)
  - `POST /api/incidents/{id}/diagnose` → works even if incident gone
- **Frontend**: Shows "Incident resolved" banner for cached diagnoses
- **Actions**: `POST /api/incidents/{id}/actions` + `POST /api/actions/{aid}/approve` work with resolved incidents

### Recent Commits (Last 3)
1. `3f66af2` - Add implementation summary document
2. `2861a38` - Add cached diagnosis endpoint, refactor frontend rendering, clean up debug code
3. `6d3e7ed` - Update AGENTS.md with cache fallback details

### Test Workloads
- **test-crash**: CrashLoopBackOff in `default` namespace (busybox:latest, exit 1, 3+ restarts)
- **test-badimage**: ImagePullBackOff in `appops-test` namespace (nonexistent/image:latest)

### Known Limitations
- `_DIAGNOSIS_CACHE` is in-memory only (lost on app restart)
- Eval gate runs in separate process without cache access (requires live incidents)
- Crashloop detection requires ~3 restarts (~60-90s latency after pod creation)
- Real incidents have empty `logs: {}` (on-demand log fetch not implemented)

### URLs
- **Local**: http://127.0.0.1:8810
- **Tailscale**: http://bots:8810
- **LaunchAgent**: `~/Library/LaunchAgents/com.arunr.appops-app.plist`
- **Logs**: `/tmp/appops-app.err`

### Restart Procedure
```bash
cd /Users/arunr/Projects/public/appops
bash scripts/restart.sh
```
Runs: eval gate → restart LaunchAgent → smoke test

---

**Status**: ✅ Production-ready for local lab cluster monitoring with full incident lifecycle support (detection → diagnosis → fix plan → approval → execution → resolved incident cache)