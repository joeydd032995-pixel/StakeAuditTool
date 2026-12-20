const $ = (id) => document.getElementById(id);
const worker = new Worker("worker.js");
let outputs = null, payload = null;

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
    const cfg = window.STAKE_AUDIT_CONFIG || {};
    if (cfg.SUPABASE_URL && cfg.SUPABASE_ANON_KEY) {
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
  busy(true); $("out").hidden = true; $("pub").hidden = true; setStatus("Running audit…");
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
  busy(true); $("out").hidden = true; $("pub").hidden = true; setStatus("Generating synthetic " + mode + " data…");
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

$("publish").onclick = async () => {
  const { SUPABASE_URL: u, SUPABASE_ANON_KEY: k } = window.STAKE_AUDIT_CONFIG;
  const base = u.replace(/\/$/, ""); $("pubstatus").textContent = "Publishing…";
  try {
    const a = await fetch(base + "/auth/v1/signup", { method: "POST",
      headers: { apikey: k, "Content-Type": "application/json" }, body: JSON.stringify({ data: {} }) });
    const tok = (await a.json()).access_token;
    if (!tok) throw new Error("anonymous sign-in failed");
    const r = await fetch(base + "/rest/v1/public_audit_metrics", { method: "POST",
      headers: { apikey: k, Authorization: "Bearer " + tok, "Content-Type": "application/json" },
      body: JSON.stringify(payload) });
    if (!r.ok) throw new Error(r.status + " " + (await r.text()).slice(0, 200));
    $("pubstatus").textContent = "Published.";
  } catch (err) { $("pubstatus").textContent = "Failed: " + err.message; }
};
