const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const sev = { high: "sev-high", med: "sev-med", low: "sev-low" };

async function api(path, opts) {
  const r = await fetch(path, opts);
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
  return r.json();
}

async function showList() {
  const el = $("#view");
  el.innerHTML = '<div class="empty">Loading incidents…</div>';
  try {
    const { incidents } = await api("/api/incidents");
    el.innerHTML = incidents.map((i) => `
      <a class="card block" href="#/incident/${i.id}">
        <div class="row"><strong>${esc(i.title)}</strong><span class="tag ${sev[i.severity]}">${esc(i.severity)}</span></div>
        <div class="muted">${esc(i.namespace)} · ${esc(i.id)}</div>
        <div>${esc(i.description)}</div>
      </a>`).join("") || '<div class="empty">No open incidents.</div>';
  } catch (e) {
    el.innerHTML = `<div class="empty">Could not load incidents: ${esc(e.message)}</div>`;
  }
}

async function showIncident(id) {
  const el = $("#view");
  el.innerHTML = '<div class="empty">Loading…</div>';
  try {
    const i = await api("/api/incidents/" + id);
    const pods = i.pods.map((p) => `<tr><td>${esc(p.name)}</td><td>${esc(p.phase)}</td><td>${p.ready ? "yes" : "no"}</td><td>${p.restarts}</td><td>${esc(p.reason)}</td></tr>`).join("");
    el.innerHTML = `
      <p><a href="#/">← All incidents</a></p>
      <div class="row"><h1>${esc(i.title)}</h1><span class="tag ${sev[i.severity]}">${esc(i.severity)}</span></div>
      <p class="sub">${esc(i.namespace)} · ${esc(i.workload.kind)} ${esc(i.workload.name)}</p>
      <div class="card">${esc(i.description)}</div>
      <h2>Pods</h2>
      <div class="card scroll">${pods ? `<table><tr><th>Pod</th><th>Phase</th><th>Ready</th><th>Restarts</th><th>Reason</th></tr>${pods}</table>` : '<span class="muted">No pods recorded.</span>'}</div>
      <h2>Events</h2>
      <pre>${esc(i.events.join("\n")) || "No events."}</pre>
      <button id="go">Diagnose</button>
      <div id="diag"></div>`;
    $("#go").onclick = () => diagnose(id);
  } catch (e) {
    el.innerHTML = `<p><a href="#/">← All incidents</a></p><div class="empty">${esc(e.message)}</div>`;
  }
}

async function diagnose(id) {
  const btn = $("#go"), out = $("#diag");
  btn.disabled = true; btn.textContent = "Diagnosing…";
  out.innerHTML = "";
  try {
    const d = await api(`/api/incidents/${id}/diagnose`, { method: "POST" });
    if (d.refused) {
      out.innerHTML = `<div class="card refused"><strong>Out of scope</strong><div>${esc(d.refused.message)}</div></div>`;
      btn.disabled = false; btn.textContent = "Diagnose";
      return;
    }
    out.innerHTML = renderDiagnosis(d)
      + '<button class="ghost" id="rep">Create shareable report</button> <span id="replink"></span>';
    $("#rep").onclick = () => makeReport(id);
  } catch (e) {
    out.innerHTML = `<div class="card">Diagnosis failed: ${esc(e.message)}</div>`;
  }
  btn.disabled = false; btn.textContent = "Diagnose again";
}

async function makeReport(id) {
  const link = $("#replink");
  try {
    const r = await api(`/api/incidents/${id}/report`, { method: "POST" });
    link.innerHTML = `<a href="${r.url}" target="_blank">${location.origin}${r.url}</a>`;
  } catch (e) {
    link.textContent = "Could not create report: " + e.message;
  }
}

function renderDiagnosis(d) {
  const ev = d.evidence.map((e) => `<li><span class="tag">${esc(e.tool)}</span> ${esc(e.finding)}</li>`).join("");
  const cites = d.citations.map((c) => `<details class="card"><summary><span class="tag">${esc(c.cite)}</span> ${esc(c.title)}</summary><pre>${esc(c.text)}</pre></details>`).join("");
  const fix = d.fix_plan.map((s) => `<li>${esc(s.text)}${s.cmd ? `<pre>${esc(s.cmd)}</pre>` : ""}${s.mutating ? '<span class="tag sev-med">needs approval</span>' : ""}</li>`).join("");
  const tl = d.tools.map((t) => `<span class="tag" title="${esc(t.why)}">${esc(t.tool)}</span>`).join(" ");
  const note = d.summary ? `<div class="card"><span class="tag">AI summary · ${esc(d.model)}</span><p>${esc(d.summary)}</p></div>`
    : d.llm_note ? `<div class="muted">${esc(d.llm_note)}</div>` : "";
  return `
    <h2>Root cause</h2><div class="card"><strong>${esc(d.root_cause)}</strong><div class="muted">${esc(d.category)} · confidence ${esc(d.confidence)} · ${esc(d.mode)}</div></div>
    ${note}
    <h2>Evidence</h2><div class="card"><ul>${ev || "<li>No matching evidence.</li>"}</ul><div>${tl}</div></div>
    <h2>Playbook citations</h2>${cites || '<div class="muted">No playbook matched.</div>'}
    <h2>Fix plan</h2><div class="card"><ol>${fix}</ol></div>`;
}

function route() {
  const m = location.hash.match(/^#\/incident\/([\w-]+)/);
  m ? showIncident(m[1]) : showList();
}
addEventListener("hashchange", route);
route();
