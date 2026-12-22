"use strict";
const $ = (id) => document.getElementById(id);
const escapeHTML = (value) =>
  String(value ?? "").replace(
    /[&<>"']/g,
    (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c],
  );
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
let config = {},
  current = "",
  watch = 0;
function error(message = "") {
  $("error").hidden = !message;
  $("error").textContent = message;
  if (message) $("error").scrollIntoView({ block: "nearest" });
}
async function send(url, body = null, authorization = false) {
  const headers = {};
  if (authorization)
    headers.Authorization = "Bearer " + (config.live ? $("key").value : $("team").value);
  if (body) headers["Content-Type"] = "application/json";
  const r = await fetch(url, {
    headers,
    method: body ? "POST" : "GET",
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!r.ok) {
    const d = await r.json().catch(() => ({}));
    throw Error(d.detail || "Request failed (" + r.status + ")");
  }
  return r;
}
async function api(...args) {
  return (await send(...args)).json();
}
function bind(form, fn) {
  $(form).onsubmit = async (e) => {
    e.preventDefault();
    error();
    const btn = e.target.querySelector("button[type=submit]");
    btn.disabled = true;
    try {
      await fn();
    } catch (ex) {
      error(ex.message);
    } finally {
      btn.disabled = false;
    }
  };
}
for (const row of document.querySelectorAll(".choices")) {
  row.onclick = (e) => {
    if (e.target.tagName === "BUTTON") {
      $(row.dataset.target).value = e.target.textContent;
      $(row.dataset.target).focus();
    }
  };
}
function sources(evidence) {
  return evidence
    .map((h, i) => {
      const link = h.url || "/sources/" + h.id;
      return (
        '<div class="quote">' +
        escapeHTML(h.quote) +
        '</div><a target="_blank" rel="noopener noreferrer" href="' +
        escapeHTML(link) +
        '">[' +
        (i + 1) +
        "] " +
        escapeHTML(h.title) +
        "</a> <small>" +
        escapeHTML(h.source || "") +
        "</small>"
      );
    })
    .join("");
}
const steps = ["supervisor", "researcher", "writer", "reviewer", "approval"];
function timeline(events = [], state = "Ready") {
  const queue = events.concat(
    steps.filter((s) => !events.some((e) => e.role === s)).map((role) => ({ role })),
  );
  $("runState").textContent = state;
  $("timeline").innerHTML = queue
    .map((e, i) => {
      let done = e.ms !== undefined;
      return (
        '<div class="step ' +
        (done ? "done" : "") +
        '"><span>' +
        (done ? "✓" : String(i + 1).padStart(2, "0")) +
        "</span><div><strong>" +
        escapeHTML(e.role[0].toUpperCase() + e.role.slice(1)) +
        "</strong><small>" +
        escapeHTML(e.topic || "") +
        "</small></div><time>" +
        (done ? e.ms + " ms" : "") +
        "</time></div>"
      );
    })
    .join("");
}
function showJob(job) {
  let steps = job.steps || [];
  timeline(steps, job.status);
  $("timing").textContent =
    "Step time " +
    steps.reduce((n, e) => n + e.ms, 0).toFixed(1) +
    " ms · " +
    (job.tokens || 0) +
    " estimated tokens · $" +
    Number(job.usd || 0).toFixed(6) +
    " estimated cost";
  let html =
    '<div class="line"><h2>Research brief</h2><span class="tag">' +
    escapeHTML(job.status) +
    "</span></div><p>" +
    escapeHTML(job.task) +
    "</p>";
  if (job.summary)
    html += "<h3>Model summary · verify manually</h3><p>" + escapeHTML(job.summary) + "</p>";
  html += sources(job.evidence || []);
  if (job.draft && job.draft.includes("No supported evidence for"))
    html +=
      "<p>" +
      escapeHTML(job.draft.split("\n").find((s) => s.startsWith("No supported evidence for"))) +
      "</p>";
  if (job.memory?.length)
    html +=
      "<h3>Related approved work</h3>" +
      job.memory
        .map(
          (m) =>
            "<details><summary>" +
            escapeHTML(m.task) +
            "</summary><p>" +
            escapeHTML(m.excerpt) +
            "</p></details>",
        )
        .join("");
  if (job.verdict) html += '<p class="hint">' + escapeHTML(job.verdict) + "</p>";
  if (job.status === "waiting")
    html +=
      '<p class="actions"><button data-decision="rejected">Reject</button><button class="primary" data-decision="approved">Approve export</button></p>';
  if (job.status === "approved")
    html += '<a class="download" href="/agents/runs/' + job.id + '/download">Download brief ↓</a>';
  $("brief").innerHTML = html;
}
async function historyList() {
  const rows = await api("/agents/runs");
  $("history").innerHTML =
    rows
      .slice(0, 8)
      .map(
        (j) =>
          '<button class="history" data-id="' +
          j.id +
          '">' +
          escapeHTML(j.task) +
          "<small>" +
          escapeHTML(j.status) +
          "</small></button>",
      )
      .join("") || '<p class="hint">Saved runs will appear here.</p>';
}
async function follow(id) {
  current = id;
  const ticket = ++watch;
  for (;;) {
    const job = await api("/agents/runs/" + id);
    if (ticket !== watch) return;
    showJob(job);
    if (!["queued", "running", "resuming"].includes(job.status)) break;
    await wait(240);
  }
  await historyList();
}
$("source").onchange = () => {
  $("onlineNote").hidden = $("source").value !== "wiki";
};
bind("runForm", async () => {
  timeline([], "Starting");
  const r = await api("/agents/runs", {
    task: $("task").value,
    source: $("source").value,
    use_model: $("agentModel").checked,
  });
  await follow(r.id);
});
$("brief").onclick = async (e) => {
  const decision = e.target.dataset.decision;
  if (!decision) return;
  e.target.disabled = true;
  try {
    let r = await api("/agents/runs/" + current + "/decision", { decision });
    await follow(r.id);
  } catch (ex) {
    error(ex.message);
    e.target.disabled = false;
  }
};
$("history").onclick = (e) => {
  const b = e.target.closest("[data-id]");
  if (b) {
    follow(b.dataset.id).catch((ex) => error(ex.message));
    $("brief").scrollIntoView({ block: "center" });
  }
};
async function init() {
  timeline();
  config = await api("/info");
  $("environment").textContent = config.live ? "Live providers" : "Local demo";
  document.querySelectorAll(".live").forEach((el) => (el.hidden = !config.live));

}
init().catch((e) => error(e.message));
