const $ = (id) => document.getElementById(id);
const CFG = () => window.STAKE_AUDIT_CONFIG || {};
const ENABLED = () => !!(CFG().SUPABASE_URL && CFG().SUPABASE_ANON_KEY);
const base = () => CFG().SUPABASE_URL.replace(/\/$/, "");
const KEY = () => CFG().SUPABASE_ANON_KEY;
const SKEY = "stake_audit_session", PKEY = "stake_audit_published";
const load = (k, d) => { try { return JSON.parse(localStorage.getItem(k)) ?? d; } catch (e) { return d; } };
const save = (k, v) => localStorage.setItem(k, JSON.stringify(v));
const esc = (v) => String(v ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const fmt = (v, d = 2) => (typeof v === "number" ? (Number.isInteger(v) ? v.toLocaleString() : v.toFixed(d)) : "—");
const jwt = (t) => { try { return JSON.parse(atob(t.split(".")[1].replace(/-/g, "+").replace(/_/g, "/"))); } catch (e) { return {}; } };
const origin = () => location.origin + location.pathname;

const worker = new Worker("worker.js");
let outputs = null, payload = null, working = true, signedIn = false, ready = false;
let dashId = null, autoDone = false, chartsData = null;

// ---------- tabs ----------
function showTab(t) {
  document.querySelectorAll(".tab").forEach((b) => b.classList.toggle("on", b.dataset.tab === t));
  document.querySelectorAll(".panel").forEach((p) => { p.hidden = p.id !== "tab-" + t; });
}
document.querySelector(".tabs").onclick = (e) => { if (e.target.dataset && e.target.dataset.tab) showTab(e.target.dataset.tab); };
$("closedetail").onclick = () => { $("detail").hidden = true; };

function setStatus(t) { $("status").textContent = t; }
function updateRun() { $("run").disabled = working || !ready || !signedIn || !$("consent").checked; }
function busy(b) { working = b; updateRun(); }
$("consent").onchange = updateRun;

// ---------- sessions (email + password, or emailed link) ----------
function storeSession(j) {
  const now = Date.now() / 1000;
  save(SKEY, { access_token: j.access_token, refresh_token: j.refresh_token,
    expires_at: j.expires_at || now + (j.expires_in || 3600) });
}
async function getToken() {
  const s = load(SKEY, null), now = Date.now() / 1000;
  if (!s) return null;
  if (s.expires_at - 60 > now) return s.access_token;
  if (!s.refresh_token) return null;
  const res = await fetch(base() + "/auth/v1/token?grant_type=refresh_token", { method: "POST",
    headers: { apikey: KEY(), "Content-Type": "application/json" }, body: JSON.stringify({ refresh_token: s.refresh_token }) });
  if (res.ok) { const j = await res.json(); if (j.access_token) { storeSession(j); return j.access_token; } }
  localStorage.removeItem(SKEY);
  return null;
}
function consumeAuthRedirect() {
  if (!location.hash) return "";
  const p = new URLSearchParams(location.hash.slice(1));
  if (p.get("error_description")) { history.replaceState(null, "", location.pathname + location.search); return "Sign-in failed: " + p.get("error_description").replace(/\+/g, " "); }
  if (!p.get("access_token")) return "";
  storeSession({ access_token: p.get("access_token"), refresh_token: p.get("refresh_token"), expires_in: +p.get("expires_in") || 3600 });
  history.replaceState(null, "", location.pathname + location.search);
  return "Signed in.";
}
const authHdr = { apikey: "", "Content-Type": "application/json" };
async function authCall(path, body) {
  const r = await fetch(base() + path, { method: "POST", headers: { ...authHdr, apikey: KEY() }, body: JSON.stringify(body) });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.msg || j.error_description || j.message || r.status);
  return j;
}
const creds = () => {
  const email = $("email").value.trim(), password = $("password").value;
  if (!email) throw new Error("enter your email");
  return { email, password };
};
$("signin").onclick = async () => {
  try {
    const c = creds(); if (!c.password) throw new Error("enter your password");
    storeSession(await authCall("/auth/v1/token?grant_type=password", c));
    $("password").value = ""; renderAuth("Signed in.");
  } catch (e) { $("acctstatus").textContent = "Sign-in failed: " + e.message; }
};
$("signup").onclick = async () => {
  try {
    const c = creds(); if (c.password.length < 8) throw new Error("password must be at least 8 characters");
    const j = await authCall("/auth/v1/signup?redirect_to=" + encodeURIComponent(origin()), c);
    $("password").value = "";
    if (j.access_token) { storeSession(j); renderAuth("Account created."); }
    else $("acctstatus").textContent = "Check your email and click the confirmation link, then sign in.";
  } catch (e) { $("acctstatus").textContent = "Could not create account: " + e.message; }
};
$("magic").onclick = async () => {
  try {
    const c = creds();
    await authCall("/auth/v1/otp?redirect_to=" + encodeURIComponent(origin()), { email: c.email, create_user: true });
    $("acctstatus").textContent = "Check your email for the sign-in link.";
  } catch (e) { $("acctstatus").textContent = "Failed: " + e.message; }
};
$("signout").onclick = () => {
  localStorage.removeItem(SKEY); localStorage.removeItem(PKEY);
  outputs = payload = null; $("report").textContent = ""; $("payload").textContent = "";
  $("dashrows").innerHTML = ""; $("out").hidden = true; $("pub").hidden = true; $("detail").hidden = true; $("charts").innerHTML = ""; chartsData = null;
  renderAuth("Signed out.");
};

