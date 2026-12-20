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

async function getToken() {
  const key = CFG().SUPABASE_ANON_KEY, now = Date.now() / 1000;
  const s = load(SKEY, null);
  if (s && s.expires_at - 60 > now) return s.access_token;
  const hdr = { apikey: key, "Content-Type": "application/json" };
  let res = null;
  if (s && s.refresh_token) {
    res = await fetch(base() + "/auth/v1/token?grant_type=refresh_token", { method: "POST", headers: hdr,
      body: JSON.stringify({ refresh_token: s.refresh_token }) });
  }
  if (!res || !res.ok) {
    res = await fetch(base() + "/auth/v1/signup", { method: "POST", headers: hdr, body: JSON.stringify({ data: {} }) });
  }
  const j = await res.json();
  if (!j.access_token) throw new Error("anonymous sign-in failed (is Anonymous Sign-Ins enabled?)");
  save(SKEY, { access_token: j.access_token, refresh_token: j.refresh_token, expires_at: j.expires_at || now + (j.expires_in || 3600) });
  return j.access_token;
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
  renderMine();
}

function renderMine() {
  const mine = load(RKEY, []);
  $("mine").hidden = !mine.length;
  $("minerows").innerHTML = mine.map((x) =>
    `<tr><td>#${x.id}</td><td>${esc((x.published_at || "").slice(0, 10))}</td>` +
    `<td><button class="secondary" data-del="${x.id}">Delete</button></td></tr>`).join("");
}

$("minerows").onclick = async (e) => {
  const id = e.target.dataset && e.target.dataset.del;
  if (!id) return;
  e.target.disabled = true;
  try {
    const tok = await getToken();
    const r = await fetch(base() + "/rest/v1/public_audit_metrics?id=eq." + encodeURIComponent(id), { method: "DELETE",
      headers: { apikey: CFG().SUPABASE_ANON_KEY, Authorization: "Bearer " + tok, Prefer: "return=representation" } });
    if (!r.ok) throw new Error(r.status);
    const gone = await r.json();
    if (!gone.length) throw new Error("not found or not yours");
    save(RKEY, load(RKEY, []).filter((x) => String(x.id) !== String(id)));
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
    save(RKEY, [row, ...load(RKEY, [])]);
    $("pubstatus").textContent = "Published (row #" + row.id + "). You can delete it below.";
    loadPublic();
  } catch (err) { $("pubstatus").textContent = "Failed: " + err.message; }
};

loadPublic();
