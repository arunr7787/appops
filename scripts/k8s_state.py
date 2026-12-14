"""Save and restore the contents of the local cluster's namespaces (used by k8s.sh).

    k8s_state.py save|restore CLUSTER [--force]

save writes k8s-state/CLUSTER.json (the objects) and CLUSTER.md (a readable note). It exits
non-zero when anything could not be read, so k8s.sh does not delete the cluster.
"""
import json
import os
import pathlib
import subprocess
import sys
import time

NAMESPACES = os.environ.get("K8S_SAVE_NAMESPACES", "default appops-test").split()
STATE_DIR = pathlib.Path(__file__).resolve().parent.parent / "k8s-state"
HISTORY = 10

# Written by the cluster itself while it runs.
SKIP_TYPES = {"events", "events.events.k8s.io", "endpoints", "endpointslices.discovery.k8s.io",
              "controllerrevisions.apps", "leases.coordination.k8s.io", "pods.metrics.k8s.io"}

# Restore order. Kinds not listed (custom resources among them) go last.
ORDER = ["Namespace", "CustomResourceDefinition", "PriorityClass", "ClusterRole", "ClusterRoleBinding",
         "ServiceAccount", "Secret", "ConfigMap", "PersistentVolumeClaim", "LimitRange", "ResourceQuota",
         "Role", "RoleBinding", "Service", "Deployment", "StatefulSet", "DaemonSet", "ReplicaSet", "Job",
         "CronJob", "Pod", "HorizontalPodAutoscaler", "PodDisruptionBudget", "Ingress", "NetworkPolicy"]


def kubectl(cluster, *args, stdin=None):
    return subprocess.run(["kubectl", "--context", cluster, "--request-timeout=30s", *args],
                          input=stdin, capture_output=True, text=True)


def read(cluster, *args):
    done = kubectl(cluster, *args)
    if done.returncode:
        raise RuntimeError(done.stderr.strip() or "kubectl failed")
    return done.stdout


def items(cluster, types, *args):
    return json.loads(read(cluster, "get", ",".join(types), "-o", "json", *args))["items"]


def label(obj):
    meta = obj["metadata"]
    return f'{meta.get("namespace", "cluster")}/{obj["kind"]}/{meta["name"]}'


def built_in(obj):
    """True for objects every new cluster or namespace creates by itself."""
    kind, meta = obj["kind"], obj["metadata"]
    if kind == "ConfigMap":
        return meta["name"] == "kube-root-ca.crt"
    if kind == "Service":
        return meta["name"] == "kubernetes" and meta.get("namespace") == "default"
    if kind == "Secret":
        return obj.get("type") == "kubernetes.io/service-account-token"
    if kind == "ServiceAccount" and meta["name"] == "default":
        return not any([obj.get("imagePullSecrets"), meta.get("labels"), meta.get("annotations"),
                        "automountServiceAccountToken" in obj])
    return False


def without_owned(objects):
    """Drop objects whose owner is saved too: the owner recreates them."""
    uids = {o["metadata"].get("uid") for o in objects}
    return [o for o in objects
            if not any(r["uid"] in uids for r in o["metadata"].get("ownerReferences", []))]


def clean(obj):
    """Remove what belongs to the old cluster, so the object can be created in a new one."""
    obj = json.loads(json.dumps(obj))
    obj.pop("status", None)
    meta = obj["metadata"]
    for key in ("uid", "resourceVersion", "creationTimestamp", "generation", "managedFields",
                "selfLink", "ownerReferences", "deletionTimestamp", "deletionGracePeriodSeconds"):
        meta.pop(key, None)
    notes = meta.get("annotations", {})
    for key in list(notes):
        if key.startswith(("pv.kubernetes.io/", "volume.kubernetes.io/", "volume.beta.kubernetes.io/",
                           "deployment.kubernetes.io/")):
            notes.pop(key)

    kind, spec = obj["kind"], obj.get("spec", {})
    if kind == "Pod":
        spec.pop("nodeName", None)
        spec.pop("priority", None)  # set again from priorityClassName
        token = lambda name: name.startswith("kube-api-access-")  # added again by the cluster
        if "volumes" in spec:
            spec["volumes"] = [v for v in spec["volumes"] if not token(v["name"])]
        for box in spec.get("containers", []) + spec.get("initContainers", []):
            if "volumeMounts" in box:
                box["volumeMounts"] = [m for m in box["volumeMounts"] if not token(m["name"])]
    elif kind == "Service" and spec.get("clusterIP") != "None":
        spec.pop("clusterIP", None)
        spec.pop("clusterIPs", None)
    elif kind == "PersistentVolumeClaim":
        spec.pop("volumeName", None)
    elif kind == "Job" and not spec.get("manualSelector"):
        spec.pop("selector", None)
        for labels in (meta.get("labels", {}), spec["template"]["metadata"].get("labels", {})):
            for key in list(labels):
                if key.endswith("controller-uid"):
                    labels.pop(key)
    return obj


def cluster_wide(cluster):
    """Cluster-wide objects the saved namespaces depend on."""
    crds = items(cluster, ["customresourcedefinitions"])
    priorities = [p for p in items(cluster, ["priorityclasses"])
                  if not p["metadata"]["name"].startswith("system-")]
    bindings = [b for b in items(cluster, ["clusterrolebindings"])
                if any(s.get("namespace") in NAMESPACES for s in b.get("subjects") or [])]
    wanted = {b["roleRef"]["name"] for b in bindings}
    roles = [r for r in items(cluster, ["clusterroles"])
             if r["metadata"]["name"] in wanted
             and "kubernetes.io/bootstrapping" not in r["metadata"].get("labels", {})]
    return crds + priorities + roles + bindings


