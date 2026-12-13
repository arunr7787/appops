"""Read-only real-cluster mode: poll a live Kubernetes context, detect failures, merge with synthetic."""
import json
import time
import threading
import traceback
from datetime import datetime, timezone
from pathlib import Path

from kubernetes import client, config
import tools

CACHE_FILE = Path(__file__).parent / "data" / "real_cluster_cache.json"
POLL_INTERVAL = 30  # seconds
CACHE_TTL = 15  # seconds (stale-after)

_cache = {"data": None, "ts": 0, "lock": threading.Lock()}
_detector_running = False


def load_config(context_name):
    """Load kubeconfig and set context."""
    config.load_kube_config(context=context_name)


def get_api_clients():
    """Return v1 and apps_v1 clients."""
    return client.CoreV1Api(), client.AppsV1Api()


def _load_cache():
    if CACHE_FILE.exists():
        try:
            return json.loads(CACHE_FILE.read_text())
        except Exception:
            pass
    return {"incidents": [], "ts": 0}


def _save_cache(data):
    try:
        CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
        CACHE_FILE.write_text(json.dumps(data, indent=2, default=str))
    except Exception as e:
        print(f"[realcluster] cache save error: {e}")


def detect_failures(context="lab"):
    """Poll cluster for unhealthy workloads; return incident list."""
    try:
        load_config(context)
        v1, apps_v1 = get_api_clients()
        
        # Get all pods across namespaces
        pods = v1.list_pod_for_all_namespaces().items
        # Get deployments, statefulsets, daemonsets
        deployments = apps_v1.list_deployment_for_all_namespaces().items
        statefulsets = apps_v1.list_stateful_set_for_all_namespaces().items
        daemonsets = apps_v1.list_daemon_set_for_all_namespaces().items
        
        # Get recent events (last 10 min)
        events = v1.list_event_for_all_namespaces(
            field_selector=f"type!=Normal"
        ).items
        
        incidents = []
        
        # Check pods for issues
        unhealthy_pods = {}
        for pod in pods:
            ns = pod.metadata.namespace
            pod_name = pod.metadata.name
            
            # Skip kube-system unless critical
            if ns == "kube-system":
                continue
            
            # Check container statuses
            if not pod.status.container_statuses:
                continue
            
            reasons = []
            restarts_total = 0
            for cs in pod.status.container_statuses:
                restarts_total += cs.restart_count
                
                # Waiting state (CrashLoopBackOff, ImagePullBackOff, etc)
                if cs.state.waiting:
                    reason = cs.state.waiting.reason or "Waiting"
                    reasons.append(reason)
                    
                    if reason == "CrashLoopBackOff":
                        # Find incident type
                        incidents.append({
                            "id": f"real-crash-{pod_name[:20]}",
                            "title": f"{pod_name} CrashLoopBackOff",
                            "namespace": ns,
                            "severity": "high",
                            "description": f"Pod {pod_name} is in CrashLoopBackOff with {cs.restart_count} restarts",
                            "workload": {
                                "kind": "Pod",
                                "name": pod_name,
                                "replicas": 1,
                                "ready": 0,
                                "image": cs.image,
                                "env_from": None,
                                "last_rollout": "unknown"
                            },
                            "pods": [{
                                "name": pod_name,
                                "phase": pod.status.phase,
                                "ready": cs.ready,
                                "restarts": cs.restart_count,
                                "reason": reason,
                                "node": pod.spec.node_name
                            }],
                            "events": [
                                {
                                    "type": e.type,
                                    "reason": e.reason,
                                    "message": e.message,
                                    "timestamp": e.last_timestamp.isoformat() if e.last_timestamp else None
                                }
                                for e in events if pod_name in (e.involved_object.name or "")
                            ][:5],
                            "logs": {},  # Fetch logs on demand
                            "pvc": None,
                            "endpoints": None
                        })
                
                # Also check last_state for crashloop detection
                # (pod may oscillate between Error/terminated and CrashLoopBackOff/waiting)
                if (cs.state.terminated and cs.state.terminated.reason == "Error" 
                    and cs.last_state and cs.last_state.terminated 
                    and cs.last_state.terminated.reason == "Error"
                    and cs.restart_count >= 3):
                    # Pod has restarted multiple times with Error, likely in crashloop
                    incidents.append({
                        "id": f"real-crash-{pod_name[:20]}",
                        "title": f"{pod_name} CrashLoopBackOff",
                        "namespace": ns,
                        "severity": "high",
                        "description": f"Pod {pod_name} is in CrashLoopBackOff with {cs.restart_count} restarts",
                        "workload": {
                            "kind": "Pod",
                            "name": pod_name,
                            "replicas": 1,
                            "ready": 0,
                            "image": cs.image,
                            "env_from": None,
                            "last_rollout": "unknown"
                        },
                        "pods": [{
                            "name": pod_name,
                            "phase": pod.status.phase,
                            "ready": cs.ready,
                            "restarts": cs.restart_count,
                            "reason": "CrashLoopBackOff",
                            "node": pod.spec.node_name
                        }],
                        "events": [
                            {
                                "type": e.type,
                                "reason": e.reason,
                                "message": e.message,
                                "timestamp": e.last_timestamp.isoformat() if e.last_timestamp else None
                            }
                            for e in events if pod_name in (e.involved_object.name or "")
                        ][:5],
                        "logs": {},  # Fetch logs on demand
                        "pvc": None,
                        "endpoints": None
                    })
                
                # OOMKilled
                if cs.state.terminated and cs.state.terminated.reason == "OOMKilled":
                    incidents.append({
                        "id": f"real-oom-{pod_name[:20]}",
                        "title": f"{pod_name} OOMKilled",
                        "namespace": ns,
                        "severity": "high",
                        "description": f"Pod {pod_name} was killed due to out-of-memory",
                        "workload": {
                            "kind": "Pod",
                            "name": pod_name,
                            "replicas": 1,
                            "ready": 0,
                            "image": cs.image,
                            "env_from": None,
                            "last_rollout": "unknown"
                        },
                        "pods": [{
                            "name": pod_name,
                            "phase": pod.status.phase,
                            "ready": cs.ready,
                            "restarts": cs.restart_count,
                            "reason": "OOMKilled",
                            "node": pod.spec.node_name
                        }],
                        "events": [
                            {
                                "type": e.type,
                                "reason": e.reason,
                                "message": e.message,
                                "timestamp": e.last_timestamp.isoformat() if e.last_timestamp else None
                            }
                            for e in events if pod_name in (e.involved_object.name or "")
                        ][:5],
                        "logs": {},
                        "pvc": None,
                        "endpoints": None
                    })
                
                # ImagePullBackOff or ErrImagePull
                if cs.state.waiting and cs.state.waiting.reason in ("ImagePullBackOff", "ErrImagePull"):
                    incidents.append({
                        "id": f"real-imagepull-{pod_name[:20]}",
                        "title": f"{pod_name} ImagePullBackOff",
                        "namespace": ns,
                        "severity": "high",
                        "description": f"Pod {pod_name} cannot pull image {cs.image}",
                        "workload": {
                            "kind": "Pod",
                            "name": pod_name,
                            "replicas": 1,
                            "ready": 0,
                            "image": cs.image,
                            "env_from": None,
                            "last_rollout": "unknown"
                        },
                        "pods": [{
                            "name": pod_name,
                            "phase": pod.status.phase,
                            "ready": cs.ready,
                            "restarts": cs.restart_count,
                            "reason": "ImagePullBackOff",
                            "node": pod.spec.node_name
                        }],
                        "events": [
                            {
                                "type": e.type,
                                "reason": e.reason,
                                "message": e.message,
                                "timestamp": e.last_timestamp.isoformat() if e.last_timestamp else None
                            }
                            for e in events if pod_name in (e.involved_object.name or "")
                        ][:5],
                        "logs": {},
                        "pvc": None,
                        "endpoints": None
                    })
        
        # Check PVCs
        pvcs = v1.list_persistent_volume_claim_for_all_namespaces().items
        # Get available storage classes
        try:
            sc_list = v1.list_storage_class().items
            available_classes = [sc.metadata.name for sc in sc_list]
        except Exception:
            available_classes = []
        
        for pvc in pvcs:
            if pvc.status.phase == "Pending":
                ns = pvc.metadata.namespace
                pvc_name = pvc.metadata.name
                incidents.append({
                    "id": f"real-pvc-{pvc_name[:20]}",
                    "title": f"PVC {pvc_name} Pending",
                    "namespace": ns,
                    "severity": "medium",
                    "description": f"PVC {pvc_name} is Pending and not bound",
                    "workload": {
                        "kind": "PersistentVolumeClaim",
                        "name": pvc_name,
                        "replicas": 1,
                        "ready": 0,
                        "image": None,
                        "env_from": None,
                        "last_rollout": "unknown"
                    },
                    "pods": [],
                    "events": [
                        {
                            "type": e.type,
                            "reason": e.reason,
                            "message": e.message,
                            "timestamp": e.last_timestamp.isoformat() if e.last_timestamp else None
                        }
                        for e in events if pvc_name in (e.involved_object.name or "")
                    ][:5],
                    "logs": {},
                    "pvc": [{
                        "name": pvc_name,
                        "status": pvc.status.phase,
                        "capacity": str(pvc.spec.resources.requests.get("storage", "unknown")),
                        "storage_class": pvc.spec.storage_class_name or "unknown",
                        "available_classes": available_classes
                    }],
                    "endpoints": None
                })
        
        # Deduplicate by ID
        seen = set()
        unique_incidents = []
        for inc in incidents:
            if inc["id"] not in seen:
                seen.add(inc["id"])
                unique_incidents.append(inc)
        
        return unique_incidents
        
    except Exception as e:
        print(f"[realcluster] detection error: {e}")
        print(traceback.format_exc())
        return []


