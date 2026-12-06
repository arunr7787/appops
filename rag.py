import json
import math
import re
from pathlib import Path

ROOT = Path(__file__).parent
DOCS = ROOT / "data" / "playbooks"
INDEX = ROOT / "data" / "index.json"
CHUNK_WORDS = 90


def load_docs():
    for p in sorted(DOCS.glob("*.md")):
        text = p.read_text()
        title = text.splitlines()[0].lstrip("# ").strip()
        yield p.stem, title, text


def chunk(text, size=CHUNK_WORDS):
    """Split on blank lines, then pack paragraphs up to ~size words."""
    out, cur = [], []
    for para in re.split(r"\n\s*\n", text):
        para = para.strip()
        if not para or para.startswith("# "):
            continue
        if cur and sum(len(c.split()) for c in cur) + len(para.split()) > size:
            out.append("\n".join(cur))
            cur = []
        cur.append(para)
    if cur:
        out.append("\n".join(cur))
    return out


def build_index():
    chunks = []
    for doc_id, title, text in load_docs():
        for i, body in enumerate(chunk(text)):
            chunks.append({"id": f"{doc_id}#{i}", "doc": doc_id, "title": title, "text": body})
    INDEX.write_text(json.dumps({"chunks": chunks}, indent=1))
    return {"docs": len({c["doc"] for c in chunks}), "chunks": len(chunks)}


def load_index():
    if not INDEX.exists():
        build_index()
    return json.loads(INDEX.read_text())["chunks"]


def tokens(text):
    return re.findall(r"[a-z0-9]+", text.lower())


def retrieve(query, k=3):
    """BM25 over chunks. Returns top-k hits with score and a citation id."""
    chunks = load_index()
    docs = [tokens(c["title"] + " " + c["text"]) for c in chunks]
    avg = sum(len(d) for d in docs) / len(docs)
    q = set(tokens(query))
    df = {t: sum(1 for d in docs if t in d) for t in q}
    hits = []
    for c, d in zip(chunks, docs):
        score = 0.0
        for t in q:
            tf = d.count(t)
            if not tf:
                continue
            idf = math.log(1 + (len(docs) - df[t] + 0.5) / (df[t] + 0.5))
            score += idf * tf * 2.2 / (tf + 1.2 * (0.25 + 0.75 * len(d) / avg))
        if score > 0:
            hits.append({"cite": c["id"], "title": c["title"], "text": c["text"], "score": round(score, 3)})
    hits.sort(key=lambda h: -h["score"])
    return hits[:k]


if __name__ == "__main__":
    print(build_index())
