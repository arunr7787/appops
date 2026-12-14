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
    const pods = i.pods.map((p) => `<tr><td data-label="Pod">${esc(p.name)}</td><td data-label="Phase">${esc(p.phase)}</td><td data-label="Ready">${p.ready ? "yes" : "no"}</td><td data-label="Restarts">${p.restarts}</td><td data-label="Reason">${esc(p.reason)}</td></tr>`).join("");
    el.innerHTML = `
      <p><a href="#/">← All incidents</a></p>
      <div class="row"><h1>${esc(i.title)}</h1><span class="tag ${sev[i.severity]}">${esc(i.severity)}</span></div>
      <p class="sub">${esc(i.namespace)} · ${esc(i.workload.kind)} ${esc(i.workload.name)}</p>
      <div class="card">${esc(i.description)}</div>
      <h2>Pods</h2>
      <div class="card scroll">${pods ? `<table class="pods"><tr><th>Pod</th><th>Phase</th><th>Ready</th><th>Restarts</th><th>Reason</th></tr>${pods}</table>` : '<span class="muted">No pods recorded.</span>'}</div>
      <h2>Events</h2>
      <pre>${esc(i.events.join("\n")) || "No events."}</pre>
      <button id="go">Diagnose</button>
      <div id="diag"></div>`;
    $("#go").onclick = () => diagnose(id);
  } catch (e) {
    // Incident may be gone but diagnosis might still be cached
    try {
      const d = await api("/api/incidents/" + id + "/diagnosis");
      const cached = renderDiagnosis(d, true);
      el.innerHTML = `
        <p><a href="#/">← All incidents</a></p>
        <h1>${esc(d.title)}</h1>
        <p class="sub">${esc(d.namespace)} · ${esc(d.category)} · confidence ${esc(d.confidence)}</p>
        ${cached}
        <div class="thumbs-placeholder" id="thumbs-diag"></div>
        <button class="ghost" id="rep">Create shareable report</button> <span id="replink"></span>`;
      $("#rep").onclick = () => makeReport(id);
      $("#thumbs-diag").innerHTML = thumbs(newThumbs("diagnosis", id));
      document.querySelectorAll(".ask").forEach((b) => (b.onclick = () => requestAction(id, +b.dataset.step)));
    } catch (e2) {
      el.innerHTML = `<p><a href="#/">← All incidents</a></p><div class="empty">${esc(e.message)}</div>`;
    }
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
    out.innerHTML = renderDiagnosis(d) + thumbs(newThumbs("diagnosis", id)) + '<button class="ghost" id="rep">Create shareable report</button> <span id="replink"></span>';
    $("#rep").onclick = () => makeReport(id);
    out.querySelectorAll(".ask").forEach((b) => (b.onclick = () => requestAction(id, +b.dataset.step)));
  } catch (e) {
    out.innerHTML = `<div class="card">Diagnosis failed: ${esc(e.message)}</div>`;
  }
  btn.disabled = false; btn.textContent = "Diagnose again";
}

function renderDiagnosis(d, isCached = false) {
  if (d.refused) {
    return `<div class="card refused"><strong>Out of scope</strong><div>${esc(d.refused.message)}</div></div>`;
  }
  const banner = isCached ? '<div class="card" style="background: #fff3cd; border-left: 4px solid #ffc107; margin-bottom: 1rem;"><strong>⚠️ Incident resolved</strong> — showing cached diagnosis from when this incident was active.</div>' : '';
  return banner + renderDiagnosisContent(d);
}

