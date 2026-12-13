# AppOps Desk

Kubernetes incident desk with synthetic + real-cluster monitoring, RAG, and agent-driven diagnosis.

## Stack
- **Runtime**: Python 3.9.6 (/usr/bin/python3)
- **Framework**: FastAPI + uvicorn
- **Dependencies**: kubernetes 35.0.0 (~/Library/Python/3.9), FastAPI, OpenAI (optional)
- **Data**: JSON files in `data/` (incidents, RAG docs, evals)
- **Tests**: Plain Python scripts in `tests/`, run with `python3 tests/test_*.py`
- **Eval gate**: `python3 evals.py` (PASS_AT=0.9, blocks deploys on regression)

## Local dev
- **Port**: 8810 (http://127.0.0.1:8810, http://bots:8810 via Tailscale)
- **LaunchAgent**: ~/Library/LaunchAgents/com.arunr.appops-app.plist
- **Restart**: `bash scripts/restart.sh` (runs eval gate, restarts LaunchAgent, smoke tests)
- **Smoke test**: `python3 tests/smoke_test.py` (checks /health, /api/incidents, RAG search)

## Real-cluster mode
- **Context**: "lab" (Apple `container` Kubernetes, k8s v1.35.5, control-plane at 127.0.0.1:6445)
- **Detector**: Background thread polls every 30s, caches to `data/real_cluster_cache.json`
- **Detection**: CrashLoopBackOff, OOMKilled, ImagePullBackOff, Pending PVCs
- **API**: `/api/realcluster/{start,stop,status,scan}` for manual control
- **Incident IDs**: `real-<type>-<podname[:20]>` pattern (synthetic: `inc-NNN`)

## Current state
- **LLM**: Disabled (no OPENAI_API_KEY), deterministic diagnosis via agent.py rules
- **Synthetic incidents**: Removed (data/cluster.json now empty)
- **Real incidents**: 3 detected (real-crash-test-crash, real-imagepull-test-badimage, real-pvc-test-pending-pvc)
- **Lab cluster**: Apple container Kubernetes v1.35.5 with test workloads in appops-test namespace
- **Eval score**: 1.0 (15/15 passing: 3 diagnosis, 7 retrieval, 5 guardrails)
- **Detector**: Runs automatically on startup via @app.on_event, polls every 30s

## Testing with broken workloads
To test real-cluster detection, deploy a workload that fails:
```bash
# CrashLoopBackOff
kubectl run test-crash --image=busybox --restart=Never -- sh -c "exit 1"

# ImagePullBackOff
kubectl run test-badimage --image=nonexistent/image:latest --restart=Never

# OOMKilled (requires memory limits)
kubectl run test-oom --image=polinux/stress --restart=Never --stress --memory 50Mi

# Pending PVC (requires storage class that doesn't exist)
# See data/cluster.json inc-105 for PVC incident schema
```

## Architecture
- **tools.py**: Incident data accessors (real-only now, no synthetic merge)
- **agent.py**: Deterministic diagnosis (gather → classify → diagnose), no LLM required; maintains `_DIAGNOSIS_CACHE` for cache fallback when incidents disappear
- **rag.py**: Retrieval-augmented generation for incident search
- **realcluster.py**: Live cluster polling, background detector thread, cache management
- **evals.py**: Golden tests vs baseline.json, regression gate
- **actions.py**: Fix plan execution (approve → run commands via subprocess, show results); uses cached fix plan if incident gone
- **app.py**: FastAPI routes, middleware, static files, startup detector hook

## Action approval flow
- Fix plans contain steps with `mutating: true/false` and optional `cmd` field
- Mutating steps require approval; read-only steps execute automatically
- POST `/api/actions/{aid}/approve` executes the command and stores execution result
- Execution result includes: `success`, `stdout`, `stderr`, `exit_code`, `executed_at`
- Frontend shows execution output with success (green) or failure (red) styling
- **Cache fallback**: If incident disappears mid-fix-plan (e.g., pod deleted), agent.py's `_DIAGNOSIS_CACHE` preserves the diagnosis and fix plan so remaining steps can still be approved and executed
- **Editable commands**: Steps whose `cmd` contains `<image>` or `<correct-image>` render as editable inputs; the frontend sends the edited command via `{cmd}` JSON body on approve, and `actions.decide(aid, approve, cmd=None)` runs the override instead of the placeholder

## Git
- **Remote**: github.com:arunr7787/appops.git
- **Branch**: main
- **Commits**: No conventional commits (plain messages)

## Notes
- `data/real_cluster_cache.json` is committed (not gitignored) so cache survives restarts
- All tests must pass before commit; evals.py score must be ≥0.9
- Real incidents currently have empty `logs: {}` (on-demand log fetch not yet implemented)
- Detector runs automatically on app startup if "lab" context exists
- Action execution runs commands via `subprocess.run()` with 30s timeout
- Executed commands are marked as "executed" (success) or "failed" (error) with full output capture
- **Diagnosis cache**: `_DIAGNOSIS_CACHE` in agent.py is in-memory only, so diagnoses are lost on app restart; a pod deleted before its first diagnosis cannot be actioned
- **Eval gate limitation**: Runs in separate process without access to in-memory `_DIAGNOSIS_CACHE`, so both incidents must be live in cluster for diagnosis test cases to pass
- **Detection latency**: Crashloop detection requires ~3 restarts, worst-case latency ~30-45s after pod creation