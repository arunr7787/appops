const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const sev = { high: "sev-high", med: "sev-med", low: "sev-low" };

async function api(path) {
  const r = await fetch(path);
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
      <pre>${esc(i.events.join("\n")) || "No events."}</pre>`;
  } catch (e) {
    el.innerHTML = `<p><a href="#/">← All incidents</a></p><div class="empty">${esc(e.message)}</div>`;
  }
}

function route() {
  const m = location.hash.match(/^#\/incident\/([\w-]+)/);
  m ? showIncident(m[1]) : showList();
}
addEventListener("hashchange", route);
route();