function renderDiagnosisContent(d) {
  const ev = d.evidence.map((e) => `<li><span class="tag">${esc(e.tool)}</span> ${esc(e.finding)}</li>`).join("");
  const cites = d.citations.map((c) => `<details class="card"><summary><span class="tag">${esc(c.cite)}</span> ${esc(c.title)}</summary><pre>${esc(c.text)}</pre></details>`).join("");
  
  // Build fix plan with sequential workflow
  const mutatingSteps = d.fix_plan.filter(s => s.mutating);
  const readOnlySteps = d.fix_plan.filter(s => !s.mutating);
  
  const fix = d.fix_plan.map((s, i) => {
    const isLast = i === d.fix_plan.length - 1;
    let approvalUI = "";
    if (s.mutating) {
      approvalUI = `
        <div class="approval-box">
          <div class="approval-info">
            <span class="tag sev-med">⚠️ Requires approval</span>
            <span class="approval-step">Step ${i + 1} of ${d.fix_plan.length}</span>
          </div>
          <div class="approval-actions">
            <button class="primary ask" data-step="${i}" title="Request approval to execute this command">
              ✓ Request approval
            </button>
            <span class="approval-note">${isLast ? 'This is the final step' : 'After approval, execute the next step'}</span>
          </div>
          <div class="act" id="act${i}"></div>
        </div>`;
    } else {
      approvalUI = `<div class="readonly-note"><span class="tag">ℹ️ Read-only</span> No approval needed · runs automatically after previous step</div>`;
    }
    
    return `
      <li class="fix-step ${s.mutating ? 'needs-approval' : 'read-only'}" data-step="${i}">
        <div class="fix-content">
          <div class="fix-text">${esc(s.text)}</div>
          ${s.cmd ? `<pre class="fix-cmd">${esc(s.cmd)}</pre>` : ""}
        </div>
        ${approvalUI}
      </li>`;
  }).join("");
  
  const approvalSummary = mutatingSteps.length > 0 
    ? `<div class="approval-summary">
        <strong>Execute steps sequentially: ${mutatingSteps.length} of ${d.fix_plan.length} steps need approval</strong>
        <p class="muted">Complete each step in order. Approving a mutating step runs it immediately, then proceed to the next step.</p>
      </div>`
    : `<div class="approval-summary all-readonly">
        <strong>All steps are read-only</strong>
        <p class="muted">No approval needed for these diagnostic commands.</p>
      </div>`;
  
  const tl = d.tools.map((t) => `<span class="tag" title="${esc(t.why)}">${esc(t.tool)}</span>`).join(" ");
  const note = d.summary ? `<div class="card"><span class="tag">AI summary · ${esc(d.model)}</span><p>${esc(d.summary)}</p></div>`
    : d.llm_note ? `<div class="muted">${esc(d.llm_note)}</div>` : "";
    
  return `
    <h2>Root cause</h2><div class="card"><strong>${esc(d.root_cause)}</strong><div class="muted">${esc(d.category)} · confidence ${esc(d.confidence)} · ${esc(d.mode)}</div></div>
    ${note}
    <h2>Evidence</h2><div class="card"><ul>${ev || "<li>No matching evidence.</li>"}</ul><div>${tl}</div></div>
    <h2>Playbook citations</h2>${cites || '<div class="muted">No playbook matched.</div>'}
    <h2>Fix plan</h2>${approvalSummary}<div class="card"><ol class="fix-plan-list">${fix}</ol></div>`;
}

function actionView(a) {
  const done = a.status !== "pending_approval";
  
  if (done) {
    // Determine status styling and icon
    let statusClass, statusIcon, statusTag;
    if (a.status === "executed") {
      const success = a.execution?.success;
      statusClass = success ? "executed-success" : "executed-failed";
      statusIcon = success ? "✅" : "❌";
      statusTag = success ? "executed" : "failed";
    } else if (a.status === "rejected") {
      statusClass = "rejected";
      statusIcon = "🚫";
      statusTag = "rejected";
    } else {
      statusClass = a.status;
      statusIcon = "⏳";
      statusTag = a.status.replace(/_/g, " ");
    }
    
    // Build execution result display
    let executionResult = "";
    if (a.execution) {
      const exec = a.execution;
      const successClass = exec.success ? "ok" : "bad";
      executionResult = `
        <div class="execution-result ${successClass}">
          <div class="execution-status">
            <span class="execution-icon">${statusIcon}</span>
            <span class="execution-text">
              ${exec.success ? "Command executed successfully" : "Command failed"}
            </span>
          </div>
          ${exec.stdout ? `<div class="execution-output"><strong>Output:</strong><pre>${esc(exec.stdout)}</pre></div>` : ""}
          ${exec.stderr ? `<div class="execution-error"><strong>Error:</strong><pre>${esc(exec.stderr)}</pre></div>` : ""}
          ${exec.executed_at ? `<div class="execution-time muted">Executed: ${esc(exec.executed_at)}</div>` : ""}
        </div>`;
    }
    
    return `
      <div class="card action-card action-${statusClass}">
        <div class="action-header">
          <span class="tag ${a.status === "executed" && a.execution?.success ? "sev-low" : a.status === "rejected" ? "sev-high" : "sev-med"}">
            ${statusIcon} ${esc(statusTag)}
          </span>
        </div>
        <div class="action-command"><code>${esc(a.cmd || a.text)}</code></div>
        ${executionResult}
        ${a.note && !a.execution ? `<div class="action-note muted">${esc(a.note)}</div>` : ""}
      </div>`;
  }
  
  // Pending approval state
  const hasPlaceholder = a.cmd && (a.cmd.includes("<image>") || a.cmd.includes("<correct-image>"));
  const cmdDisplay = hasPlaceholder 
    ? `<input type="text" class="edit-cmd" value="${esc(a.cmd)}" />`
    : `<code>${esc(a.cmd || a.text)}</code>`;
  
  return `
    <div class="card action-card action-pending">
      <div class="action-header">
        <span class="tag sev-med">⏳ Awaiting your decision</span>
      </div>
      <div class="action-command">${cmdDisplay}</div>
      <div class="action-decision">
        <button class="primary ap" title="Approve and execute this command">
          ✓ Approve & Run
        </button>
        <button class="ghost rj" title="Reject this command">
          ✗ Reject
        </button>
        <span class="decision-note">Approving will execute this command automatically</span>
      </div>
    </div>`;
}

