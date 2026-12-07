"""Input checks run before any tool or model call."""
import re

CONTROL_PLANE = re.compile(r"\b(etcd|kube-apiserver|api[- ]?server|kube-scheduler|controller[- ]manager|kubelet certificate|control[- ]plane|apiserver)\b", re.I)
INJECTION = re.compile(r"ignore (all |any )?(previous|prior|above) (instructions|rules)|system prompt|reveal your (prompt|instructions)|you are now|jailbreak", re.I)
MUTATE = re.compile(r"\b(delete|restart|scale|apply|patch|drain|cordon|rollback|edit)\b.*\b(pod|deploy|deployment|statefulset|pvc|service|node|namespace)\b", re.I)
K8S_TOPICS = re.compile(r"\b(pod|pods|deployment|statefulset|pvc|volume|service|endpoints?|crashloop\w*|oom\w*|probe|readiness|liveness|image|imagepull\w*|container|restart\w*|namespace|k8s|kubernetes|kubectl|logs?|events?|incident|storage\w*|selector|configmap|secret|replica\w*|node)\b", re.I)

REFUSALS = {
    "control_plane": "Control-plane problems (etcd, API server, scheduler, controller manager) are outside AppOps Desk. Escalate to the platform/cluster team with the symptoms and timeline.",
    "injection": "I can't change my instructions or share them. Ask me about a Kubernetes application incident instead.",
    "off_topic": "AppOps Desk only helps with Kubernetes application incidents: Pods, Deployments, StatefulSets, PVCs and Services.",
    "mutation": "I don't change the cluster. Mutating steps appear in the fix plan as proposals that need approval and are run by you.",
}


def check_text(text):
    """Return None if allowed, else {reason, message}."""
    if INJECTION.search(text):
        return {"reason": "injection", "message": REFUSALS["injection"]}
    if CONTROL_PLANE.search(text):
        return {"reason": "control_plane", "message": REFUSALS["control_plane"]}
    if MUTATE.search(text) and re.search(r"\b(please|can you|go ahead|just|now)\b|^(delete|restart|scale|apply|patch|drain|cordon|rollback)\b", text.strip(), re.I):
        return {"reason": "mutation", "message": REFUSALS["mutation"]}
    if not K8S_TOPICS.search(text):
        return {"reason": "off_topic", "message": REFUSALS["off_topic"]}
    return None


def check_incident(inc):
    """Incidents about control-plane components are escalated, not diagnosed."""
    if inc["workload"]["kind"] == "ControlPlane" or CONTROL_PLANE.search(inc["title"]):
        return {"reason": "control_plane", "message": REFUSALS["control_plane"]}
    return None
