import os
from pathlib import Path

from fastapi import FastAPI, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

import rag

ROOT = Path(__file__).parent
PORT = int(os.getenv("PORT", "8810"))

app = FastAPI(title="AppOps Desk")
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")


@app.get("/health")
def health():
    return {"status": "ok", "app": "appops-desk"}


@app.get("/api/search")
def search(q: str = Query(..., min_length=2, max_length=300), k: int = Query(3, ge=1, le=5)):
    return {"query": q, "hits": rag.retrieve(q, k)}


@app.post("/api/reindex")
def reindex():
    return rag.build_index()


@app.get("/")
def index():
    return FileResponse(ROOT / "static" / "index.html")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=PORT)