def collect(cluster):
    existing = {n["metadata"]["name"]: n for n in items(cluster, ["namespaces"])}
    saved = [n for n in NAMESPACES if n in existing]
    types = [t for t in read(cluster, "api-resources", "--verbs=list", "--namespaced", "-o", "name").split()
             if t not in SKIP_TYPES]
    found = []
    for name in saved:
        found += items(cluster, types, "-n", name)
    found = [o for o in without_owned(found) if not built_in(o)]
    spaces = [existing[n] for n in saved if n != "default"]
    others = sorted(set(existing) - set(NAMESPACES)
                    - {n for n in existing if n.startswith("kube-") or n == "local-path-storage"})
    return [clean(o) for o in spaces + cluster_wide(cluster) + found], others


def warnings(objects, others):
    out = [f"Namespace {n} is NOT saved and will be lost." for n in others]
    for obj in objects:
        spec = obj.get("spec", {})
        pod = spec if obj["kind"] == "Pod" else spec.get("template", {}).get("spec", {})
        for box in pod.get("containers", []) + pod.get("initContainers", []):
            if box.get("imagePullPolicy") == "Never":
                out.append(f'{label(obj)}: image {box["image"]} exists only inside the cluster.')
        if obj["kind"] == "PersistentVolumeClaim":
            out.append(f"{label(obj)}: the claim is saved, the data in the volume is NOT.")
    return out


def note(cluster, objects, warned):
    lines = [f"# Saved from cluster {cluster}", "", time.strftime("%Y-%m-%d %H:%M"),
             f"Namespaces: {', '.join(NAMESPACES)}", f"Objects: {len(objects)}", ""]
    for obj in objects:
        images = ", ".join(c["image"] for c in obj.get("spec", {}).get("containers", []))
        lines.append(f"- {label(obj)}" + (f" ({images})" if images else ""))
    if warned:
        lines += ["", "## Warnings", ""] + [f"- {w}" for w in warned]
    return "\n".join(lines) + "\n"


def save(cluster, force=False):
    target = STATE_DIR / f"{cluster}.json"
    failed = STATE_DIR / f"{cluster}.restore-failed"
    if failed.exists() and not force:
        raise RuntimeError(f"The last restore was incomplete, so saving now could lose objects. "
                           f"Check {failed}, then use: k8s-stop --force")
    objects, others = collect(cluster)
    if not objects and target.exists() and json.loads(target.read_text())["items"] and not force:
        raise RuntimeError("The namespaces are empty but the last save was not. "
                           "If that is intended, use: k8s-stop --force")
    STATE_DIR.mkdir(exist_ok=True)
    text = json.dumps({"apiVersion": "v1", "kind": "List", "items": objects}, indent=1)
    temp = target.with_suffix(".tmp")
    temp.touch(mode=0o600)
    temp.write_text(text)
    if [label(o) for o in json.loads(temp.read_text())["items"]] != [label(o) for o in objects]:
        raise RuntimeError("The saved file does not match the cluster.")
    if target.exists():
        os.replace(target, STATE_DIR / f"{cluster}-{time.strftime('%Y%m%d-%H%M%S')}.json")
        for old in sorted(STATE_DIR.glob(f"{cluster}-2*.json"))[:-HISTORY]:
            old.unlink()
    os.replace(temp, target)
    warned = warnings(objects, others)
    (STATE_DIR / f"{cluster}.md").write_text(note(cluster, objects, warned))
    failed.unlink(missing_ok=True)
    print(f"Saved {len(objects)} objects. List: {STATE_DIR / f'{cluster}.md'}")
    for line in warned:
        print(f"WARNING: {line}")


def rank(obj):
    return ORDER.index(obj["kind"]) if obj["kind"] in ORDER else len(ORDER)


def restore(cluster):
    target = STATE_DIR / f"{cluster}.json"
    if not target.exists():
        print("Nothing saved yet, so nothing to restore.")
        return
    pending = sorted(json.loads(target.read_text())["items"], key=rank)
    total, errors = len(pending), {}
    saved_at = time.strftime("%Y-%m-%d %H:%M", time.localtime(target.stat().st_mtime))
    print(f"Restoring {total} objects saved {saved_at}...")
    # Several passes: a new namespace or definition takes a moment to be usable.
    for attempt in range(5):
        left = []
        for obj in pending:
            extra = ["--server-side", "--force-conflicts"] if obj["kind"] == "CustomResourceDefinition" else []
            done = kubectl(cluster, "apply", *extra, "-f", "-", stdin=json.dumps(obj))
            if done.returncode:
                left.append(obj)
                errors[label(obj)] = done.stderr.strip()
        pending = left
        if not pending:
            break
        time.sleep(3)
    failed = STATE_DIR / f"{cluster}.restore-failed"
    if pending:
        failed.write_text("".join(f"{label(o)}: {errors[label(o)]}\n" for o in pending))
        raise RuntimeError(f"Restored {total - len(pending)} of {total}. Not restored, see {failed}")
    failed.unlink(missing_ok=True)
    print(f"Restored {total} of {total}.")


def main(argv):
    action, cluster = argv[0], argv[1]
    try:
        save(cluster, "--force" in argv) if action == "save" else restore(cluster)
    except (RuntimeError, OSError, ValueError, KeyError) as error:
        print(f"k8s {action} failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
