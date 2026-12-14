# AppOps Desk

Incident desk for Kubernetes **application** failures: Pods, Deployments, StatefulSets, PVCs, Services and Endpoints. Retrieves cited playbooks, runs read-only debug tools, and produces a diagnosis with a fix plan and a shareable report. Data is synthetic. Control-plane / etcd / API-server problems are out of scope and get escalated.

## How a diagnosis works

1. Read-only tools collect the workload, pods, events and logs, plus the PVC or Service endpoints when the workload has them.
2. Rules classify the failure from that output: crash loop, OOM, image pull, probe, pending PVC, stuck StatefulSet volume or missing endpoints.
3. BM25 retrieval picks the matching playbook chunks, which are shown as citations.
4. The fix plan lists commands. Anything that changes the cluster needs approval, and nothing is executed.

## Layout

| Path | What it holds |
|------|---------------|
| `app.py` | FastAPI routes and request logging |
| `agent.py`, `tools.py` | diagnosis steps and the allowlisted tools |
| `rag.py`, `ask.py`, `llm.py` | retrieval, question answering, optional OpenAI step |
| `guardrails.py`, `actions.py` | input checks and approval requests |
| `reports.py`, `feedback.py`, `obs.py`, `evals.py` | reports, thumbs, metrics, eval gate |
| `static/` | web UI |
| `data/` | playbooks, synthetic cluster, golden evals |

## Password

Set `DASHBOARD_PASSWORD=...` in `.env` and every new device has to sign in once. The machine running the desk (`127.0.0.1`) is not asked. Without the line the page stays open.

## Run

    pip install -r requirements.txt
    python3 app.py            # 0.0.0.0:8810

- Local: http://127.0.0.1:8810
- Tailscale: http://bots:8810
- Health: `/health`

## Knowledge base

Playbooks live in `data/playbooks/*.md` (CrashLoop, OOM, ImagePull, probes, PVC Pending, StatefulSet volume, no Endpoints). They are split into chunks and stored in `data/index.json`. Rebuild after editing:

    python3 scripts/reindex.py

Search: `GET /api/search?q=...&k=3` returns BM25 hits with citation ids (`crashloop#0`). `POST /api/reindex` rebuilds the index.

Incidents and tools (real-cluster incidents from the `lab` context): `GET /api/incidents`, `GET /api/incidents/<id>`, `GET /api/tools/<name>?incident=<id>`. Allowed tools: get_workload, list_pods, get_events, get_logs, get_pvc, get_endpoints. Anything else returns 403; tools are read-only.

Diagnosis: `POST /api/incidents/<id>/diagnose` calls the read-only tools, retrieves playbook citations and returns root cause, evidence, fix plan. Mutating fix steps are proposals marked as needing approval. Diagnosis is rule-based and reads only tool output.

Ask: `POST /api/ask` with `{"question": "..."}`, or the Ask tab. A question naming an incident id or workload is answered from its diagnosis; anything else from the closest playbook. Both carry citations and pass the guardrails first.

Reports: `POST /api/incidents/<id>/report` saves the diagnosis to `data/reports/<id>.json` and returns a shareable page at `/reports/<id>` (also `GET /api/reports/<id>`).

Guardrails (`guardrails.py`): off-topic questions, prompt-injection attempts, requests to change the cluster, and control-plane topics (etcd, API server, scheduler) are refused with a short reason. Control-plane incidents are escalated, not diagnosed.

Observability: every `/api/*` request is appended to `data/logs/requests.jsonl` (route, status, latency, retrieval hits, tools called, refusals). `/metrics` shows requests, p50/p95 latency, average hits, tool counts and recent requests. Set `APPOPS_LOG` to move the log file.

Evals: `python3 evals.py` runs the golden set in `data/evals/golden.json` (diagnosis per incident, retrieval citations, guardrail refusals), prints the score, appends it to `data/evals/history.jsonl` (`APPOPS_EVALS` to move it) and exits non-zero if the gate fails: score below 90%, or any case listed in `data/evals/baseline.json` now failing or removed. After adding or deliberately retiring cases, run `python3 evals.py --update-baseline` and commit the file. `scripts/restart.sh` runs the gate first and leaves the running app alone if it fails. `/metrics` shows the latest result and the last 10 runs.

Approvals: steps that change the cluster show "needs approval". `POST /api/incidents/<id>/actions` with `{"step": n}` creates a pending request (the command comes from the server-side plan), then `POST /api/actions/<id>/approve` or `/reject`. Approving is a dry run: AppOps Desk never executes anything. Requests are kept in `data/actions.json`.

Feedback: each answer and diagnosis has thumbs. `POST /api/feedback` with `{"kind": "ask" | "diagnosis", "ref": question or incident id, "vote": "up" | "down"}` returns an `id`; send it back to change the vote. Votes go to `data/feedback.jsonl` (`APPOPS_FEEDBACK` to move it) and `/metrics` shows the totals and what was marked not helpful.

## Env

| Var | Purpose |
|-----|---------|
| `PORT` | listen port (default 8810) |
| `OPENAI_API_KEY` | optional; adds a short AI summary grounded in the tool evidence and cited playbooks. Without it, or if the call fails, the desk shows the rule-based diagnosis and says so |
| `OPENAI_MODEL` | default `gpt-4o-mini` |

## Test

    pip install -r requirements-dev.txt
    for t in tests/test_*.py; do python3 $t || break; done
    python3 evals.py
    python3 tests/smoke_test.py            # local + live, needs the app running
    python3 tests/smoke_test.py --live-only

## Local cluster

`scripts/k8s.sh start|stop|save [cluster]` runs the `lab` Kubernetes cluster on Apple's `container` tool (macOS). Stop deletes the cluster to free its memory, so it first saves everything in the `default` and `appops-test` namespaces to `k8s-state/`, and start restores it. If anything cannot be read, the cluster is not deleted. The saved files can contain Secrets and are ignored by git: use this for test clusters only.

## Live process

On macOS the app runs under a LaunchAgent, `~/Library/LaunchAgents/com.arunr.appops-app.plist` (machine-specific, not in the repo). `scripts/restart.sh` runs the eval gate, restarts that agent and runs the live smoke.
