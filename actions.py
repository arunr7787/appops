"""Approval and execution for mutating fix steps."""
import json
import os
import secrets
import subprocess
import threading
import time
from pathlib import Path

import agent

FILE = Path(os.getenv("APPOPS_ACTIONS", Path(__file__).parent / "data" / "actions.json"))

# Serializes load-modify-save cycles on actions.json (uvicorn runs routes in
# a threadpool, so concurrent approvals could otherwise clobber each other).
_lock = threading.Lock()


def _load():
    return json.loads(FILE.read_text()) if FILE.exists() else {}


def _save(data):
    FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = FILE.with_suffix(".json.tmp")  # atomic replace: readers never see a half-written file
    tmp.write_text(json.dumps(data, indent=1))
    os.replace(tmp, FILE)


def request(incident_id, step_no):
    """The command comes from the server-side fix plan, never from the client."""
    # Use cached diagnosis if available (incident may be gone)
    if incident_id not in agent._DIAGNOSIS_CACHE:
        # No cache and incident is gone - we can't build a plan
        try:
            plan = agent.diagnose(incident_id)["fix_plan"]
        except KeyError:
            raise KeyError(f"incident {incident_id} no longer exists and was never diagnosed")
    else:
        plan = agent._DIAGNOSIS_CACHE[incident_id]["fix_plan"]
    
    if not 0 <= step_no < len(plan):
        raise IndexError("no such fix step")
    step = plan[step_no]
    if not step["mutating"]:
        raise ValueError("step is read-only; no approval needed")
    aid = secrets.token_hex(4)
    entry = {"id": aid, "incident_id": incident_id, "step": step_no, "text": step["text"], "cmd": step["cmd"],
             "status": "pending_approval", "created": time.strftime("%Y-%m-%d %H:%M:%S"), "decided": None}
    with _lock:
        data = _load()
        data[aid] = entry
        _save(data)
    return entry


def execute_command(cmd, timeout=30):
    """Execute a shell command and return result dict with output, error, and status."""
    # Ensure PATH includes common locations (Homebrew, user bin, etc.)
    env = os.environ.copy()
    additional_paths = [
        "/opt/homebrew/bin",  # Homebrew on Apple Silicon
        "/usr/local/bin",     # Homebrew on Intel
        os.path.expanduser("~/.local/bin"),
    ]
    current_path = env.get("PATH", "")
    env["PATH"] = current_path + ":" + ":".join(p for p in additional_paths if p not in current_path)
    
    try:
        result = subprocess.run(
            cmd,
            shell=True,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=env
        )
        return {
            "success": result.returncode == 0,
            "returncode": result.returncode,
            "stdout": result.stdout.strip(),
            "stderr": result.stderr.strip(),
            "executed_at": time.strftime("%Y-%m-%d %H:%M:%S")
        }
    except subprocess.TimeoutExpired:
        return {
            "success": False,
            "returncode": -1,
            "stdout": "",
            "stderr": f"Command timed out after {timeout} seconds",
            "executed_at": time.strftime("%Y-%m-%d %H:%M:%S")
        }
    except Exception as e:
        return {
            "success": False,
            "returncode": -1,
            "stdout": "",
            "stderr": str(e),
            "executed_at": time.strftime("%Y-%m-%d %H:%M:%S")
        }


def decide(aid, approve, cmd=None):
    # Lock held across execution too: approvals mutate cluster state and are
    # serialized, which also keeps the pending_approval check race-free.
    with _lock:
        data = _load()
        if aid not in data:
            raise KeyError(aid)
        a = data[aid]
        if a["status"] != "pending_approval":
            raise ValueError(f"already {a['status']}")

        # Use override command if provided (for editable commands with placeholders)
        cmd_to_run = cmd if (cmd and approve) else a["cmd"]

        if approve:
            # Execute the command
            exec_result = execute_command(cmd_to_run)
            a["status"] = "executed" if exec_result["success"] else "failed"
            a["execution"] = exec_result
            a["cmd"] = cmd_to_run  # Store the actual command that was run
            a["note"] = (
                f"✅ Command executed successfully (exit code {exec_result['returncode']})" 
                if exec_result["success"] 
                else f"❌ Command failed (exit code {exec_result['returncode']}): {exec_result['stderr']}"
            )
        else:
            a["status"] = "rejected"
            a["note"] = "❌ Rejected. Nothing was run."

        a["decided"] = time.strftime("%Y-%m-%d %H:%M:%S")
        _save(data)
        return a


def listing(incident_id=None):
    with _lock:
        rows = list(_load().values())
    return [a for a in rows if not incident_id or a["incident_id"] == incident_id]
