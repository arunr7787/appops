import html
import json
import re
import secrets
from datetime import datetime, timezone
from pathlib import Path

import agent
import tools

DIR = Path(__file__).parent / "data" / "reports"
ID_RE = re.compile(r"^[a-f0-9]{10}$")


def create(incident_id):
    inc = tools.get_incident(incident_id)
    d = agent.diagnose(incident_id)
    rid = secrets.token_hex(5)
    report = {"id": rid, "created": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
              "incident": {k: inc[k] for k in ("id", "title", "namespace", "severity", "description")},
              "diagnosis": d}
    DIR.mkdir(parents=True, exist_ok=True)
    (DIR / f"{rid}.json").write_text(json.dumps(report, indent=1))
    return report


def load(rid):
    if not ID_RE.match(rid):
        raise KeyError(rid)
    p = DIR / f"{rid}.json"
    if not p.exists():
        raise KeyError(rid)
    return json.loads(p.read_text())


def page(title, body):
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<link rel="icon" href="/static/favicon.svg" type="image/svg+xml">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Hanken+Grotesk:wght@400;600;700&family=JetBrains+Mono&display=swap" rel="stylesheet">
<link rel="stylesheet" href="/static/style.css"></head>
<body><header class="top"><a class="brand" href="/">AppOps <span>Desk</span></a><nav><a href="/">Incidents</a><a href="/#/ask">Ask</a><a href="/metrics">Metrics</a></nav></header>
<main>
{body}
</main></body></html>"""


def missing():
    return page("Report not found · AppOps Desk", """<h1>Report not found</h1>
<p class="sub">This link does not match a saved report. Open the incident and create a new one.</p>
<p><a href="/">← All incidents</a></p>""")


def render(r):
    e = html.escape
    i, d = r["incident"], r["diagnosis"]
    ev = "".join(f"<li><span class='tag'>{e(x['tool'])}</span> {e(x['finding'])}</li>" for x in d["evidence"])
    cites = "".join(f"<div class='card'><span class='tag'>{e(c['cite'])}</span> <strong>{e(c['title'])}</strong><pre>{e(c['text'])}</pre></div>" for c in d["citations"])
    fix = "".join(
        f"<li>{e(s['text'])}" + (f"<pre>{e(s['cmd'])}</pre>" if s["cmd"] else "")
        + ("<span class='tag sev-med'>needs approval</span>" if s["mutating"] else "") + "</li>"
        for s in d["fix_plan"])
    return page(f"{e(i['title'])} · AppOps Desk Report", f"""<p class="muted">Incident report {e(r['id'])} · {e(r['created'])}</p>
<div class="row"><h1>{e(i['title'])}</h1><span class="tag sev-{e(i['severity'])}">{e(i['severity'])}</span></div>
<p class="sub">{e(i['namespace'])} · {e(i['id'])}</p>
<h2>Root cause</h2><div class="card"><strong>{e(d['root_cause'])}</strong><div class="muted">{e(d['category'])} · confidence {e(d['confidence'])} · {e(d['mode'])}</div></div>
<h2>Evidence</h2><div class="card"><ul>{ev or '<li>No matching evidence.</li>'}</ul></div>
<h2>Playbook citations</h2>{cites or '<div class="muted">No playbook matched.</div>'}
<h2>Fix plan</h2><div class="card"><ol>{fix}</ol></div>
<p class="muted">Synthetic data. Mutating steps are proposals and require approval.</p>""")
