"""Diagnose an incident: call tools -> classify from evidence -> retrieve playbooks -> fix plan."""
import re

import llm
import rag
import tools

QUERY = {
    "crashloop": "CrashLoopBackOff previous logs exit code config",
    "oom": "OOMKilled exit code 137 memory limit",
    "imagepull": "ImagePullBackOff ErrImagePull image tag registry",
    "probes": "readiness liveness probe failed path port",
    "pvc-pending": "PVC Pending storageclass unbound",
    "sts-volume": "StatefulSet volume Multi-Attach PVC pod stuck",
    "no-endpoints": "Service no endpoints selector labels",
    "pending": "Pod Pending scheduling PVC volume not bound",
    "pending-pvc": "PVC not found persistentvolumeclaim pending pod volume",
    "starterror": "StartError container start failed configuration invalid",
    "error": "Error container exited restart failed command permission",
}


def step(text, cmd=None, mutating=False):
    return {"text": text, "cmd": cmd, "mutating": mutating}


def _recreate_cmd(ns, name, wl, image, default_restart="Never", placeholder=False, suffix=""):
    """Faithful bare-pod recreate: preserves the pod's restart policy and command/args
    so re-running the step reproduces the failure. Falls back to placeholders when the
    detector did not capture them."""
    rp = wl.get("restart_policy") or ""
    if rp not in ("Always", "OnFailure", "Never"):
        rp = default_restart
    cmd = f'kubectl -n {ns} run {name} --image="{image}" --restart={rp}'
    container_cmd = wl.get("command")
    if container_cmd:
        cmd += f" -- {container_cmd}"
    elif placeholder:
        cmd += " -- '<command>'"
    return cmd + suffix


def gather(incident_id):
    """Pick tools from what the incident has; record why each was called."""
    inc = tools.get_incident(incident_id)
    plan = [("get_workload", "what is deployed"), ("list_pods", "pod phase and restarts"),
            ("get_events", "scheduler and kubelet messages"), ("get_logs", "why the container exits")]
    if inc["pvc"]:
        plan.append(("get_pvc", "workload mounts a PVC"))
    if inc["endpoints"]:
        plan.append(("get_endpoints", "workload is behind a Service"))
    calls = []
    for name, why in plan:
        calls.append({"tool": name, "why": why, "result": tools.call_tool(name, incident_id)})
    return inc, calls


def by_tool(calls):
    return {c["tool"]: c["result"] for c in calls}