def detector_loop(context="lab"):
    """Background loop: detect failures every POLL_INTERVAL seconds."""
    global _detector_running
    _detector_running = True
    
    while _detector_running:
        incidents = detect_failures(context)
        
        with _cache["lock"]:
            ts = time.time()
            _cache["ts"] = ts
            _cache["data"] = {"incidents": incidents, "ts": ts}
            _save_cache(_cache["data"])
        
        time.sleep(POLL_INTERVAL)


def start_detector(context="lab"):
    """Start background detector thread."""
    global _detector_running
    if _detector_running:
        return
    
    thread = threading.Thread(target=detector_loop, args=(context,), daemon=True, name="realcluster-detector")
    thread.start()


def stop_detector():
    """Stop background detector."""
    global _detector_running
    _detector_running = False


def list_real_incidents(context="lab"):
    """Return cached real incidents (stale-after check)."""
    with _cache["lock"]:
        if _cache["data"] is None or (time.time() - _cache["ts"]) > CACHE_TTL:
            # On-demand fetch if stale
            ts = time.time()
            _cache["ts"] = ts
            _cache["data"] = {"incidents": detect_failures(context), "ts": ts}
            _save_cache(_cache["data"])
        return _cache["data"]["incidents"]


def get_real_incident(incident_id, context="lab"):
    """Fetch a single real incident by ID."""
    for inc in list_real_incidents(context):
        if inc["id"] == incident_id:
            return inc
    return None