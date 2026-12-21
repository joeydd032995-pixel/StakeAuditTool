"""Duplicate-detection keys: exact repeat, growing archive, disjoint archives."""
import random, glob, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from stake_audit.ingest import load_inputs
from stake_audit.fingerprint import archive_keys, K

bets, _ = load_inputs(["fixtures/synthetic_archive"])
bets = sorted(bets, key=lambda b: b["ts"] or 0)
full = archive_keys(bets)
shuf = bets[:]; random.Random(1).shuffle(shuf)
assert archive_keys(shuf)["archive_fingerprint"] == full["archive_fingerprint"], "order independent"
assert len(full["minhash"]) == K and all(len(h) == 16 for h in full["minhash"])

n = len(bets)
grown = archive_keys(bets[: int(n * 0.6)])
assert grown["archive_fingerprint"] != full["archive_fingerprint"]
assert grown["account_key"] == full["account_key"], "same earliest bet -> same account key"
match = sum(a == b for a, b in zip(grown["minhash"], full["minhash"]))
assert match >= K * 0.4, match          # Jaccard ~0.6

tail_a, tail_b = archive_keys(bets[: n // 2]), archive_keys(bets[n // 2:])
assert tail_a["account_key"] != tail_b["account_key"]
assert sum(a == b for a, b in zip(tail_a["minhash"], tail_b["minhash"])) == 0, "disjoint"

late = archive_keys(bets[int(n * 0.4):])   # overlaps with first 60% in 20% of bets
m = sum(a == b for a, b in zip(grown["minhash"], late["minhash"]))
assert m >= 1, "partial overlap detected without shared earliest bet"
assert grown["account_key"] != late["account_key"]
print("FINGERPRINT OK (overlap matches: grown=%d late=%d)" % (match, m))
