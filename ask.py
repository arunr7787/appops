"""Answer a question from incident evidence or, failing that, the playbooks."""
import re

import agent
import guardrails
import llm
import rag
import tools

DIAGNOSTIC = re.compile(r"\b(why|what|how|wrong|fix\w*|fail\w*|crash\w*|down|errors?|broken|stuck|pending|refus\w*|restart\w*)\b", re.I)
CHANGE = re.compile(r"^\s*((please|can you|could you|just|go ahead and)\s+)*(delete|restart|scale|apply|patch|drain|cordon|rollback|edit)\b", re.I)


FILLER = {"a", "an", "the", "i", "my", "is", "are", "do", "does", "can", "how", "why", "what", "when",
          "fix", "pod", "pods", "to", "it", "on", "in", "of"}


def search(question):
    terms = [t for t in rag.tokens(question) if t not in FILLER]
    return rag.retrieve(" ".join(terms) or question, 2)


def find_incident(question):
    """Incident id or workload name mentioned in the question."""
    q = question.lower()
    for item in tools.list_incidents():
        inc = tools.get_incident(item["id"])
        for key in (inc["id"], inc["workload"]["name"]):
            if re.search(rf"(?<![\w-]){re.escape(key)}(?![\w])", q):
                return inc
    return None


def check(question, inc):
    if inc and CHANGE.search(question):
        return {"reason": "mutation", "message": guardrails.REFUSALS["mutation"]}
    blocked = guardrails.check_text(question)
    # naming a known workload makes "why is payments failing" on topic
    if blocked and blocked["reason"] == "off_topic" and inc and DIAGNOSTIC.search(question):
        blocked = None
    if not blocked and inc:
        blocked = guardrails.check_incident(inc)
    return blocked


def from_playbooks(question):
    hits = search(question)
    if not hits:
        return {"answer": "No playbook covers that. Name an incident or describe the pod symptom.",
                "citations": [], "mode": "rules"}
    doc = hits[0]["cite"].split("#")[0]
    chunks = [c for c in rag.load_index() if c["doc"] == doc]
    fix = next((line for c in chunks for line in c["text"].splitlines() if line.startswith("Fix:")), None)
    out = {"answer": f"Closest playbook: {hits[0]['title']}. {fix or hits[0]['text']}",
           "citations": [{k: h[k] for k in ("cite", "title", "text")} for h in hits], "mode": "rules"}
    text, err = llm.answer(question, out["citations"])
    if text:
        out.update(answer=text, mode="llm+rules", model=llm.MODEL)
    elif err:
        out["llm_note"] = f"AI answer unavailable ({err}); showing the playbook text."
    return out


def from_incident(inc):
    d = agent.diagnose(inc["id"])
    answer = d.get("summary") or f"{d['root_cause']} First step: {d['fix_plan'][0]['text']}."
    out = {"answer": answer, "citations": d["citations"], "mode": d["mode"], "incident_id": inc["id"],
           "tools": [t["tool"] for t in d["tools"]]}
    for key in ("model", "llm_note"):
        if key in d:
            out[key] = d[key]
    return out


def ask(question):
    inc = find_incident(question)
    blocked = check(question, inc)
    if blocked:
        return {"question": question, "refused": blocked}
    return {"question": question, **(from_incident(inc) if inc else from_playbooks(question))}
