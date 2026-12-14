#!/bin/bash
# Local Kubernetes on Apple's container tool: k8s.sh start|stop|save [cluster, default lab] [--force]
# Stop deletes the cluster: a stopped one cannot be started again (container 1.7.1).
# So stop first saves the default and appops-test namespaces, and start restores them (k8s_state.py).
action="${1:-}"
name="lab"
force=""
for arg in "${@:2}"; do
    case "$arg" in --force) force="--force" ;; *) name="$arg" ;; esac
done
state_tool="$(cd "$(dirname "$0")" && pwd)/k8s_state.py"

state() { container cluster ls 2>/dev/null | awk -v n="$1" '$1 == n {print $NF}'; }
services() { pgrep -f '^/opt/homebrew/[^ ]*/container/[^ ]*/(cli/container-apiserver|libexec/container/plugins/)'; }

case "$action" in
start)
    container system start >/dev/null || exit 1
    case "$(state "$name")" in
        running) echo "Cluster $name is already running."; exit 0 ;;
        stopped) echo "Cluster $name is stopped and cannot be started again. Replacing it."
                 container cluster delete --name "$name" || exit 1 ;;
    esac
    echo "Creating cluster $name (a few minutes)..."
    container cluster create --name "$name" --cpus 4 --memory 4g || exit 1
    kubectl config use-context "$name" >/dev/null && kubectl get nodes || exit 1
    python3 -I "$state_tool" restore "$name" || exit 1
    ;;
save)
    python3 -I "$state_tool" save "$name" $force || exit 1
    ;;
stop)
    container system start >/dev/null || exit 1     # deleting needs the services
    current=$(state "$name")
    if [ "$current" = "running" ]; then
        python3 -I "$state_tool" save "$name" $force || { echo "Cluster $name was NOT deleted."; exit 1; }
    elif [ -n "$current" ]; then
        echo "Cluster $name is $current and cannot be read. Keeping the last save."
    fi
    if [ -n "$current" ]; then
        container cluster delete --name "$name" || exit 1
        echo "Deleted cluster $name."
    fi
    others=$(container cluster ls 2>/dev/null | awk 'NR > 1 && $NF == "running" {print $1}')
    if [ -n "$others" ]; then
        echo "Left the services running: still in use by" $others
        exit 0
    fi
    # Other containers (such as Hermes) are not in "cluster ls": each VM has its own runtime process.
    sleep 2
    if pgrep -fl 'container-runtime-linux start' | grep -qv "/containers/$name "; then
        echo "Left the services running: another container is using them."
        exit 0
    fi
    container system stop >/dev/null 2>&1
    sleep 2
    # "system stop" can leave its processes behind.
    left=$(services) && kill $left 2>/dev/null
    sleep 2
    if services >/dev/null; then echo "Still running:"; services; exit 1; fi
    echo "Kubernetes and the container services are stopped."
    pgrep -f llama-server >/dev/null && echo "Qwen4 is still loaded (about 15 GB). Free it with: qwen4-unload"
    exit 0
    ;;
*)
    echo "usage: k8s.sh start|stop|save [cluster] [--force]"; exit 2 ;;
esac