def classify(inc, calls):
    t = by_tool(calls)
    events = " | ".join(t["get_events"])
    wl = t["get_workload"]
    pods = t["list_pods"]
    logs = " ".join(t["get_logs"].get("lines", []))
    name = wl["name"]
    ns = inc["namespace"]

    if re.search(r"ErrImagePull|ImagePullBackOff|Failed to pull image", events):
        # Find the most relevant pull-related event
        msg = next((e for e in t["get_events"] if re.search(r"pull image|ImagePullBackOff|ErrImagePull", e, re.IGNORECASE)), 
                   "Image pull failed")
        
        # Extract image name and suggest a valid tag
        image = wl['image']
        image_base = image.rsplit(':', 1)[0] if ':' in image else image
        suggested_image = f"{image_base}:v1" if image_base.endswith('/') or '/' in image_base else f"{image_base}:latest"
        
        # Build fix steps based on workload kind
        fix_steps = [
            step("Confirm the tag in the registry or CI release", 
                 f"kubectl -n {ns} describe pod {name} | grep -A5 'Image:'", 
                 False)
        ]
        
        if wl["kind"] == "Deployment":
            fix_steps.append(step(
                f"Point the Deployment at an existing tag (current: {image})", 
                f"kubectl -n {ns} set image deploy/{name} {name}={suggested_image}", 
                True
            ))
            fix_steps.append(step(
                "Watch the rollout", 
                f"kubectl -n {ns} rollout status deploy/{name}", 
                False
            ))
        elif wl["kind"] == "Pod":
            fix_steps.append(step(
                "Delete the Pod (cannot change image on a bare Pod)", 
                f"kubectl -n {ns} delete pod/{name}", 
                True
            ))
            fix_steps.append(step(
                f"Recreate the Pod with the correct image tag (current: {image}, suggested: {suggested_image})", 
                _recreate_cmd(ns, name, wl, suggested_image), 
                True
            ))
        else:
            fix_steps.append(step(
                f"Update the workload to use a valid image (current: {image}, suggested: {suggested_image})", 
                f"kubectl -n {ns} patch {wl['kind'].lower()}/{name} --type=json -p='[{{\"op\":\"replace\",\"path\":\"/spec/template/spec/containers/0/image\",\"value\":\"{suggested_image}\"}}]'", 
                True
            ))
        
        return "imagepull", f"The image tag in {name} does not exist in the registry ({wl['image']}).", [
            ("get_events", msg), ("list_pods", f"{len(pods)} pods in ImagePullBackOff, 0 containers started")], fix_steps

    if "OOMKilled" in events or any(p["reason"] == "OOMKilled" for p in pods):
        restarts = sum(p["restarts"] for p in pods)
        return "oom", f"{name} is OOMKilled: working set exceeds its {wl['memory_limit']} memory limit.", [
            ("get_workload", f"memory limit {wl['memory_limit']}, request {wl['memory_request']}"),
            ("list_pods", f"{restarts} restarts, reason OOMKilled"), ("get_logs", logs[-120:])], [
            step("Measure real peak usage during the batch job", f"kubectl -n {ns} top pod -l app={name}"),
            step("Raise the memory limit (for example 1Gi) and request", f"kubectl -n {ns} set resources deploy/{name} --limits=memory=1Gi --requests=memory=512Mi", True),
            step("Stream rows instead of loading all of them in memory", None)]

    if "Multi-Attach" in events:
        pvc = t["get_pvc"][0]
        return "sts-volume", f"Volume for {pvc['name']} is still attached to {pvc['attached_to']}, so the new pod cannot mount it.", [
            ("get_events", next(e for e in t["get_events"] if "Multi-Attach" in e)),
            ("get_pvc", f"{pvc['name']} Bound, {pvc['access_mode']}, attached to {pvc['attached_to']}")], [
            step("Confirm the old node is gone or drained", "kubectl get nodes"),
            step("Delete the stale VolumeAttachment so the volume can move", "kubectl delete volumeattachment <attachment-name>", True),
            step("Delete the stuck pod so the StatefulSet recreates it (never delete the PVC)", f"kubectl -n {ns} delete pod db-0", True)]

    pvcs = t.get("get_pvc")
    if isinstance(pvcs, list) and any(p["status"] == "Pending" for p in pvcs):
        p = next(p for p in pvcs if p["status"] == "Pending")
        available = p.get("available_classes", [])
        available_str = ", ".join(available) if available else "none available"
        class_hint = p['available_classes'][0] if available else "an existing class"
        return "pvc-pending", f"{p['name']} is Pending because storage class '{p['storage_class']}' does not exist (available: {available_str}).", [
            ("get_pvc", f"{p['name']} Pending, class {p['storage_class']}"),
            ("get_events", next((e for e in t["get_events"] if "not found" in e), "storage class not found"))], [
            step("Recreate the claim with an available class", f"kubectl -n {ns} delete pvc {p['name']}", True),
            step(f"Set storageClassName to {class_hint} in the manifest and apply", f"kubectl -n {ns} apply -f {p['name']}.yaml", True),
            step("Confirm the claim becomes Bound", f"kubectl -n {ns} get pvc {p['name']}")]

    ep = t.get("get_endpoints")
    if isinstance(ep, dict) and ep.get("addresses") == []:
        labels = wl.get("pod_labels", {})
        return "no-endpoints", f"Service {ep['service']} selects {ep['selector']} but pods are labelled {labels}, so it has no endpoints.", [
            ("get_endpoints", f"{ep['service']} selector {ep['selector']}, addresses []"),
            ("get_workload", f"pod labels {labels}"), ("list_pods", f"{len(pods)} pods Ready")], [
            step("Fix the Service selector to match the pod labels", f"kubectl -n {ns} edit svc {ep['service']}", True),
            step("Check endpoints are populated", f"kubectl -n {ns} get endpoints {ep['service']}")]

    if re.search(r"(Readiness|Liveness) probe failed", events):
        probe = wl["readiness_probe"]
        return "probes", f"The probe in {name} hits a path the app does not serve ({probe}); the app logs show a different health route.", [
            ("get_events", next(e for e in t["get_events"] if "Readiness" in e)),
            ("get_workload", probe), ("get_logs", logs[-140:])], [
            step("Change the probe path to the app's real health route (/health)", f"kubectl -n {ns} edit deploy/{name}", True),
            step("Add a startupProbe or raise initialDelaySeconds if startup is slow", None),
            step("Confirm pods turn Ready", f"kubectl -n {ns} get pods -l app={name}")]

    # StartError: container failed to start (exec not found, etc)
    if any(p["reason"] == "StartError" for p in pods):
        pod = next(p for p in pods if p["reason"] == "StartError")
        desc = inc.get("description", "")
        # Extract the actual error from description
        error_match = re.search(r"error during container init: (.+)$", desc)
        error_detail = error_match.group(1) if error_match else "container init failed"
        
        fix_steps = [
            step("Check the container command and entrypoint", 
                 f"kubectl -n {ns} describe pod {name} | grep -A10 'Command:'", 
                 False),
            step("Verify the image has the binary you're trying to run", 
                 f"kubectl -n {ns} run debug --image={wl['image']} --rm -it -- sh", 
                 False),
            step("Delete the Pod with the bad command", 
                 f"kubectl -n {ns} delete pod/{name}", 
                 True),
            step("Recreate with the correct command or entrypoint", 
                 _recreate_cmd(ns, name, wl, wl['image'], placeholder=True), 
                 True)
        ]
        
        return "starterror", f"{name} failed to start: {error_detail}", [
            ("list_pods", f"Pod {pod['name']} in StartError, restarts {pod['restarts']}"),
            ("get_workload", f"image {wl['image']}")], fix_steps

    # Error: container exited with error (exit code != 0)
    if any(p["reason"] == "Error" for p in pods) and all(p["restarts"] < 3 for p in pods):
        pod = next(p for p in pods if p["reason"] == "Error")
        
        fix_steps = [
            step("Check the logs for the error that caused the exit", 
                 f"kubectl -n {ns} logs {name}", 
                 False),
            step("Verify the command and its arguments are correct", 
                 f"kubectl -n {ns} describe pod {name} | grep -A5 'Command:'", 
                 False),
            step("Delete the Pod that exited with error", 
                 f"kubectl -n {ns} delete pod/{name}", 
                 True),
            step("Recreate with corrected command or configuration", 
                 _recreate_cmd(ns, name, wl, wl['image'] or 'busybox', placeholder=True), 
                 True)
        ]
        
        return "error", f"{name} exited with error (exit code likely non-zero)", [
            ("list_pods", f"Pod {pod['name']} in Error state, restarts {pod['restarts']}"),
            ("get_workload", f"image {wl['image'] or 'unknown'}")], fix_steps

    # Pending: pod cannot be scheduled (PVC not found, resource constraints, etc)
    if all(p["phase"] == "Pending" for p in pods):
        pod = pods[0]
        # Check if it's a PVC issue (events is a string, not a list)
        if "persistentvolumeclaim" in events and "not found" in events:
            pvc_error = events
            pvc_name = "unknown"
            pvc_match = re.search(r'persistentvolumeclaim "([^"]+)" not found', events)
            if pvc_match:
                pvc_name = pvc_match.group(1)
            
            fix_steps = [
                step("Check if the PVC exists", 
                     f"kubectl -n {ns} get pvc {pvc_name}", 
                     False),
                step("Create the missing PVC or fix the pod spec to reference an existing PVC", 
                     f"kubectl -n {ns} get pvc", 
                     False),
                step("Delete the Pending pod", 
                     f"kubectl -n {ns} delete pod/{name}", 
                     True),
                step("Recreate the pod once the PVC is available", 
                     _recreate_cmd(ns, name, wl, wl['image'] or 'busybox'), 
                     True)
            ]
            
            return "pending-pvc", f"{name} is Pending because PVC '{pvc_name}' does not exist", [
                ("list_pods", f"Pod {pod['name']} in Pending phase"),
                ("get_events", f"FailedScheduling: PVC '{pvc_name}' not found")], fix_steps
        else:
            # Generic scheduling failure
            fix_steps = [
                step("Check why the pod cannot be scheduled", 
                     f"kubectl -n {ns} describe pod {name} | grep -A10 'Events:'", 
                     False),
                step("Check node resources and taints", 
                     "kubectl get nodes -o wide", 
                     False),
                step("Delete the Pending pod", 
                     f"kubectl -n {ns} delete pod/{name}", 
                     True),
                step("Recreate once scheduling constraints are resolved", 
                     _recreate_cmd(ns, name, wl, wl['image'] or 'busybox'), 
                     True)
            ]
            
            return "pending", f"{name} is Pending and cannot be scheduled", [
                ("list_pods", f"Pod {pod['name']} in Pending phase, not scheduled"),
                ("get_events", "Scheduling failure")], fix_steps

    if "CrashLoopBackOff" in events or any(p["reason"] == "CrashLoopBackOff" for p in pods):
        logs_result = t["get_logs"]
        lines = logs_result.get("lines", [])
        err = next((l for l in lines if l.startswith(("ERROR", "FATAL"))), "see previous logs")
        log_summary = " / ".join(lines[-2:]) if lines else logs_result.get("note", "no logs")
        
        # Build fix plan steps based on workload kind and env_from availability
        fix_steps = []
        
        # Step 1: ConfigMap fix if env_from exists
        if wl["env_from"]:
            fix_steps.append(step(
                "Add the missing key to the referenced ConfigMap", 
                f"kubectl -n {ns} edit {wl['env_from']}", 
                True
            ))
        else:
            fix_steps.append(step(
                "Check the container logs for the startup error", 
                f"kubectl -n {ns} logs {name} --previous", 
                False
            ))
        
        # Step 2: Restart/rollout
        if wl["kind"] == "Deployment":
            fix_steps.append(step(
                "Roll the Deployment so pods reload config", 
                f"kubectl -n {ns} rollout restart deploy/{name}", 
                True
            ))
            fix_steps.append(step(
                "Watch restarts stop", 
                f"kubectl -n {ns} get pods -w", 
                False
            ))
        elif wl["kind"] == "Pod":
            # Bare pod - no controller will recreate it!
            fix_steps.append(step(
                "Bare pod: fix the issue and recreate it", 
                None, 
                False
            ))
            fix_steps.append(step(
                "Delete this pod (it won't be recreated automatically)", 
                f"kubectl -n {ns} delete pod/{name}", 
                True
            ))
            image = wl.get("image", "busybox")
            fix_steps.append(step(
                "Recreate with corrected spec", 
                _recreate_cmd(ns, name, wl, image, default_restart="OnFailure", suffix=" # or kubectl apply -f <yaml>"), 
                True
            ))
        else:
            fix_steps.append(step(
                "Restart the workload", 
                f"kubectl -n {ns} rollout restart {wl['kind'].lower()}/{name}", 
                True
            ))
            fix_steps.append(step(
                "Watch restarts stop", 
                f"kubectl -n {ns} get pods -w", 
                False
            ))
        
        return "crashloop", f"{name} exits at startup: {err}", [
            ("list_pods", f"{len(pods)} pods CrashLoopBackOff, restarts {max(p['restarts'] for p in pods)}"),
            ("get_logs", log_summary)], fix_steps

    return None


