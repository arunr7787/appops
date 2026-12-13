"""Read-only real-cluster mode: poll a live Kubernetes context, detect failures."""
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


def _make_incident(incident_id, title, ns, severity, description, kind, name, image, pods, events, pvc=None, endpoints=None):
    """Helper to build incident dict."""
    return {
        "id": incident_id,
        "title": title,
        "namespace": ns,
        "severity": severity,
        "description": description,
        "workload": {
            "kind": kind,
            "name": name,
            "replicas": len(pods) if pods else 1,
            "ready": sum(1 for p in pods if p.get("ready")) if pods else 0,
            "image": image,
            "env_from": None,
            "last_rollout": "unknown"
        },
        "pods": pods,
        "events": [
            {
                "type": e.type,
                "reason": e.reason,
                "message": e.message,
                "timestamp": e.last_timestamp.isoformat() if e.last_timestamp else None
            }
            for e in events
        ][:5],
        "logs": {},  # Fetch logs on demand
        "pvc": pvc,
        "endpoints": endpoints
    }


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
        for pod in pods:
            ns = pod.metadata.namespace
            pod_name = pod.metadata.name
            
            # Skip kube-system unless critical
            if ns == "kube-system":
                continue
            
            # Check for pending pods without container statuses (scheduling issues)
            if pod.status.phase == "Pending" and not pod.status.container_statuses:
                # Check PVC references
                pending_pvc = None
                if pod.spec.volumes:
                    for vol in pod.spec.volumes:
                        if vol.persistent_volume_claim:
                            pvc_name = vol.persistent_volume_claim.claim_name
                            try:
                                pvc = v1.read_namespaced_persistent_volume_claim(pvc_name, ns)
                                if pvc.status.phase == "Pending":
                                    pending_pvc = pvc
                                    break
                            except Exception:
                                pass
                
                reason = "PendingPVC" if pending_pvc else "Scheduling"
                desc = f"Pod {pod_name} is Pending and cannot be scheduled"
                if pending_pvc:
                    desc += f" - waiting for PVC {pending_pvc.metadata.name}"
                
                incidents.append(_make_incident(
                    f"real-pending-{pod_name[:20]}",
                    f"{pod_name} Pending",
                    ns, "medium",
                    desc,
                    "Pod", pod_name, None,
                    [{
                        "name": pod_name,
                        "phase": pod.status.phase,
                        "ready": False,
                        "restarts": 0,
                        "reason": reason,
                        "node": None
                    }],
                    [e for e in events if pod_name in (e.involved_object.name or "")]
                ))
                continue
            
            # Check container statuses
            if not pod.status.container_statuses:
                continue
            
            for cs in pod.status.container_statuses:
                # Waiting state patterns
                if cs.state.waiting:
                    reason = cs.state.waiting.reason or "Waiting"
                    
                    if reason == "CrashLoopBackOff":
                        incidents.append(_make_incident(
                            f"real-crash-{pod_name[:20]}",
                            f"{pod_name} CrashLoopBackOff",
                            ns, "high",
                            f"Pod {pod_name} is in CrashLoopBackOff with {cs.restart_count} restarts",
                            "Pod", pod_name, cs.image,
                            [{
                                "name": pod_name,
                                "phase": pod.status.phase,
                                "ready": cs.ready,
                                "restarts": cs.restart_count,
                                "reason": reason,
                                "node": pod.spec.node_name
                            }],
                            [e for e in events if pod_name in (e.involved_object.name or "")]
                        ))
                        continue
                    
                    elif reason in ("ImagePullBackOff", "ErrImagePull"):
                        incidents.append(_make_incident(
                            f"real-imagepull-{pod_name[:20]}",
                            f"{pod_name} ImagePullBackOff",
                            ns, "high",
                            f"Pod {pod_name} cannot pull image {cs.image}",
                            "Pod", pod_name, cs.image,
                            [{
                                "name": pod_name,
                                "phase": pod.status.phase,
                                "ready": cs.ready,
                                "restarts": cs.restart_count,
                                "reason": reason,
                                "node": pod.spec.node_name
                            }],
                            [e for e in events if pod_name in (e.involved_object.name or "")]
                        ))
                        continue
                
                # Terminated state patterns
                elif cs.state.terminated:
                    term_reason = cs.state.terminated.reason
                    
                    if term_reason == "OOMKilled":
                        incidents.append(_make_incident(
                            f"real-oom-{pod_name[:20]}",
                            f"{pod_name} OOMKilled",
                            ns, "high",
                            f"Pod {pod_name} was killed due to out-of-memory",
                            "Pod", pod_name, cs.image,
                            [{
                                "name": pod_name,
                                "phase": pod.status.phase,
                                "ready": cs.ready,
                                "restarts": cs.restart_count,
                                "reason": term_reason,
                                "node": pod.spec.node_name
                            }],
                            [e for e in events if pod_name in (e.involved_object.name or "")]
                        ))
                        continue
                    
                    elif term_reason == "Error" and cs.restart_count >= 3:
                        # Crashloop oscillation: Error + many restarts = crashloop
                        incidents.append(_make_incident(
                            f"real-crash-{pod_name[:20]}",
                            f"{pod_name} CrashLoopBackOff",
                            ns, "high",
                            f"Pod {pod_name} is in CrashLoopBackOff with {cs.restart_count} restarts",
                            "Pod", pod_name, cs.image,
                            [{
                                "name": pod_name,
                                "phase": pod.status.phase,
                                "ready": cs.ready,
                                "restarts": cs.restart_count,
                                "reason": "CrashLoopBackOff",
                                "node": pod.spec.node_name
                            }],
                            [e for e in events if pod_name in (e.involved_object.name or "")]
                        ))
                        continue
                    
                    elif term_reason == "StartError":
                        # Container start failure (e.g., permission denied)
                        incidents.append(_make_incident(
                            f"real-starterror-{pod_name[:20]}",
                            f"{pod_name} StartError",
                            ns, "high",
                            f"Pod {pod_name} container failed to start: {cs.state.terminated.message or 'unknown error'}",
                            "Pod", pod_name, cs.image,
                            [{
                                "name": pod_name,
                                "phase": pod.status.phase,
                                "ready": cs.ready,
                                "restarts": cs.restart_count,
                                "reason": term_reason,
                                "node": pod.spec.node_name
                            }],
                            [e for e in events if pod_name in (e.involved_object.name or "")]
                        ))
                        continue
                    
                    elif term_reason == "Error" and cs.restart_count < 3:
                        # Single failure with low restarts (e.g., permission denied)
                        incidents.append(_make_incident(
                            f"real-error-{pod_name[:20]}",
                            f"{pod_name} Error",
                            ns, "medium",
                            f"Pod {pod_name} container exited with error: {cs.state.terminated.message or 'unknown'}",
                            "Pod", pod_name, cs.image,
                            [{
                                "name": pod_name,
                                "phase": pod.status.phase,
                                "ready": cs.ready,
                                "restarts": cs.restart_count,
                                "reason": term_reason,
                                "node": pod.spec.node_name
                            }],
                            [e for e in events if pod_name in (e.involved_object.name or "")]
                        ))
                        continue
        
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
                incidents.append(_make_incident(
                    f"real-pvc-{pvc_name[:20]}",
                    f"PVC {pvc_name} Pending",
                    ns, "medium",
                    f"PVC {pvc_name} is Pending and not bound",
                    "PersistentVolumeClaim", pvc_name, None,
                    [],
                    [e for e in events if pvc_name in (e.involved_object.name or "")],
                    pvc=[{
                        "name": pvc_name,
                        "status": pvc.status.phase,
                        "capacity": str(pvc.spec.resources.requests.get("storage", "unknown")),
                        "storage_class": pvc.spec.storage_class_name or "unknown",
                        "available_classes": available_classes
                    }]
                ))
        
        # Check workload-level issues (Deployment, StatefulSet, DaemonSet)
        for deploy in deployments:
            ns = deploy.metadata.namespace
            deploy_name = deploy.metadata.name
            
            if deploy.status.replicas and deploy.status.replicas > 0:
                if deploy.status.ready_replicas is None or deploy.status.ready_replicas < deploy.status.replicas:
                    incidents.append(_make_incident(
                        f"real-deploy-{deploy_name[:20]}",
                        f"Deployment {deploy_name} has unavailable replicas",
                        ns, "high",
                        f"Deployment {deploy_name} has {deploy.status.ready_replicas or 0}/{deploy.status.replicas} replicas ready",
                        "Deployment", deploy_name, None,
                        [],
                        [e for e in events if deploy_name in (e.involved_object.name or "")]
                    ))
        
        for sts in statefulsets:
            ns = sts.metadata.namespace
            sts_name = sts.metadata.name
            
            if sts.status.replicas and sts.status.replicas > 0:
                if sts.status.ready_replicas is None or sts.status.ready_replicas < sts.status.replicas:
                    incidents.append(_make_incident(
                        f"real-sts-{sts_name[:20]}",
                        f"StatefulSet {sts_name} has unavailable replicas",
                        ns, "high",
                        f"StatefulSet {sts_name} has {sts.status.ready_replicas or 0}/{sts.status.replicas} replicas ready",
                        "StatefulSet", sts_name, None,
                        [],
                        [e for e in events if sts_name in (e.involved_object.name or "")]
                    ))
        
        for ds in daemonsets:
            ns = ds.metadata.namespace
            ds_name = ds.metadata.name
            
            if ds.status.desired_number_scheduled and ds.status.desired_number_scheduled > 0:
                if ds.status.number_ready is None or ds.status.number_ready < ds.status.desired_number_scheduled:
                    incidents.append(_make_incident(
                        f"real-ds-{ds_name[:20]}",
                        f"DaemonSet {ds_name} has unavailable pods",
                        ns, "high",
                        f"DaemonSet {ds_name} has {ds.status.number_ready or 0}/{ds.status.desired_number_scheduled} pods ready",
                        "DaemonSet", ds_name, None,
                        [],
                        [e for e in events if ds_name in (e.involved_object.name or "")]
                    ))
        
        # Check Service endpoint issues
        services = v1.list_service_for_all_namespaces().items
        for svc in services:
            ns = svc.metadata.namespace
            svc_name = svc.metadata.name
            
            if ns == "kube-system":
                continue
            
            # Check if service has no endpoints
            try:
                endpoints = v1.read_namespaced_endpoints(svc_name, ns)
                if not endpoints.subsets or all(len(subset.addresses or []) == 0 for subset in (endpoints.subsets or [])):
                    incidents.append(_make_incident(
                        f"real-svc-{svc_name[:20]}",
                        f"Service {svc_name} has no endpoints",
                        ns, "high",
                        f"Service {svc_name} has no ready endpoints",
                        "Service", svc_name, None,
                        [],
                        [e for e in events if svc_name in (e.involved_object.name or "")],
                        endpoints=[]
                    ))
            except Exception:
                # Endpoints might not exist yet
                pass
        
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