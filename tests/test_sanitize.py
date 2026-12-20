"""Sanitizer: personal fields and file names are removed; results unchanged."""
import glob, json, os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from stake_audit.cli import run_pipeline

ROOT = os.path.join(os.path.dirname(__file__), "..")
PII = ["alice@example.com", "alice_username", "203.0.113.9", "SECRET-DEVICE"]

def main():
    src = sorted(glob.glob(os.path.join(ROOT, "fixtures/synthetic_archive/*.json")))
    seeds = os.path.join(ROOT, "fixtures/synthetic_revealed_seeds.json")
    with tempfile.TemporaryDirectory() as t:
        dirty = os.path.join(t, "alice_private_export")
        os.makedirs(dirty)
        for i, p in enumerate(src):
            recs = json.load(open(p))
            for r in recs:
                r["user"] = {"name": "alice_username", "email": "alice@example.com"}
                r["ip"] = "203.0.113.9"
                r["data"]["device"] = "SECRET-DEVICE"
            json.dump(recs, open(os.path.join(dirty, f"alice-{i}.json"), "w"))
        base, _ = run_pipeline([os.path.join(ROOT, "fixtures/synthetic_archive")],
                               os.path.join(t, "o1"), seeds_path=seeds, batches=5)
        rep, _ = run_pipeline([dirty, seeds], os.path.join(t, "o2"),
                              batches=5, strip_personal=True)
        blob = open(os.path.join(t, "o2", "report.json")).read() + \
               open(os.path.join(t, "o2", "report.txt")).read() + \
               open(os.path.join(t, "o2", "seed_groups.csv")).read()
        assert not any(x in blob for x in PII), "personal data leaked into report"
        assert "alice_private_export" not in blob and "alice-" not in blob, "file name leaked"
        assert rep["privacy"]["fields_removed"].get("user", 0) > 0
        assert rep["privacy"]["revealed_seeds_found"] == 16, rep["privacy"]
        a, b = base["stratified_null"]["whole"]["lt100"], rep["stratified_null"]["whole"]["lt100"]
        assert a == b, (a, b)
        assert rep["verification"]["mismatches_total"] == 0
        assert rep["verification"]["sc"]["bets_verified"] == base["verification"]["sc"]["bets_verified"]
    print("SANITIZE OK: PII and file names removed, results identical, seeds auto-detected")

if __name__ == "__main__":
    main()
