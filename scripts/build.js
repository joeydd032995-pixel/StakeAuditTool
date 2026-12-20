// Copies the Python package into public/py (minus the synthetic-data generator)
// and writes the manifest the in-browser worker loads. Runs on Vercel at build time.
const fs = require("fs"), path = require("path");
const src = path.join(__dirname, "..", "stake_audit");
const dst = path.join(__dirname, "..", "public", "py", "stake_audit");
fs.rmSync(path.join(__dirname, "..", "public", "py"), { recursive: true, force: true });
fs.mkdirSync(dst, { recursive: true });
const files = fs.readdirSync(src).filter((f) => f.endsWith(".py") && f !== "synthetic.py" && f !== "games.py").sort();
for (const f of files) fs.copyFileSync(path.join(src, f), path.join(dst, f));
fs.writeFileSync(path.join(__dirname, "..", "public", "manifest.json"), JSON.stringify({ py: files }));
console.log("bundled", files.length, "python modules");
