import os
import time
import json
from pathlib import Path
from typing import Literal, Optional

from fastapi import Body, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

import actions
import agent
import ask
import evals
import feedback
import guardrails
import llm
import obs
import rag
import realcluster
import reports
import tools
from dashboard_auth import LoginGate

ROOT = Path(__file__).parent
PORT = int(os.getenv("PORT", "8810"))

app = FastAPI(title="AppOps Desk")
app.add_middleware(LoginGate)
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")


@app.on_event("startup")
def startup_event():
    """Start real-cluster detector on app startup."""
    try:
        realcluster.start_detector("lab")
        print("Real-cluster detector started")
    except Exception as e:
        print(f"Failed to start real-cluster detector: {e}")


@app.middleware("http")
async def log_requests(request: Request, call_next):
    if not request.url.path.startswith("/api/"):
        return await call_next(request)
    request.state.obs = {}
    start = time.perf_counter()
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
        return response
    finally:
        obs.write({"route": request.url.path, "method": request.method, "status": status,
                   "latency_ms": round((time.perf_counter() - start) * 1000, 1), **request.state.obs})


@app.get("/health")
def health():
    return {"status": "ok", "app": "appops-desk", "llm": llm.enabled()}


@app.post("/api/realcluster/start")
def start_realcluster(context: str = "lab"):
    """Start real-cluster detector background loop."""
    realcluster.start_detector(context)
    return {"status": "started", "context": context}


@app.post("/api/realcluster/stop")
def stop_realcluster():
    """Stop real-cluster detector."""
    realcluster.stop_detector()
    return {"status": "stopped"}


@app.get("/api/realcluster/status")
def realcluster_status():
    """Get detector status and cache info."""
    return {
        "running": realcluster._detector_running,
        "cache_age": time.time() - realcluster._cache["ts"] if realcluster._cache["ts"] else None,
        "incident_count": len(realcluster._cache["data"]["incidents"]) if realcluster._cache["data"] else 0
    }


@app.post("/api/realcluster/scan")
def trigger_scan(context: str = "lab"):
    """Trigger on-demand scan (for testing)."""
    incidents = realcluster.detect_failures(context)
    realcluster._cache["data"] = {"incidents": incidents, "ts": time.time()}
    realcluster._save_cache(realcluster._cache["data"])
    return {"incidents": len(incidents), "ids": [i["id"] for i in incidents]}


@app.get("/api/search")
def search(request: Request, q: str = Query(..., min_length=2, max_length=300), k: int = Query(3, ge=1, le=5)):
    blocked = guardrails.check_text(q)
    if blocked:
        request.state.obs.update(refused=blocked["reason"], hit_count=0)
        return {"query": q, "hits": [], "refused": blocked}
    hits = rag.retrieve(q, k)
    request.state.obs.update(hit_count=len(hits), hits=[[h["cite"], h["score"]] for h in hits])
    return {"query": q, "hits": hits}


@app.post("/api/ask")
def ask_question(request: Request, question: str = Body(..., embed=True, min_length=2, max_length=300)):
    r = ask.ask(question)
    if "refused" in r:
        request.state.obs.update(refused=r["refused"]["reason"], hit_count=0)
    else:
        request.state.obs.update(mode=r["mode"], tools=r.get("tools", []), hit_count=len(r["citations"]),
                                 hits=[c["cite"] for c in r["citations"]])
    return r


@app.post("/api/feedback")
def give_feedback(request: Request, vote: Literal["up", "down"] = Body(...), kind: Literal["ask", "diagnosis"] = Body(...),
                  ref: str = Body(..., min_length=2, max_length=300), id: Optional[str] = Body(None, max_length=32)):
    if kind == "diagnosis" and ref not in [i["id"] for i in tools.list_incidents()]:
        raise HTTPException(404, "unknown incident")
    try:
        entry = feedback.record(kind, ref, vote, id)
    except KeyError:
        raise HTTPException(404, "unknown feedback")
    request.state.obs.update(feedback=entry["id"], vote=vote)
    return {"id": entry["id"], "vote": vote}


@app.post("/api/reindex")
def reindex():
    return rag.build_index()


@app.get("/api/incidents")
def incidents():
    return {"incidents": tools.list_incidents()}


@app.get("/api/incidents/{incident_id}")
def incident(incident_id: str):
    try:
        return tools.get_incident(incident_id)
    except KeyError:
        raise HTTPException(404, "unknown incident")


