"""Optional OpenAI step. Without OPENAI_API_KEY the desk stays rule-based."""
import json
import os
import urllib.request

MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
URL = "https://api.openai.com/v1/chat/completions"
TIMEOUT = 15

SYSTEM = (
    "You are a Kubernetes application incident assistant. Write a 2-3 sentence summary for an on-call "
    "engineer using ONLY the evidence and playbook excerpts provided. Do not invent cluster state, "
    "names, or numbers. Cite playbook ids in square brackets like [crashloop#0]. Never suggest "
    "control-plane changes."
)


def enabled():
    return bool(os.getenv("OPENAI_API_KEY"))


def _call(messages):
    body = json.dumps({"model": MODEL, "messages": messages, "max_tokens": 220, "temperature": 0.2}).encode()
    req = urllib.request.Request(URL, body, {"Content-Type": "application/json",
                                            "Authorization": "Bearer " + os.environ["OPENAI_API_KEY"]})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return json.load(r)["choices"][0]["message"]["content"].strip()


ANSWER = (
    "You are a Kubernetes application incident assistant. Answer the question in 2-4 sentences using ONLY "
    "the playbook excerpts provided. If they do not cover it, say so. Cite playbook ids in square brackets. "
    "Never suggest control-plane changes."
)


def answer(question, citations):
    """Return (answer, None) or (None, short reason). Never raises."""
    if not enabled():
        return None, None
    docs = "\n".join(f"[{c['cite']}] {c['text']}" for c in citations)
    try:
        return _call([{"role": "system", "content": ANSWER},
                      {"role": "user", "content": f"Question: {question}\nPlaybooks:\n{docs}"}]), None
    except Exception as e:
        return None, type(e).__name__


def summarize(result):
    """Return (summary, None) or (None, short reason). Never raises."""
    if not enabled():
        return None, None
    evidence = "\n".join(f"- [{e['tool']}] {e['finding']}" for e in result["evidence"])
    docs = "\n".join(f"[{c['cite']}] {c['text']}" for c in result["citations"])
    user = f"Root cause (rule-based): {result['root_cause']}\nEvidence:\n{evidence}\nPlaybooks:\n{docs}"
    try:
        return _call([{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}]), None
    except Exception as e:
        return None, type(e).__name__