_DIAGNOSIS_CACHE = {}


def get_cached_diagnosis(incident_id):
    """Return cached diagnosis for a resolved incident, or None."""
    return _DIAGNOSIS_CACHE.get(incident_id)


def diagnose(incident_id, _fallback=None):
    """Diagnose an incident. If incident is gone and _fallback provided, use that instead."""
    # Only use the cache if the incident is no longer live; a live incident is
    # re-diagnosed so the summary reflects current state (and LLM failures retry).
    if _fallback is None and incident_id in _DIAGNOSIS_CACHE:
        try:
            tools.get_incident(incident_id)
        except KeyError:
            return _DIAGNOSIS_CACHE[incident_id]
    
    # Try to gather from live incident; fall back to _fallback or cache
    if _fallback is not None:
        inc = _fallback
        calls = None  # We'll build a minimal tool list from the fallback
    else:
        inc, calls = gather(incident_id)
    
    if calls is None:
        # Build synthetic calls list from fallback incident
        calls = [("get_workload", "what is deployed"), ("list_pods", "pod phase and restarts")]
    
    found = classify(inc, calls)
    if not found:
        return {"incident_id": incident_id, "category": "unknown", "root_cause": "Evidence does not match a known application failure pattern.",
                "confidence": "low", "evidence": [], "citations": [], "fix_plan": [step("Collect more evidence: logs, events, recent changes")],
                "tools": [{k: c[k] for k in ("tool", "why")} for c in calls], "mode": "rules"}
    cat, cause, evidence, fix = found
    hits = rag.retrieve(QUERY[cat], 2)
    result = {"incident_id": incident_id, "category": cat, "root_cause": cause, "confidence": "high",
              "evidence": [{"tool": t, "finding": f} for t, f in evidence],
              "citations": [{"cite": h["cite"], "title": h["title"], "text": h["text"]} for h in hits],
              "fix_plan": fix, "tools": [{k: c[k] for k in ("tool", "why")} for c in calls], "mode": "rules"}
    summary, err = llm.summarize(result)
    if summary:
        result.update(summary=summary, mode="llm+rules", model=llm.MODEL)
    elif err:
        result["llm_note"] = f"AI summary unavailable ({err}); showing the rule-based diagnosis."
    
    _DIAGNOSIS_CACHE[incident_id] = result
    return result
