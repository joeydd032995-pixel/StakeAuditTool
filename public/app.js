const $ = (id) => document.getElementById(id);
const worker = new Worker("worker.js");
let outputs = null, payload = null;

function setStatus(t) { $("status").textContent = t; }
let working = true;
const consentNeeded = () => { const c = window.STAKE_AUDIT_CONFIG || {}; return !!(c.SUPABASE_URL && c.SUPABASE_ANON_KEY); };
function updateRun() { $("run").disabled = working || (consentNeeded() && !$("consent").checked); }
function busy(b) { working = b; updateRun(); }
$("consent").onchange = updateRun;

worker.onmessage = (e) => {
  const m = e.data;
  if (m.type === "status") setStatus(m.text);
  else if (m.type === "ready") { setStatus("Ready."); busy(false); }
  else if (m.type === "progress") {
    $("bar").hidden = false; $("bar").value = (100 * m.done) / m.total;
  } else if (m.type === "done") {
    $("bar").hidden = true; busy(false); setStatus("Done.");
    outputs = m; payload = JSON.parse(m.payload);
    $("report").textContent = m.txt; $("out").hidden = false;
    if (ENABLED()) {
      $("pubmode").textContent = load(SKEY, null)
        ? "Signed in: this row will be tied to your account so you can delete it later."
        : "Not signed in: this row is anonymous and cannot be deleted later.";
      $("payload").textContent = JSON.stringify(payload, null, 2); $("pub").hidden = false; showTurnstile(); $("pubstatus").textContent = "Adding your summary to the public log (complete the check if shown)…";
    }
    $("out").scrollIntoView({ behavior: "smooth" });
  } else if (m.type === "error") {
    $("bar").hidden = true; busy(false); setStatus("Error: " + m.text);
  }
};
worker.onerror = (e) => { busy(false); setStatus("Worker error: " + e.message); };
busy(true);

const read = async (f) => ({ name: f.name, buffer: await f.arrayBuffer() });

$("run").onclick = async () => {
  const input = $("files"), fs = [...input.files];
  if (!fs.length) return setStatus("Choose your archive files first.");
  busy(true); $("out").hidden = true; $("pub").hidden = true; $("publish").hidden = true; autoDone = false; $("pubstatus").textContent = ""; setStatus("Reading files…");
  if (consentNeeded() && !$("consent").checked) return setStatus("Please tick the box to agree first.");
  const files = await Promise.all(fs.map(read));
  input.value = "";   // do not keep references to the selected files
  setStatus("Removing personal information and running audit…");
  worker.postMessage({ type: "run", files,
    reps: +$("reps").value || 200 },
    files.map((f) => f.buffer));
};

function dl(name, text, type) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([text], { type })); a.download = name; a.click();
}
$("dl-txt").onclick = () => dl("report.txt", outputs.txt, "text/plain");
$("dl-json").onclick = () => dl("report.json", outputs.json, "application/json");
$("dl-csv").onclick = () => dl("seed_groups.csv", outputs.csv, "text/csv");

// ---- Automatic publication to the public log (signed-in: deletable; otherwise anonymous) ----
let autoDone = false;
const CFG = () => window.STAKE_AUDIT_CONFIG || {};
const ENABLED = () => !!(CFG().SUPABASE_URL && CFG().SUPABASE_ANON_KEY);
const base = () => CFG().SUPABASE_URL.replace(/\/$/, "");
const SKEY = "stake_audit_session", RKEY = "stake_audit_my_rows";
const load = (k, d) => { try { return JSON.parse(localStorage.getItem(k)) ?? d; } catch (e) { return d; } };
const save = (k, v) => localStorage.setItem(k, JSON.stringify(v));

const jwt = (t) => { try { return JSON.parse(atob(t.split(".")[1].replace(/-/g, "+").replace(/_/g, "/"))); } catch (e) { return {}; } };
const origin = () => location.origin + location.pathname;

function storeSession(j) {
  const now = Date.now() / 1000;
  save(SKEY, { access_token: j.access_token, refresh_token: j.refresh_token,
    expires_at: j.expires_at || now + (j.expires_in || 3600) });
}