async function renderAuth(msg) {
  if (!ENABLED()) { $("app").hidden = false; $("dashwrap").hidden = false; $("needsignin").hidden = $("needsignin2").hidden = true; signedIn = true; updateRun(); return; }
  $("auth").hidden = false;
  if (msg) $("acctstatus").textContent = msg;
  const tok = await getToken().catch(() => null);
  signedIn = !!tok; $("auth").hidden = signedIn;
  $("signedout").hidden = signedIn; $("signedin").hidden = !signedIn; $("app").hidden = !signedIn;
  $("dashwrap").hidden = !signedIn; $("needsignin").hidden = $("needsignin2").hidden = signedIn;
  if (signedIn) { $("whoami").textContent = "Signed in as " + (jwt(tok).email || "your account") + "."; loadDashboard(); }
  updateRun();
}

// ---------- worker ----------
worker.onmessage = (e) => {
  const m = e.data;
  if (m.type === "status") setStatus(m.text);
  else if (m.type === "ready") { ready = true; setStatus("Ready."); busy(false); }
  else if (m.type === "progress") { $("bar").hidden = false; $("bar").value = (100 * m.done) / m.total; }
  else if (m.type === "done") {
    $("bar").hidden = true; busy(false); setStatus("Done.");
    outputs = m; payload = JSON.parse(m.payload);
    try { chartsData = window.Charts ? Charts.extract(JSON.parse(m.json)) : null; } catch (err) { chartsData = null; }
    showReport(m.txt, true, chartsData);
    if (ENABLED()) afterAudit(m.txt);
  } else if (m.type === "error") { $("bar").hidden = true; busy(false); setStatus("Error: " + m.text); }
};
worker.onerror = (e) => { busy(false); setStatus("Worker error: " + e.message); };
busy(true);

function showReport(txt, fresh, charts) {
  const html = window.Charts ? Charts.render(charts) : "";
  if (fresh) {
    $("charts").innerHTML = html; $("report").textContent = txt; $("out").hidden = false;
    $("dl-json").hidden = $("dl-csv").hidden = false;
    showTab("public"); $("out").scrollIntoView({ behavior: "smooth" });
  } else {
    $("dcharts").innerHTML = html; $("dreport").textContent = txt; $("detail").hidden = false;
    showTab("dash"); $("detail").scrollIntoView({ behavior: "smooth" });
  }
}
const read = async (f) => ({ name: f.name, buffer: await f.arrayBuffer() });
$("run").onclick = async () => {
  const input = $("files"), fs = [...input.files];
  if (!fs.length) return setStatus("Choose your archive files first.");
  if (!$("consent").checked) return setStatus("Please tick the box to agree first.");
  busy(true); $("out").hidden = true; $("pub").hidden = true; $("publish").hidden = true; autoDone = false; dashId = null;
  $("pubstatus").textContent = ""; $("savestatus").textContent = ""; setStatus("Reading files…");
  const files = await Promise.all(fs.map(read));
  input.value = "";   // do not keep references to the selected files
  setStatus("Removing personal information and running audit…");
  worker.postMessage({ type: "run", files, reps: +$("reps").value || 200 }, files.map((f) => f.buffer));
};
function dl(name, text, type) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([text], { type })); a.download = name; a.click();
}
$("dl-txt").onclick = () => dl("report.txt", outputs.txt, "text/plain");
$("dl-json").onclick = () => dl("report.json", outputs.json, "application/json");
$("dl-csv").onclick = () => dl("seed_groups.csv", outputs.csv, "text/csv");

// ---------- REST helpers (user token + RLS) ----------
async function rest(path, opts = {}) {
  const tok = await getToken();
  if (!tok) throw new Error("your session expired; sign in again");
  const r = await fetch(base() + "/rest/v1/" + path, { ...opts,
    headers: { apikey: KEY(), Authorization: "Bearer " + tok, "Content-Type": "application/json", ...(opts.headers || {}) } });
  return r;
}