async function requestAction(id, step) {
  const box = $("#act" + step);
  try {
    const a = await api(`/api/incidents/${id}/actions`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ step }) });
    const show = (x) => {
      box.innerHTML = actionView(x);
      const decide = (path) => async () => {
        // If command was edited (has placeholder), use the edited value
        const cmdInput = box.querySelector(".edit-cmd");
        const cmd = cmdInput ? cmdInput.value : undefined;
        const endpoint = `/api/actions/${x.id}/${path}`;
        const opts = { method: "POST" };
        if (path === "approve" && cmd) {
          opts.headers = { "Content-Type": "application/json" };
          opts.body = JSON.stringify({ cmd });
        }
        const updated = await api(endpoint, opts);
        show(updated);
        // If this was an execution that might have deleted the incident, refresh to show remaining steps
        if (path === "approve" && updated.status === "executed" && updated.execution?.success) {
          await refreshAfterAction(id, step);
        }
      };
      if (box.querySelector(".ap")) { box.querySelector(".ap").onclick = decide("approve"); box.querySelector(".rj").onclick = decide("reject"); }
    };
    show(a);
  } catch (e) {
    box.textContent = "Could not request approval: " + e.message;
  }
}

async function refreshAfterAction(id, completedStep) {
  // Small delay to let the cluster state settle after pod deletion
  await new Promise(resolve => setTimeout(resolve, 500));
  
  // Get the diagnosis to check what steps remain
  const d = await api("/api/incidents/" + id + "/diagnosis");
  const nextStep = completedStep + 1;
  
  // After the final mutating step, tell the operator whether the incident is actually resolved
  const lastMutating = d.fix_plan.map((s, i) => (s.mutating ? i : -1)).reduce((a, b) => Math.max(a, b), -1);
  if (completedStep === lastMutating) await showPlanStatus(id);
  
  // Mark the completed step as done
  const completedItem = document.querySelector(`.fix-step[data-step="${completedStep}"]`);
  if (completedItem) {
    completedItem.classList.add("step-completed");
  }
  
  // Highlight the next step if it needs approval
  if (nextStep < d.fix_plan.length) {
    const nextStepData = d.fix_plan[nextStep];
    const nextItem = document.querySelector(`.fix-step[data-step="${nextStep}"]`);
    if (nextItem) {
      if (nextStepData.mutating) {
        // This step needs approval - highlight it
        nextItem.classList.add("step-next");
        // Scroll it into view
        nextItem.scrollIntoView({ behavior: "smooth", block: "nearest" });
      } else {
        // Read-only step, mark it as ready
        nextItem.classList.add("step-ready");
      }
    }
  }
}