// Returns the signed-in user's token, or null (never creates anonymous users).
async function getToken() {
  const key = CFG().SUPABASE_ANON_KEY, now = Date.now() / 1000;
  const s = load(SKEY, null);
  if (!s) return null;
  if (s.expires_at - 60 > now) return s.access_token;
  if (!s.refresh_token) return null;
  const res = await fetch(base() + "/auth/v1/token?grant_type=refresh_token", { method: "POST",
    headers: { apikey: key, "Content-Type": "application/json" }, body: JSON.stringify({ refresh_token: s.refresh_token }) });
  if (res.ok) { const j = await res.json(); if (j.access_token) { storeSession(j); return j.access_token; } }
  localStorage.removeItem(SKEY);
  return null;
}

// Magic-link / email-change redirects return tokens in the URL hash.
function consumeAuthRedirect() {
  if (!location.hash.includes("access_token=")) return false;
  const p = new URLSearchParams(location.hash.slice(1));
  if (!p.get("access_token")) return false;
  storeSession({ access_token: p.get("access_token"), refresh_token: p.get("refresh_token"),
    expires_in: +p.get("expires_in") || 3600 });
  history.replaceState(null, "", location.pathname + location.search);
  return true;
}

const esc = (v) => String(v ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const fmt = (v, d = 2) => (typeof v === "number" ? (Number.isInteger(v) ? v : v.toFixed(d)) : "—");

async function loadPublic() {
  if (!ENABLED()) return;
  $("community").hidden = false;
  try {
    const cols = "id,published_at,sc_bets,seed_groups,below_100_observed,below_100_z,sc_rtp_pct";
    const r = await fetch(base() + "/rest/v1/pooled_audit_metrics?select=" + cols + "&order=published_at.desc&limit=25",
      { headers: { apikey: CFG().SUPABASE_ANON_KEY } });
    if (!r.ok) throw new Error(r.status);
    const rows = await r.json();
    $("pubrows").innerHTML = rows.length ? rows.map((x) =>
      `<tr><td>${esc(x.published_at.slice(0, 10))}</td><td>${fmt(x.sc_bets)}</td><td>${fmt(x.seed_groups)}</td>` +
      `<td>${fmt(x.below_100_observed)}</td><td>${fmt(x.below_100_z)}</td><td>${fmt(x.sc_rtp_pct)}</td></tr>`).join("")
      : '<tr><td colspan="6">No published results yet.</td></tr>';
  } catch (e) { $("pubrows").innerHTML = '<tr><td colspan="6">Could not load results.</td></tr>'; }
  renderAccount();
}

async function renderAccount(msg) {
  if (!ENABLED()) return;
  $("acct").hidden = false;
  if (msg) $("acctstatus").textContent = msg;
  const tok = await getToken().catch(() => null);
  if (!tok) {
    $("whoami").textContent = "Not signed in. (Ghost mode needs no sign-in.)";
    $("signout").hidden = true; $("mine").hidden = true; return;
  }
  const c = jwt(tok);
  $("whoami").textContent = "Signed in as " + (c.email || "your account") + ".";
  $("signout").hidden = false;
  try {
    const r = await fetch(base() + "/rest/v1/rpc/my_audit_metrics", { method: "POST",
      headers: { apikey: CFG().SUPABASE_ANON_KEY, Authorization: "Bearer " + tok, "Content-Type": "application/json" }, body: "{}" });
    if (!r.ok) throw new Error(r.status);
    const rows = await r.json();
    $("mine").hidden = !rows.length;
    $("minerows").innerHTML = rows.map((x) =>
      `<tr><td>#${x.id}</td><td>${esc((x.published_at || "").slice(0, 10))}</td>` +
      `<td><button class="secondary" data-del="${x.id}">Delete</button></td></tr>`).join("");
  } catch (e) { $("mine").hidden = true; }
}
const renderMine = renderAccount;

const emailVal = () => $("email").value.trim();
$("signin").onclick = async () => {  // emailed sign-in link (creates the account on first use)
  if (!emailVal()) return ($("acctstatus").textContent = "Enter an email first.");
  try {
    const r = await fetch(base() + "/auth/v1/otp?redirect_to=" + encodeURIComponent(origin()), { method: "POST",
      headers: { apikey: CFG().SUPABASE_ANON_KEY, "Content-Type": "application/json" },
      body: JSON.stringify({ email: emailVal(), create_user: true }) });
    if (!r.ok) throw new Error((await r.json()).msg || r.status);
    $("acctstatus").textContent = "Check your email for the sign-in link.";
  } catch (e) { $("acctstatus").textContent = "Failed: " + e.message; }
};
$("signout").onclick = () => { localStorage.removeItem(SKEY); localStorage.removeItem(RKEY); $("acctstatus").textContent = "Signed out of this browser."; renderAccount(); };

$("minerows").onclick = async (e) => {
  const id = e.target.dataset && e.target.dataset.del;
  if (!id) return;
  e.target.disabled = true;
  try {
    const tok = await getToken();
    if (!tok) throw new Error("no session in this browser; sign in first");
    const r = await fetch(base() + "/rest/v1/public_audit_metrics?id=eq." + encodeURIComponent(id), { method: "DELETE",
      headers: { apikey: CFG().SUPABASE_ANON_KEY, Authorization: "Bearer " + tok, Prefer: "return=representation" } });
    if (!r.ok) throw new Error(r.status);
    const gone = await r.json();
    if (!gone.length) throw new Error("not found or not yours");
    loadPublic();
  } catch (err) { e.target.disabled = false; $("minestatus").textContent = "Delete failed: " + err.message; }
};

// ---- Local duplicate hint (this browser only; the server does the real de-duplication) ----
const PKEY = "stake_audit_published";
const published = () => load(PKEY, []);
const ERR = {
  duplicate_archive: "This exact archive is already in the pool, so it was not added again.",
  already_have_larger_or_equal: "A larger or equal version of this archive (overlapping bets) is already published, so this one was not added.",
  rate_limited: "Too many publish attempts from your network. Try again later.",
  captcha_failed: "The captcha check failed. Please retry.", captcha_required: "Please complete the captcha first.",
  not_configured: "Publishing is not configured on the server yet.", invalid_session: "Your sign-in expired. Sign in again or use Ghost mode.",
};
let tsId = null, tsToken = "";
function showTurnstile() {
  const key = CFG().TURNSTILE_SITEKEY;
  if (!key) { $("pubstatus").textContent = "Publishing is not configured yet (captcha site key missing)."; $("publish").disabled = true; return; }
  const draw = () => {
    if (tsId !== null) { turnstile.reset(tsId); tsToken = ""; return; }
    tsId = turnstile.render("#ts", { sitekey: key, callback: (t) => { tsToken = t; publishNow(); }, "expired-callback": () => { tsToken = ""; } });
  };
  if (window.turnstile) return draw();
  const s = document.createElement("script");
  s.src = "https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit"; s.async = true; s.onload = draw;
  document.head.appendChild(s);
}

$("publish").onclick = () => { if (!tsToken) $("pubstatus").textContent = "Complete the check above, then publishing continues."; publishNow(); };

async function publishNow() {
  if (autoDone || !payload || !tsToken) return;
  autoDone = true; $("publish").hidden = true;
  try {
    const tok = await getToken();   // signed in: row is owned and deletable; otherwise anonymous
    const prev = published();
    if (prev.some((x) => x.fp === payload.archive_fingerprint)) {
      $("pubstatus").textContent = "Your results are shown above. This exact archive was already added from this browser, so it was not added again.";
      return;
    }
    $("pubstatus").textContent = "Adding your summary to the public log…";
    const headers = { "Content-Type": "application/json" };
    if (tok) headers.Authorization = "Bearer " + tok;
    const r = await fetch("/api/publish", { method: "POST", headers,
      body: JSON.stringify({ payload, turnstile_token: tsToken }) });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) {
      const dup = j.error === "duplicate_archive" || j.error === "already_have_larger_or_equal";
      $("pubstatus").textContent = (dup ? "Your results are shown above. " : "Could not add to the public log: ") +
        (ERR[j.error] || j.error || r.status);
      if (!dup) { autoDone = false; $("publish").hidden = false; if (window.turnstile && tsId !== null) { turnstile.reset(tsId); tsToken = ""; } }
      return;
    }
    save(PKEY, prev.concat([{ fp: payload.archive_fingerprint, account_key: payload.account_key,
      records: payload.records_kept, at: new Date().toISOString().slice(0, 10) }]));
    $("pubstatus").textContent = "Added to the public log." + (tok ? " You can delete it below." : "") +
      (j.merged_with_existing ? " It replaces your earlier, smaller version in the pooled totals." : "");
    loadPublic(); renderAccount();
  } catch (err) {
    autoDone = false; $("publish").hidden = false;
    $("pubstatus").textContent = "Could not add to the public log: " + err.message;
  }
}

const redirected = consumeAuthRedirect();
loadPublic();
renderAccount(redirected ? "Signed in." : "");
