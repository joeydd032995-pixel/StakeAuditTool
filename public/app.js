const $ = (id) => document.getElementById(id);
const worker = new Worker("worker.js");
let outputs = null, payload = null, isDemo = false;

function setStatus(t) { $("status").textContent = t; }
function busy(b) { $("run").disabled = b; $("demo").disabled = b; $("demo-cold").disabled = b; }

worker.onmessage = (e) => {
  const m = e.data;
  if (m.type === "status") setStatus(m.text);
  else if (m.type === "ready") { setStatus("Ready."); busy(false); }
  else if (m.type === "progress") {
    $("bar").hidden = false; $("bar").value = (100 * m.done) / m.total;
    setStatus(`Fresh-seed batch ${m.done}/${m.total}…`);
  } else if (m.type === "done") {
    $("bar").hidden = true; busy(false); setStatus("Done.");
    outputs = m; payload = JSON.parse(m.payload);
    $("report").textContent = m.txt; $("out").hidden = false;
    if (ENABLED() && !isDemo) {
      $("payload").textContent = JSON.stringify(payload, null, 2); $("pub").hidden = false;
    }
    $("out").scrollIntoView({ behavior: "smooth" });
  } else if (m.type === "error") {
    $("bar").hidden = true; busy(false); setStatus("Error: " + m.text);
  }
};
worker.onerror = (e) => { busy(false); setStatus("Worker error: " + e.message); };
busy(true);

const read = async (f) => ({ name: f.name, buffer: await f.arrayBuffer() });

async function start(files, seeds, tx) {
  isDemo = false; busy(true); $("out").hidden = true; $("pub").hidden = true; setStatus("Running audit…");
  const bufs = [...files.map((f) => f.buffer), ...(seeds ? [seeds] : []), ...tx.map((f) => f.buffer)];
  worker.postMessage({
    type: "run", files, seeds, tx,
    reps: +$("reps").value || 200, batches: +$("batches").value || 100, fresh: $("fresh").value,
  }, bufs);
}

$("run").onclick = async () => {
  const fs = [...$("archive").files];
  if (!fs.length) return setStatus("Choose archive files first.");
  const files = await Promise.all(fs.map(read));
  const sf = $("seeds").files[0];
  const seeds = sf ? (await read(sf)).buffer : null;
  const tx = await Promise.all([...$("tx").files].map(read));
  start(files, seeds, tx);
};

const demo = (mode) => () => {
  isDemo = true; busy(true); $("out").hidden = true; $("pub").hidden = true; setStatus("Generating synthetic " + mode + " data…");
  worker.postMessage({ type: "run", demo: mode, reps: +$("reps").value || 200,
    batches: mode === "cold" ? 50 : (+$("batches").value || 100), fresh: "auto" });
};
$("demo").onclick = demo("fair");
$("demo-cold").onclick = demo("cold");

function dl(name, text, type) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([text], { type })); a.download = name; a.click();
}
$("dl-txt").onclick = () => dl("report.txt", outputs.txt, "text/plain");
$("dl-json").onclick = () => dl("report.json", outputs.json, "application/json");
$("dl-csv").onclick = () => dl("seed_groups.csv", outputs.csv, "text/csv");

// ---- Optional anonymous publication (owner-scoped) ----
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

// create=false: only return an existing session's token (never creates an anonymous user).
async function getToken(create = true) {
  const key = CFG().SUPABASE_ANON_KEY, now = Date.now() / 1000;
  const s = load(SKEY, null);
  if (s && s.expires_at - 60 > now) return s.access_token;
  const hdr = { apikey: key, "Content-Type": "application/json" };
  let res = null;
  if (s && s.refresh_token) {
    res = await fetch(base() + "/auth/v1/token?grant_type=refresh_token", { method: "POST", headers: hdr,
      body: JSON.stringify({ refresh_token: s.refresh_token }) });
  }
  if (res && res.ok) { const j = await res.json(); if (j.access_token) { storeSession(j); return j.access_token; } }
  if (!create) return null;
  res = await fetch(base() + "/auth/v1/signup", { method: "POST", headers: hdr, body: JSON.stringify({ data: {} }) });
  const j = await res.json();
  if (!j.access_token) throw new Error("anonymous sign-in failed (is Anonymous Sign-Ins enabled?)");
  storeSession(j);
  return j.access_token;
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
    const cols = "id,published_at,sc_bets,seed_groups,below_100_observed,below_100_z,verification_status";
    const r = await fetch(base() + "/rest/v1/public_audit_metrics?select=" + cols + "&order=published_at.desc&limit=25",
      { headers: { apikey: CFG().SUPABASE_ANON_KEY } });
    if (!r.ok) throw new Error(r.status);
    const rows = await r.json();
    $("pubrows").innerHTML = rows.length ? rows.map((x) =>
      `<tr><td>${esc(x.published_at.slice(0, 10))}</td><td>${fmt(x.sc_bets)}</td><td>${fmt(x.seed_groups)}</td>` +
      `<td>${fmt(x.below_100_observed)}</td><td>${fmt(x.below_100_z)}</td><td>${esc(x.verification_status)}</td></tr>`).join("")
      : '<tr><td colspan="6">No published results yet.</td></tr>';
  } catch (e) { $("pubrows").innerHTML = '<tr><td colspan="6">Could not load results.</td></tr>'; }
  renderAccount();
}

