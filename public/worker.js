/* Runs the stake_audit Python package in-browser via Pyodide. */
importScripts("https://cdn.jsdelivr.net/pyodide/v0.27.7/full/pyodide.js");
let py = null;
const post = (m) => self.postMessage(m);

async function init() {
  post({ type: "status", text: "Loading Python runtime…" });
  py = await loadPyodide();
  post({ type: "status", text: "Loading numpy…" });
  await py.loadPackage("numpy");
  const manifest = await (await fetch(new URL("manifest.json", self.location))).json();
  py.FS.mkdirTree("/app/stake_audit");
  for (const f of manifest.py) {
    const t = await (await fetch(new URL("py/stake_audit/" + f, self.location))).text();
    py.FS.writeFile("/app/stake_audit/" + f, t);
  }
  py.runPython("import sys; sys.path.insert(0, '/app')");
  post({ type: "ready" });
}

function rmrf(p) {
  try {
    for (const n of py.FS.readdir(p)) {
      if (n === "." || n === "..") continue;
      const full = p + "/" + n;
      if (py.FS.isDir(py.FS.stat(full).mode)) { rmrf(full); py.FS.rmdir(full); } else py.FS.unlink(full);
    }
  } catch (e) {}
}

function run(msg) {
  rmrf("/in"); rmrf("/out");
  py.FS.mkdirTree("/in/archive"); py.FS.mkdirTree("/in/csv"); py.FS.mkdirTree("/in/tx"); py.FS.mkdirTree("/out");
  const inputs = [];
  let hasJson = false;
  let seeds = null;
  if (msg.demo) {
    py.globals.set("_demo", msg.demo);
    py.runPython(`
import os, shutil
from stake_audit import synthetic
os.makedirs("/in/gen", exist_ok=True)
(synthetic.generate_cold if _demo == "cold" else synthetic.generate)("/in/gen")
for n in os.listdir("/in/gen"):
    if n == "revealed_seeds.json": shutil.move("/in/gen/" + n, "/in/seeds.json")
    elif n.endswith(".json"): shutil.move("/in/gen/" + n, "/in/archive/" + n)
`);
    hasJson = true; seeds = "/in/seeds.json";
  }
  (msg.files || []).forEach((f, i) => {
    const safe = String(i).padStart(4, "0") + "-" + f.name.replace(/[^\w.\-]/g, "_");
    if (f.name.toLowerCase().endsWith(".csv")) {
      py.FS.writeFile("/in/csv/" + safe, new Uint8Array(f.buffer)); inputs.push("/in/csv/" + safe);
    } else { py.FS.writeFile("/in/archive/" + safe, new Uint8Array(f.buffer)); hasJson = true; }
  });
  if (hasJson) inputs.unshift("/in/archive");
  if (msg.seeds) { py.FS.writeFile("/in/seeds.json", new Uint8Array(msg.seeds)); seeds = "/in/seeds.json"; }
  const tx = (msg.tx || []).map((f, i) => {
    const p = "/in/tx/" + i + ".csv"; py.FS.writeFile(p, new Uint8Array(f.buffer)); return p;
  });
  self.progressCb = (d, t) => post({ type: "progress", done: d, total: t });
  py.globals.set("_args", py.toPy({ inputs, seeds, tx, reps: msg.reps, batches: msg.batches, fresh: msg.fresh }));
  py.runPython(`
from js import progressCb
from stake_audit.cli import run_pipeline
from stake_audit.publish import aggregate_payload
import json
a = _args if isinstance(_args, dict) else _args.to_py()
report, paths = run_pipeline(a["inputs"], "/out", seeds_path=a["seeds"],
    transaction_paths=a["tx"], reps=int(a["reps"]), batches=int(a["batches"]),
    fresh_mode=a["fresh"], progress=lambda d, t: progressCb(d, t))
_payload = json.dumps(aggregate_payload(report))
`);
  const rd = (p) => py.FS.readFile(p, { encoding: "utf8" });
  post({ type: "done", txt: rd("/out/report.txt"), json: rd("/out/report.json"),
         csv: rd("/out/seed_groups.csv"), payload: py.globals.get("_payload") });
}

self.onmessage = async (e) => {
  try {
    if (e.data.type === "run") run(e.data); 
  } catch (err) {
    post({ type: "error", text: String(err && err.message || err) });
  }
};
init().catch((err) => post({ type: "error", text: "Init failed: " + err }));
