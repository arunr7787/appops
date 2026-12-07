import os
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

import agent
import guardrails
import rag
import reports
import tools

ROOT = Path(__file__).parent
PORT = int(os.getenv("PORT", "8810"))

app = FastAPI(title="AppOps Desk")
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")


@app.get("/health")
def health():
    return {"status": "ok", "app": "appops-desk"}


@app.get("/api/search")
def search(q: str = Query(..., min_length=2, max_length=300), k: int = Query(3, ge=1, le=5)):
    blocked = guardrails.check_text(q)
    if blocked:
        return {"query": q, "hits": [], "refused": blocked}
    return {"query": q, "hits": rag.retrieve(q, k)}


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


@app.post("/api/incidents/{incident_id}/diagnose")
def diagnose(incident_id: str):
    try:
        blocked = guardrails.check_incident(tools.get_incident(incident_id))
        if blocked:
            return {"incident_id": incident_id, "refused": blocked}
        return agent.diagnose(incident_id)
    except KeyError:
        raise HTTPException(404, "unknown incident")


@app.post("/api/incidents/{incident_id}/report")
def make_report(incident_id: str):
    try:
        if guardrails.check_incident(tools.get_incident(incident_id)):
            raise HTTPException(422, "out of scope: escalate to the platform team")
        r = reports.create(incident_id)
    except KeyError:
        raise HTTPException(404, "unknown incident")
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
        raise HTTPException(404, "report not found")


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