async function renderAccount(msg) {
  if (!ENABLED()) return;
  $("acct").hidden = false;
  if (msg) $("acctstatus").textContent = msg;
  const tok = await getToken(false).catch(() => null);
  if (!tok) {
    $("whoami").textContent = "Not signed in. Publishing a result creates an anonymous session in this browser.";
    $("signout").hidden = true; $("link").disabled = true; $("mine").hidden = true; return;
  }
  const c = jwt(tok);
  const anon = c.is_anonymous === true || !c.email;
  $("whoami").textContent = anon ? "Anonymous session (results can only be deleted from this browser)."
                                : "Signed in as " + c.email + ".";
  $("signout").hidden = false; $("link").disabled = !anon;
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
$("link").onclick = async () => {   // upgrade this browser's anonymous user: same user id, rows stay owned
  if (!emailVal()) return ($("acctstatus").textContent = "Enter an email first.");
  try {
    const tok = await getToken(false); if (!tok) throw new Error("publish a result first (no anonymous session yet)");
    const r = await fetch(base() + "/auth/v1/user?redirect_to=" + encodeURIComponent(origin()), { method: "PUT",
      headers: { apikey: CFG().SUPABASE_ANON_KEY, Authorization: "Bearer " + tok, "Content-Type": "application/json" },
      body: JSON.stringify({ email: emailVal() }) });
    if (!r.ok) throw new Error((await r.json()).msg || r.status);
    $("acctstatus").textContent = "Check your email and click the confirmation link to finish linking.";
  } catch (e) { $("acctstatus").textContent = "Failed: " + e.message + " (if this email already has an account, use Sign in)"; }
};
$("signin").onclick = async () => {  // existing account on a new device: emailed sign-in link
  if (!emailVal()) return ($("acctstatus").textContent = "Enter an email first.");
  try {
    const r = await fetch(base() + "/auth/v1/otp?redirect_to=" + encodeURIComponent(origin()), { method: "POST",
      headers: { apikey: CFG().SUPABASE_ANON_KEY, "Content-Type": "application/json" },
      body: JSON.stringify({ email: emailVal(), create_user: false }) });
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
    const tok = await getToken(false);
    if (!tok) throw new Error("no session in this browser; sign in first");
    const r = await fetch(base() + "/rest/v1/public_audit_metrics?id=eq." + encodeURIComponent(id), { method: "DELETE",
      headers: { apikey: CFG().SUPABASE_ANON_KEY, Authorization: "Bearer " + tok, Prefer: "return=representation" } });
    if (!r.ok) throw new Error(r.status);
    const gone = await r.json();
    if (!gone.length) throw new Error("not found or not yours");
    loadPublic();
  } catch (err) { e.target.disabled = false; $("minestatus").textContent = "Delete failed: " + err.message; }
};

$("publish").onclick = async () => {
  if (isDemo) { $("pubstatus").textContent = "Synthetic demo data is never published."; return; }
  $("pubstatus").textContent = "Publishing…";
  try {
    const tok = await getToken();
    const r = await fetch(base() + "/rest/v1/public_audit_metrics?select=id,published_at", { method: "POST",
      headers: { apikey: CFG().SUPABASE_ANON_KEY, Authorization: "Bearer " + tok,
        "Content-Type": "application/json", Prefer: "return=representation" },
      body: JSON.stringify(payload) });
    if (!r.ok) throw new Error(r.status + " " + (await r.text()).slice(0, 200));
    const [row] = await r.json();
    $("pubstatus").textContent = "Published (row #" + row.id + "). You can delete it below.";
    loadPublic();
  } catch (err) { $("pubstatus").textContent = "Failed: " + err.message; }
};

const redirected = consumeAuthRedirect();
loadPublic();
renderAccount(redirected ? "Signed in." : "");