// ---------- after an audit: save to dashboard, then add to public log ----------
async function afterAudit(txt) {
  $("pub").hidden = false; $("payload").textContent = JSON.stringify(payload, null, 2);
  $("savestatus").textContent = "Saving to your dashboard…";
  try {
    const report = txt.length > 350000 ? txt.slice(0, 350000) + "\n[report truncated]" : txt;
    const r = await rest("user_audits?select=id,public_id", { method: "POST", headers: { Prefer: "return=representation" },
      body: JSON.stringify({ archive_fingerprint: payload.archive_fingerprint, payload, report_txt: report, charts: chartsData }) });
    if (r.status === 409) {
      const q = await rest("user_audits?select=id,public_id&archive_fingerprint=eq." + payload.archive_fingerprint);
      const [row] = await q.json(); dashId = row && row.id;
      if (row && chartsData) await rest("user_audits?id=eq." + row.id, { method: "PATCH", body: JSON.stringify({ charts: chartsData }) }).catch(() => {});
      $("savestatus").textContent = "This archive is already in your dashboard (not saved twice).";
      if (row && row.public_id) { $("pubstatus").textContent = "It is already in the public log."; autoDone = true; loadDashboard(); return; }
    } else if (!r.ok) throw new Error(r.status + " " + (await r.text()).slice(0, 150));
    else { const [row] = await r.json(); dashId = row.id; $("savestatus").textContent = "Saved to your dashboard."; }
    loadDashboard();
  } catch (e) { $("savestatus").textContent = "Could not save to your dashboard: " + e.message; }
  $("pubstatus").textContent = "Adding your summary to the public log (complete the check if shown)…";
  showTurnstile();
}

const ERR = {
  duplicate_archive: "This exact archive is already in the public log, so it was not added again.",
  already_have_larger_or_equal: "A larger or equal version of this archive (overlapping bets) is already in the public log, so this one was not added.",
  rate_limited: "Too many attempts from your network. Try again later.",
  captcha_failed: "The captcha check failed. Please retry.", captcha_required: "Please complete the captcha first.",
  not_configured: "Public logging is not configured on the server yet.",
  invalid_session: "Your sign-in expired. Sign in again.", sign_in_required: "Sign in first.",
};
let tsId = null, tsToken = "";
function showTurnstile() {
  const key = CFG().TURNSTILE_SITEKEY;
  if (!key) { $("pubstatus").textContent = "Public logging is not configured yet (captcha site key missing)."; return; }
  const draw = () => {
    if (tsId !== null) { turnstile.reset(tsId); tsToken = ""; return; }
    tsId = turnstile.render("#ts", { sitekey: key, callback: (t) => { tsToken = t; publishNow(); }, "expired-callback": () => { tsToken = ""; } });
  };
  if (window.turnstile) return draw();
  const s = document.createElement("script");
  s.src = "https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit"; s.async = true; s.onload = draw;
  document.head.appendChild(s);
}
$("publish").onclick = () => { if (!tsToken) $("pubstatus").textContent = "Complete the check above, then it continues."; publishNow(); };

async function publishNow() {
  if (autoDone || !payload || !tsToken) return;
  autoDone = true; $("publish").hidden = true;
  const failRetry = (msg) => { autoDone = false; $("publish").hidden = false; $("pubstatus").textContent = msg;
    if (window.turnstile && tsId !== null) { turnstile.reset(tsId); tsToken = ""; } };
  try {
    const tok = await getToken(); if (!tok) throw new Error("your session expired; sign in again");
    const prev = load(PKEY, []);
    if (prev.some((x) => x.fp === payload.archive_fingerprint)) {
      $("pubstatus").textContent = "This exact archive was already added to the public log from this browser."; return;
    }
    $("pubstatus").textContent = "Adding your summary to the public log…";
    const r = await fetch("/api/publish", { method: "POST", headers: { "Content-Type": "application/json", Authorization: "Bearer " + tok },
      body: JSON.stringify({ payload, turnstile_token: tsToken }) });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) {
      if (j.error === "duplicate_archive" || j.error === "already_have_larger_or_equal") { $("pubstatus").textContent = ERR[j.error]; return; }
      return failRetry("Could not add to the public log: " + (ERR[j.error] || j.error || r.status));
    }
    save(PKEY, prev.concat([{ fp: payload.archive_fingerprint, at: new Date().toISOString().slice(0, 10) }]));
    if (dashId) await rest("user_audits?id=eq." + dashId, { method: "PATCH", body: JSON.stringify({ public_id: j.id }) }).catch(() => {});
    $("pubstatus").textContent = "Added to the public log. It is permanent and stays in the log even if you later delete your dashboard record." +
      (j.merged_with_existing ? " It replaces your earlier, smaller version in the pooled totals." : "");
    loadPublic(); loadDashboard();
  } catch (err) { failRetry("Could not add to the public log: " + err.message); }
}