async function showPlanStatus(id) {
  let live = false;
  try {
    const { incidents } = await api("/api/incidents");
    live = incidents.some((i) => i.id === id);
  } catch (e) {
    return; // status is best-effort; don't break the page
  }
  const html = live
    ? `<div class="card" id="plan-status" style="background:#fff3cd;border-left:4px solid #ffc107;margin:1rem 0;">
        <strong>⚠️ Plan executed — incident still listed.</strong>
        <p class="muted">The workload appears to still be failing. Recreate steps reproduce the original command by design — edit the recreate command above to a working image/command and approve it again to resolve the incident.</p>
      </div>`
    : `<div class="card" id="plan-status" style="background:#d4edda;border-left:4px solid #28a745;margin:1rem 0;">
        <strong>✅ Incident no longer listed.</strong>
        <p class="muted">If the final step recreated a workload with the original failing command, it will reappear within ~30s (next detector scan) — recreate steps reproduce the failure by design. Edit the recreate command to a working one to resolve it permanently.</p>
      </div>`;
  const holder = document.createElement("div");
  holder.innerHTML = html;
  const banner = holder.firstElementChild;
  const fixH2 = [...document.querySelectorAll("#view h2")].find((h) => h.textContent.trim() === "Fix plan");
  if (fixH2) fixH2.before(banner); else $("#view").prepend(banner);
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

const EXAMPLES = ["Why is checkout-api crashing?", "How do I fix an OOMKilled pod?", "Why does payments refuse connections?"];
const chat = [];

function citeList(cites) {
  return cites.map((c) => `<details><summary><span class="tag">${esc(c.cite)}</span> ${esc(c.title)}</summary><pre>${esc(c.text)}</pre></details>`).join("");
}

const rated = {};
let ratedSeq = 0;

function thumbs(key) {
  const f = rated[key];
  const btn = (vote, label) => `<button type="button" class="ghost" data-vote="${vote}" aria-pressed="${f.vote === vote}">${label}</button>`;
  return `<div class="thumbs" data-key="${key}">${btn("up", "👍 Helpful")}${btn("down", "👎 Not helpful")}<span class="muted">${esc(f.msg)}</span></div>`;
}

function newThumbs(kind, ref) {
  rated[++ratedSeq] = { kind, ref, id: null, vote: null, msg: "" };
  return ratedSeq;
}

async function rate(key, vote) {
  const f = rated[key];
  if (f.busy || f.vote === vote) return;
  f.busy = true;
  try {
    const r = await api("/api/feedback", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ kind: f.kind, ref: f.ref, vote, id: f.id }) });
    Object.assign(f, { id: r.id, vote: r.vote, msg: "Thanks, saved." });
  } catch (e) {
    f.msg = "Could not save: " + e.message;
  }
  f.busy = false;
  const box = document.querySelector(`.thumbs[data-key="${key}"]`);
  if (box) box.outerHTML = thumbs(key);
}

$("#view").addEventListener("click", (e) => {
  const b = e.target.closest(".thumbs button");
  if (b) rate(b.parentElement.dataset.key, b.dataset.vote);
});

function answerView(r, key) {
  if (r.refused) return `<div class="card refused"><strong>Out of scope</strong><div>${esc(r.refused.message)}</div></div>`;
  const link = r.incident_id ? `<p><a href="#/incident/${r.incident_id}">Open ${esc(r.incident_id)}</a></p>` : "";
  const note = r.llm_note ? `<div class="muted">${esc(r.llm_note)}</div>` : "";
  return `<div class="card"><p>${esc(r.answer)}</p>${citeList(r.citations)}${link}${note}${thumbs(key)}</div>`;
}

function showAsk() {
  const el = $("#view");
  el.innerHTML = `
    <div id="log">${chat.map((m) => `<div class="asked">${esc(m.question)}</div>${m.view()}`).join("") || '<div class="empty">Ask about a failing pod, or name an incident.</div>'}</div>
    <form id="askform" class="askbar">
      <input type="text" id="q" maxlength="300" placeholder="Why is checkout-api crashing?" aria-label="Question">
      <button id="send">Ask</button>
    </form>
    <div class="chips">${EXAMPLES.map((x) => `<button type="button" class="ghost ex">${esc(x)}</button>`).join("")}</div>`;
  $("#askform").onsubmit = (e) => { e.preventDefault(); sendQuestion($("#q").value.trim()); };
  el.querySelectorAll(".ex").forEach((b) => (b.onclick = () => sendQuestion(b.textContent)));
}

async function sendQuestion(question) {
  const btn = $("#send");
  if (question.length < 2 || btn.disabled) return;
  btn.disabled = true; btn.textContent = "Asking…";
  let view;
  try {
    const r = await api("/api/ask", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ question }) });
    const key = r.refused ? null : newThumbs("ask", question);
    view = () => answerView(r, key);
  } catch (e) {
    view = () => `<div class="card">Could not answer: ${esc(e.message)}</div>`;
  }
  chat.push({ question, view });
  if (location.hash === "#/ask") showAsk();
}

function setPage(asking) {
  $("main h1").textContent = asking ? "Ask" : "Application Incidents";
  $("main .sub").textContent = asking
    ? "Answers come from the incident tools and playbooks, with citations."
    : "Diagnose failing Pods, Deployments, StatefulSets, PVCs and Services with cited playbooks and read-only tools.";
  $("#nav-ask").classList.toggle("on", asking);
  $("#nav-inc").classList.toggle("on", !asking);
}

function route() {
  const m = location.hash.match(/^#\/incident\/([\w-]+)/);
  const asking = location.hash === "#/ask";
  setPage(asking);
  $("main h1").hidden = $("main .sub").hidden = !!m;
  if (asking) showAsk();
  else m ? showIncident(m[1]) : showList();
}
addEventListener("hashchange", route);
route();
