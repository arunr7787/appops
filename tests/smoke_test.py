import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

BASE = "http://127.0.0.1:8810"


def get(path):
    with urllib.request.urlopen(BASE + path, timeout=5) as r:
        return r.status, r.read().decode()


def check_ui(html):
    assert "<title>AppOps Desk</title>" in html
    assert "Hanken+Grotesk" in html and "JetBrains+Mono" in html
    assert 'name="viewport"' in html
    css = (ROOT / "static" / "style.css").read_text()
    assert "--bg: #070708" in css and "--accent: #d4d0ff" in css
    assert "@media (max-width" in css


def run_local():
    from fastapi.testclient import TestClient
    import app as appmod

    c = TestClient(appmod.app)
    assert c.get("/health").json()["status"] == "ok"
    r = c.get("/")
    assert r.status_code == 200
    check_ui(r.text)
    hits = c.get("/api/search", params={"q": "ImagePullBackOff unauthorized registry"}).json()["hits"]
    assert hits and hits[0]["cite"].startswith("imagepull#")
    assert c.get("/api/search", params={"q": "x"}).status_code == 422
    assert c.post("/api/reindex").json()["docs"] == 7


def run_live():
    s, body = get("/health")
    assert s == 200 and '"ok"' in body
    s, html = get("/")
    assert s == 200
    check_ui(html)
    s, body = get("/api/search?q=pvc+pending+storageclass")
    assert s == 200 and "pvc-pending#" in body


if __name__ == "__main__":
    if "--live-only" not in sys.argv:
        run_local()
    run_live()
    print("smoke ok")