// ---------- dashboard ----------
async function loadDashboard() {
  if (!ENABLED()) return;
  try {
    const sel = "id,created_at,public_id,records:payload->records_kept,sc_bets:payload->sc_bets,rtp:payload->sc_rtp_pct," +
      "groups:payload->seed_groups,below:payload->below_100_observed,z:payload->below_100_z";
    const r = await rest("user_audits?select=" + sel + "&order=created_at.desc");
    if (!r.ok) throw new Error(r.status);
    const rows = await r.json();
    $("dashrows").innerHTML = rows.length ? rows.map((x) =>
      `<tr><td>${esc(x.created_at.slice(0, 10))}</td><td>${fmt(x.records)}</td><td>${fmt(x.sc_bets)}</td><td>${fmt(x.rtp)}</td>` +
      `<td>${fmt(x.below)} / ${fmt(x.groups)}</td><td>${fmt(x.z)}</td><td>${x.public_id ? "yes" : "no"}</td>` +
      `<td><button class="secondary" data-view="${x.id}">View</button> <button class="secondary" data-del="${x.id}" data-pub="${x.public_id || ""}">Delete</button></td></tr>`).join("")
      : '<tr><td colspan="8">No audits yet. Run one above and it will appear here.</td></tr>';
  } catch (e) { $("dashrows").innerHTML = '<tr><td colspan="8">Could not load your dashboard.</td></tr>'; }
}
$("dashrows").onclick = async (e) => {
  const v = e.target.dataset && e.target.dataset.view, d = e.target.dataset && e.target.dataset.del;
  try {
    if (v) {
      const r = await rest("user_audits?select=report_txt,charts,payload&id=eq." + encodeURIComponent(v));
      const [row] = await r.json(); if (!row) throw new Error("not found");
      outputs = { txt: row.report_txt }; showReport(row.report_txt, false, row.charts || Charts.fromReportText(row.report_txt, row.payload));
    } else if (d) {
      if (!confirm("Delete this record from your dashboard?" + (e.target.dataset.pub
        ? "\n\nThe matching public log entry is permanent and will be retained." : ""))) return;
      e.target.disabled = true;
      const r = await rest("user_audits?id=eq." + encodeURIComponent(d), { method: "DELETE" });
      if (!r.ok) throw new Error(r.status);
      $("dashstatus").textContent = "Deleted from your dashboard." + (e.target.dataset.pub ? " The public log entry is retained." : "");
      loadDashboard();
    }
  } catch (err) { $("dashstatus").textContent = "Failed: " + err.message; e.target.disabled = false; }
};

// ---------- public log (read-only) ----------
async function loadPublic() {
  if (!ENABLED()) return;
  $("community").hidden = false; $("latest").hidden = false;
  try {
    const cols = "id,published_at,sc_bets,sc_wager,sc_payout,seed_groups,below_100_observed,below_100_null_mean,below_100_null_sd,below_100_z,sc_rtp_pct";
    const r = await fetch(base() + "/rest/v1/pooled_audit_metrics?select=" + cols + "&order=published_at.desc&limit=1000",
      { headers: { apikey: KEY() } });
    if (!r.ok) throw new Error(r.status);
    const all = await r.json(), rows = all.slice(0, 25);
    if (window.Charts) { const pl = Charts.pooled(all); $("hero").innerHTML = pl.hero; $("poolcharts").innerHTML = pl.charts; }
    $("pubrows").innerHTML = rows.length ? rows.map((x) =>
      `<tr><td>${esc(x.published_at.slice(0, 10))}</td><td>${fmt(x.sc_bets)}</td><td>${fmt(x.seed_groups)}</td>` +
      `<td>${fmt(x.below_100_observed)}</td><td>${fmt(x.below_100_z)}</td><td>${fmt(x.sc_rtp_pct)}</td></tr>`).join("")
      : '<tr><td colspan="6">No published results yet.</td></tr>';
    $("pubchart").innerHTML = window.Charts ? Charts.publicLog(rows) : "";
  } catch (e) { $("pubrows").innerHTML = '<tr><td colspan="6">Could not load results.</td></tr>'; }
}

const redirectMsg = consumeAuthRedirect();
loadPublic();
renderAuth(redirectMsg);
