"""Duplicate-detection keys for an archive. Only one-way hashes leave the machine.

Per-bet key: the record id (or, if absent, a hash of seed-hash|nonce|time).
  archive_fingerprint  SHA-256 over the sorted per-bet keys (exact re-upload)
  account_key          SHA-256 of the earliest bet's key (stable as an archive grows)
  minhash              64 MinHash minima over the per-bet keys (partial overlap):
                       two archives sharing any bet share each position with
                       probability = Jaccard similarity of their bet sets.
"""
from __future__ import annotations

import hashlib

import numpy as np

K = 64
_M = (1 << 64) - 1


def _bet_key(b) -> str:
    if b.get("id"):
        return "i:" + str(b["id"])
    return "n:%s|%s|%s" % (b.get("server_seed_hash"), b.get("nonce"), b.get("created_at"))


def _coeffs():
    a, c = [], []
    for i in range(K):
        d = hashlib.sha256(b"stake-audit-minhash|%d" % i).digest()
        a.append(int.from_bytes(d[:8], "big") | 1)
        c.append(int.from_bytes(d[8:16], "big"))
    return np.array(a, dtype=np.uint64), np.array(c, dtype=np.uint64)


def archive_keys(bets) -> dict | None:
    items = {}
    for b in bets:
        k = _bet_key(b)
        t = b.get("ts")
        if k not in items or (t is not None and (items[k] is None or t < items[k])):
            items[k] = t
    if not items:
        return None
    keys = sorted(items)
    fp = hashlib.sha256("\n".join(keys).encode()).hexdigest()
    earliest = min(keys, key=lambda k: (float("inf") if items[k] is None else items[k], k))
    acct = hashlib.sha256(("acct|" + earliest).encode()).hexdigest()
    base = np.fromiter((int.from_bytes(hashlib.sha256(k.encode()).digest()[:8], "big") for k in keys),
                       dtype=np.uint64, count=len(keys))
    a, c = _coeffs()
    with np.errstate(over="ignore"):
        mh = ["%016x" % int((base * a[i] + c[i]).min()) for i in range(K)]
    return {"archive_fingerprint": fp, "account_key": acct, "minhash": mh, "keyed_bets": len(keys)}
