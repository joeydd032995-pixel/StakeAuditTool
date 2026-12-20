/* Runs the stake_audit Python package in-browser via Pyodide. Nothing is uploaded. */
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

function wipe() { rmrf("/raw"); rmrf("/out"); rmrf("/tmp"); }

function run(msg) {
  wipe();
  py.FS.mkdirTree("/raw"); py.FS.mkdirTree("/out");
  // Original file names never enter the Python side: only an index and the extension.
  msg.files.forEach((f, i) => {
    const ext = f.name.toLowerCase().endsWith(".csv") ? ".csv" : ".json";
    py.FS.writeFile("/raw/u" + String(i).padStart(4, "0") + ext, new Uint8Array(f.buffer));
  });
  self.progressCb = (d, t) => post({ type: "progress", done: d, total: t });
  py.globals.set("_args", py.toPy({ reps: msg.reps, batches: msg.batches, fresh: msg.fresh }));
  try {
    py.runPython(`
from js import progressCb
from stake_audit.cli import run_pipeline
from stake_audit.publish import aggregate_payload
import json
a = _args if isinstance(_args, dict) else _args.to_py()
report, paths = run_pipeline(["/raw"], "/out", reps=int(a["reps"]), batches=int(a["batches"]),
    fresh_mode=a["fresh"], progress=lambda d, t: progressCb(d, t), strip_personal=True)
_payload = json.dumps(aggregate_payload(report))
`);
    const rd = (p) => py.FS.readFile(p, { encoding: "utf8" });
    post({ type: "done", txt: rd("/out/report.txt"), json: rd("/out/report.json"),
           csv: rd("/out/seed_groups.csv"), payload: py.globals.get("_payload") });
  } finally { wipe(); }   // uploaded and sanitized copies are removed from memory
}

self.onmessage = async (e) => {
  try { if (e.data.type === "run") run(e.data); }
  catch (err) { post({ type: "error", text: String(err && err.message || err) }); }
};
init().catch((err) => post({ type: "error", text: "Init failed: " + err }));