@app.get("/api/incidents/{incident_id}/diagnosis")
def get_diagnosis(incident_id: str):
    """Get cached diagnosis for an incident, even if the incident is no longer live."""
    d = agent.get_cached_diagnosis(incident_id)
    if not d:
        raise HTTPException(404, "no cached diagnosis for this incident")
    return d


@app.post("/api/incidents/{incident_id}/diagnose")
def diagnose(request: Request, incident_id: str):
    try:
        inc = tools.get_incident(incident_id)
    except KeyError:
        raise HTTPException(404, "unknown incident")
    
    blocked = guardrails.check_incident(inc)
    if blocked:
        request.state.obs.update(refused=blocked["reason"], incident=incident_id)
        return {"incident_id": incident_id, "refused": blocked}
    
    d = agent.diagnose(incident_id)
    request.state.obs.update(incident=incident_id, category=d["category"], mode=d["mode"],
                             tools=[t["tool"] for t in d["tools"]], hit_count=len(d["citations"]),
                             hits=[c["cite"] for c in d["citations"]])
    return d


@app.post("/api/incidents/{incident_id}/report")
def make_report(incident_id: str):
    try:
        inc = tools.get_incident(incident_id)
    except KeyError:
        raise HTTPException(404, "unknown incident")
    
    if guardrails.check_incident(inc):
        raise HTTPException(422, "out of scope: escalate to the platform team")
    
    r = reports.create(incident_id)
    return {"id": r["id"], "url": f"/reports/{r['id']}"}


@app.get("/api/reports/{rid}")
def get_report(rid: str):
    try:
        return reports.load(rid)
    except KeyError:
        raise HTTPException(404, "report not found")


@app.get("/reports/{rid}", response_class=HTMLResponse)
def report_page(rid: str):
    try:
        return reports.render(reports.load(rid))
    except KeyError:
        return HTMLResponse(reports.missing(), status_code=404)


@app.get("/api/metrics")
def metrics():
    return {**obs.summary(), "feedback": feedback.summary(), "evals": evals.summary()}


@app.get("/metrics")
def metrics_page():
    return FileResponse(ROOT / "static" / "metrics.html")


@app.post("/api/incidents/{incident_id}/actions")
def request_action(request: Request, incident_id: str, step: int = Body(..., embed=True)):
    try:
        # Check guardrails if incident still exists, skip if gone (cached diagnosis)
        try:
            incident = tools.get_incident(incident_id)
            if guardrails.check_incident(incident):
                raise HTTPException(422, "out of scope: escalate to the platform team")
        except KeyError:
            # Incident gone, but we may have a cached diagnosis - actions.request handles the fallback
            pass
        act = actions.request(incident_id, step)
    except KeyError as e:
        raise HTTPException(404, str(e))
    except IndexError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))
    request.state.obs.update(incident=incident_id, action=act["id"], action_status=act["status"])
    return act


async def _decide(request: Request, aid: str, approve: bool):
    try:
        # Check if request has a body with an edited command
        body = None
        if request.headers.get("content-type") == "application/json":
            try:
                body_bytes = await request.body()
                if body_bytes:
                    body = json.loads(body_bytes.decode())
            except Exception:
                body = None
        cmd_override = body.get("cmd") if isinstance(body, dict) else None
        
        act = actions.decide(aid, approve, cmd=cmd_override)
    except KeyError:
        raise HTTPException(404, "unknown action")
    except ValueError as e:
        raise HTTPException(409, str(e))
    request.state.obs.update(action=aid, action_status=act["status"])
    return act


@app.post("/api/actions/{aid}/approve")
async def approve_action(request: Request, aid: str):
    return await _decide(request, aid, True)


@app.post("/api/actions/{aid}/reject")
async def reject_action(request: Request, aid: str):
    return await _decide(request, aid, False)


@app.get("/api/actions")
def list_actions(incident: str = None):
    return {"actions": actions.listing(incident)}


@app.get("/api/tools/{name}")
def run_tool(name: str, incident: str, pod: str = None):
    try:
        args = {"pod": pod} if pod else {}
        return {"tool": name, "result": tools.call_tool(name, incident, **args)}
    except PermissionError as e:
        raise HTTPException(403, str(e))
    except KeyError as e:
        raise HTTPException(404, str(e).strip("'\""))


@app.get("/")
def index():
    return FileResponse(ROOT / "static" / "index.html")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=PORT)
