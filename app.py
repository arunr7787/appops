import os
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

ROOT = Path(__file__).parent
PORT = int(os.getenv("PORT", "8810"))

app = FastAPI(title="AppOps Desk")
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")


@app.get("/health")
def health():
    return {"status": "ok", "app": "appops-desk"}


@app.get("/")
def index():
    return FileResponse(ROOT / "static" / "index.html")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=PORT)
