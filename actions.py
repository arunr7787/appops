"""Approval stub for mutating fix steps. Nothing is ever executed here."""
import json
import os
import secrets
import time
from pathlib import Path

import agent

FILE = Path(os.getenv("APPOPS_ACTIONS", Path(__file__).parent / "data" / "actions.json"))


def _load():
    return json.loads(FILE.read_text()) if FILE.exists() else {}


def _save(data):
    FILE.parent.mkdir(parents=True, exist_ok=True)
    FILE.write_text(json.dumps(data, indent=1))


def request(incident_id, step_no):
    """The command comes from the server-side fix plan, never from the client."""
    plan = agent.diagnose(incident_id)["fix_plan"]
    if not 0 <= step_no < len(plan):
        raise IndexError("no such fix step")
    step = plan[step_no]
    if not step["mutating"]:
        raise ValueError("step is read-only; no approval needed")
    aid = secrets.token_hex(4)
    data = _load()
    data[aid] = {"id": aid, "incident_id": incident_id, "step": step_no, "text": step["text"], "cmd": step["cmd"],
                 "status": "pending_approval", "created": time.strftime("%Y-%m-%d %H:%M:%S"), "decided": None}
    _save(data)
    return data[aid]


def decide(aid, approve):
    data = _load()
    if aid not in data:
        raise KeyError(aid)
    a = data[aid]
    if a["status"] != "pending_approval":
        raise ValueError(f"already {a['status']}")
    a["status"] = "approved_dry_run" if approve else "rejected"
    a["decided"] = time.strftime("%Y-%m-%d %H:%M:%S")
    a["note"] = ("Approved as a dry run. AppOps Desk is read-only and did not run anything; "
                 "run the command yourself if you agree.") if approve else "Rejected. Nothing was run."
    _save(data)
    return a


def listing(incident_id=None):
    rows = list(_load().values())
    return [a for a in rows if not incident_id or a["incident_id"] == incident_id]
