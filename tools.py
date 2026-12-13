import json
from pathlib import Path

import realcluster

CLUSTER = Path(__file__).parent / "data" / "cluster.json"
MAX_LOG_LINES = 40


def _incident(incident_id):
    # Try real cluster first
    real_inc = realcluster.get_real_incident(incident_id)
    if real_inc:
        return real_inc
    
    # Try agent diagnosis cache
    import agent
    if incident_id in agent._DIAGNOSIS_CACHE:
        diag = agent._DIAGNOSIS_CACHE[incident_id]
        # Build minimal incident dict from diagnosis
        return {
            "id": incident_id,
            "workload": {"kind": "Pod", "name": incident_id.split("-")[-1] if "-" in incident_id else incident_id},
            "pods": [],
            "events": [],
            "logs": {},
            "pvc": False,
            "category": diag.get("category", "unknown"),
            "resolved": True,
            "title": diag.get("category", "unknown") + " incident",
            "namespace": "default",
            "severity": "medium",
            "description": "Incident resolved (diagnosis cached)"
        }
    
    # Fall back to synthetic
    for i in json.loads(CLUSTER.read_text())["incidents"]:
        if i["id"] == incident_id:
            return i
    raise KeyError(f"unknown incident {incident_id}")


def get_workload(i, **_):
    return i["workload"]


def list_pods(i, **_):
    return i["pods"]


def get_events(i, **_):
    """Return events as list of strings for agent classification."""
    events = i["events"]
    # Normalize: convert dicts to "reason: message" strings
    if events and isinstance(events[0], dict):
        return [f"{e.get('reason', '')}: {e.get('message', '')}" for e in events]
    return events


def get_logs(i, pod=None, **_):
    logs = i["logs"]
    if not logs:
        return {"note": "no container logs: the container never started"}
    pod = pod or next(iter(logs))
    if pod not in logs:
        raise KeyError(f"no logs for pod {pod}")
    return {"pod": pod, "lines": logs[pod].splitlines()[-MAX_LOG_LINES:]}


def get_pvc(i, **_):
    return i["pvc"] or {"note": "no PVC attached to this workload"}


def get_endpoints(i, **_):
    return i["endpoints"] or {"note": "no Service/Endpoints recorded for this workload"}


TOOLS = {
    "get_workload": get_workload,
    "list_pods": list_pods,
    "get_events": get_events,
    "get_logs": get_logs,
    "get_pvc": get_pvc,
    "get_endpoints": get_endpoints,
}


def list_incidents():
    """Return all incidents (synthetic + real cluster)."""
    synthetic = json.loads(CLUSTER.read_text())["incidents"]
    real = realcluster.list_real_incidents()
    
    # Merge, deduplicate by ID
    seen = set()
    merged = []
    for inc in synthetic + real:
        if inc["id"] not in seen:
            seen.add(inc["id"])
            merged.append(inc)
    
    return [{k: i[k] for k in ("id", "title", "namespace", "severity", "description")}
            for i in merged]


def get_incident(incident_id):
    return _incident(incident_id)


def call_tool(name, incident_id, **args):
    if name not in TOOLS:
        raise PermissionError(f"tool not allowed: {name}")
    return TOOLS[name](_incident(incident_id), **args)
