"""Automatic removal of personal information from uploaded files.

Uploaded files are reduced to the minimum set of fields the audit needs.
Everything else (account/user ids, usernames, emails, IPs, device info,
free-text fields, unknown keys, original file names) is dropped before
analysis and is never written to any output.

Files are also classified automatically: archive JSON, CSV, or a
revealed-seeds mapping ({serverSeedHash: serverSeed}). Revealed seeds are
also picked up from records that carry a ``serverSeed`` field, but only
when sha256(seed) matches that record's ``serverSeedHash``.

Only field *names* and counts are reported about what was removed, never
values.
"""

from __future__ import annotations

import collections
import csv
import hashlib
import json
import os
import re

from .model import STATE_FIELD

HEX64 = re.compile(r"^[0-9a-fA-F]{64}$")

# Fields the audit reads from an archive record's "data" object.
DATA_KEEP = ("id", "gameName", "currency", "amount", "payout",
             "clientSeed", "nonce", "serverSeedHash", "createdAt")
CSV_KEEP = ("created_at", "game", "currency", "amount", "payout",
            "clientSeed", "nonce", "serverSeedHash", "id", "cfg",
            "state_json")


def _is_seed_map(obj):
    return (isinstance(obj, dict) and obj and
            all(isinstance(k, str) and HEX64.match(k) and
                isinstance(v, str) for k, v in obj.items()))


def _clean_record(rec, dropped, seeds):
    if not isinstance(rec, dict):
        dropped["<non-record entry>"] += 1
        return None
    data = rec.get("data") if isinstance(rec.get("data"), dict) else {}
    out_data = {k: data[k] for k in DATA_KEEP if k in data}
    game = data.get("gameName")
    field = STATE_FIELD.get(game)
    if field and isinstance(data.get(field), dict):
        out_data[field] = data[field]
    for k in data:
        if k not in out_data:
            dropped["data." + k] += 1
    seed = data.get("serverSeed")
    h = data.get("serverSeedHash")
    if (isinstance(seed, str) and isinstance(h, str) and
            hashlib.sha256(seed.encode()).hexdigest() == h):
        seeds[h] = seed
    out = {"data": out_data}
    for k in ("id", "created_at"):
        if k in rec:
            out[k] = rec[k]
    for k in rec:
        if k not in ("id", "created_at", "data"):
            dropped[k] += 1
    return out


def _expand(paths):
    files = []
    for p in paths:
        if os.path.isdir(p):
            for n in sorted(os.listdir(p)):
                if n.lower().endswith((".json", ".csv")):
                    files.append(os.path.join(p, n))
        else:
            files.append(p)
    return files


def prepare(paths, out_dir):
    """Sanitize ``paths`` (files/dirs) into ``out_dir``.

    Returns {"inputs": [paths of sanitized archive/CSV files],
             "seeds": {hash: seed}, "privacy": {...summary...}}.
    """
    os.makedirs(out_dir, exist_ok=True)
    dropped = collections.Counter()
    seeds = {}
    inputs = []
    summary = {"files_received": 0, "archive_files": 0, "csv_files": 0,
               "seed_files": 0, "files_ignored": 0, "records": 0,
               "revealed_seeds_found": 0}
    for n, path in enumerate(_expand(paths), 1):
        summary["files_received"] += 1
        name = f"file-{n:04d}"           # original file names are discarded
        if path.lower().endswith(".csv"):
            with open(path, newline="", encoding="utf-8") as fh:
                reader = csv.DictReader(fh)
                cols = [c for c in (reader.fieldnames or []) if c in CSV_KEEP]
                for c in reader.fieldnames or []:
                    if c not in CSV_KEEP:
                        dropped["csv." + c] += 1
                dest = os.path.join(out_dir, name + ".csv")
                with open(dest, "w", newline="", encoding="utf-8") as out:
                    w = csv.DictWriter(out, fieldnames=cols,
                                       extrasaction="ignore")
                    w.writeheader()
                    for row in reader:
                        w.writerow(row)
                        summary["records"] += 1
            inputs.append(dest)
            summary["csv_files"] += 1
            continue
        try:
            with open(path, encoding="utf-8") as fh:
                raw = json.load(fh)
        except (ValueError, UnicodeDecodeError):
            summary["files_ignored"] += 1
            continue
        if _is_seed_map(raw):
            for h, s in raw.items():
                if hashlib.sha256(s.encode()).hexdigest() == h:
                    seeds[h] = s
            summary["seed_files"] += 1
            continue
        if isinstance(raw, dict):
            raw = raw.get("bets") or raw.get("records")
        if not isinstance(raw, list):
            summary["files_ignored"] += 1
            continue
        cleaned = [c for c in (_clean_record(r, dropped, seeds) for r in raw)
                   if c is not None]
        dest = os.path.join(out_dir, name + ".json")
        with open(dest, "w", encoding="utf-8") as out:
            json.dump(cleaned, out, separators=(",", ":"))
        inputs.append(dest)
        summary["archive_files"] += 1
        summary["records"] += len(cleaned)
    summary["revealed_seeds_found"] = len(seeds)
    summary["fields_removed"] = dict(sorted(dropped.items()))
    summary["notes"] = ("Only the fields needed for the audit were kept; all "
                        "other fields and original file names were removed "
                        "before analysis. Client seeds and server seeds are "
                        "used in memory for verification and never written "
                        "to any report.")
    return {"inputs": inputs, "seeds": seeds, "privacy": summary}
