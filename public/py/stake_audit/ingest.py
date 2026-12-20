"""Ingest: Stake.us archive daily JSON files, or a pre-parsed CSV.

Primary input is a directory (or several) of daily JSON files exactly as
downloaded from stake.us/my-bets/archive: each file is a JSON array of
records shaped like

    {"id": ..., "created_at": "2026-11-22T05:45:40.930Z",
     "data": {"id": ..., "gameName": "mines", "currency": "gold",
              "amount": 10.24, "payout": 0, "payoutMultiplier": 0,
              "clientSeed": "...", "nonce": 2747,
              "serverSeedHash": "<64 hex>" or null,
              "stateMines": {...}, ...}}

CSV input columns (header row required):

    created_at, game, currency, amount, payout,
    clientSeed, nonce, serverSeedHash          (required)
    id, cfg, state_json                        (optional)

`cfg` is the exact config/target stratum (e.g. "dice:above:50.5",
"limbo:3", "mines:5"); when absent it is derived from state_json when
possible, else the bet is stratified by game alone. `state_json` is a
JSON object: either the bare per-game state ({"target": 50.5, ...}) or
wrapped ({"stateDice": {...}}). Cryptographic verification and the
fresh-seed counterfactual need state; totals, seed groups and the
stratified null do not (the null is exact only with cfg/state present).

Records are deduplicated on record id. Row order is not assumed
chronological anywhere downstream.
"""

from __future__ import annotations

import csv
import hashlib
import json
import os

from .model import STATE_FIELD, derive_cfg, iso_from_ms, parse_ts


def file_sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _bet_from_archive_record(rec):
    data = rec.get("data") or {}
    game = data.get("gameName")
    state = None
    field = STATE_FIELD.get(game)
    if field and isinstance(data.get(field), dict):
        state = data[field]
    created = rec.get("created_at")
    if not created and data.get("createdAt"):
        created = iso_from_ms(data["createdAt"])
    amount = data.get("amount")
    payout = data.get("payout")
    return {
        "id": data.get("id") or rec.get("id"),
        "created_at": created,
        "ts": parse_ts(created),
        "game": game,
        "currency": data.get("currency"),
        "amount": float(amount) if amount is not None else 0.0,
        "payout": float(payout) if payout is not None else 0.0,
        "client_seed": data.get("clientSeed"),
        "nonce": data.get("nonce"),
        "server_seed_hash": data.get("serverSeedHash") or None,
        "cfg": derive_cfg(game, state),
        "state": state,
    }


def _bet_from_csv_row(row):
    game = row.get("game")
    state = None
    raw_state = (row.get("state_json") or "").strip()
    if raw_state:
        try:
            parsed = json.loads(raw_state)
        except json.JSONDecodeError:
            parsed = None
        if isinstance(parsed, dict):
            field = STATE_FIELD.get(game)
            if field and isinstance(parsed.get(field), dict):
                state = parsed[field]
            elif parsed and not any(k.startswith("state") for k in parsed):
                state = parsed
    cfg = (row.get("cfg") or "").strip() or derive_cfg(game, state)
    nonce = row.get("nonce")
    try:
        nonce = int(float(nonce)) if nonce not in (None, "") else None
    except ValueError:
        nonce = None
    created = row.get("created_at") or None
    return {
        "id": (row.get("id") or "").strip() or None,
        "created_at": created,
        "ts": parse_ts(created),
        "game": game,
        "currency": (row.get("currency") or "").strip() or None,
        "amount": float(row.get("amount") or 0),
        "payout": float(row.get("payout") or 0),
        "client_seed": (row.get("clientSeed") or "").strip() or None,
        "nonce": nonce,
        "server_seed_hash": (row.get("serverSeedHash") or "").strip() or None,
        "cfg": cfg,
        "state": state,
    }


def load_inputs(paths):
    """Load archive JSON dirs/files and/or CSV files.

    Returns (bets, ingest_report). Paths may mix directories (all *.json
    inside, non-recursive), .json files and .csv files.
    """
    files = []
    for p in paths:
        if os.path.isdir(p):
            for name in sorted(os.listdir(p)):
                if name.lower().endswith(".json"):
                    files.append(os.path.join(p, name))
        else:
            files.append(p)

    bets = []
    seen_ids = set()
    report = {
        "input_files": [],
        "records_read": 0,
        "duplicates_skipped": 0,
        "records_kept": 0,
    }
    for path in files:
        entry = {"path": path, "sha256": file_sha256(path),
                 "bytes": os.path.getsize(path), "records": 0}
        if path.lower().endswith(".csv"):
            with open(path, newline="", encoding="utf-8") as fh:
                records = [_bet_from_csv_row(r) for r in csv.DictReader(fh)]
        else:
            with open(path, encoding="utf-8") as fh:
                raw = json.load(fh)
            if isinstance(raw, dict):
                raw = raw.get("bets") or raw.get("records")
            if not isinstance(raw, list):
                # e.g. a revealed-seeds mapping sitting in the input
                # directory: not an archive file, skip it loudly.
                entry["skipped"] = "not an archive record array"
                report["input_files"].append(entry)
                continue
            records = [_bet_from_archive_record(r) for r in raw]
        entry["records"] = len(records)
        report["input_files"].append(entry)
        report["records_read"] += len(records)
        for bet in records:
            rid = bet["id"]
            if rid is not None:
                if rid in seen_ids:
                    report["duplicates_skipped"] += 1
                    continue
                seen_ids.add(rid)
            bets.append(bet)
    report["records_kept"] = len(bets)
    report["data_quality"] = _data_quality(bets)
    return bets, report


def _data_quality(bets):
    import collections

    dq = {
        "currencies": dict(collections.Counter(b["currency"] for b in bets)),
        "games": len(set(b["game"] for b in bets)),
        "missing_created_at": sum(1 for b in bets if not b["created_at"]),
        "missing_game": sum(1 for b in bets if not b["game"]),
        "missing_client_seed": sum(1 for b in bets if not b["client_seed"]),
        "missing_nonce": sum(1 for b in bets if b["nonce"] is None),
        "no_seed_bets": sum(1 for b in bets if not b["server_seed_hash"]),
        "zero_amount_bets": sum(1 for b in bets if b["amount"] == 0),
        "negative_amount_bets": sum(1 for b in bets if b["amount"] < 0),
        "bets_with_state": sum(1 for b in bets if b["state"]),
        "bets_with_cfg": sum(1 for b in bets if b["cfg"]),
        "distinct_seed_hashes": len(
            set(b["server_seed_hash"] for b in bets if b["server_seed_hash"])),
        "distinct_client_seeds": len(
            set(b["client_seed"] for b in bets if b["client_seed"])),
    }
    stamps = [b["created_at"] for b in bets if b["created_at"]]
    dq["date_range"] = [min(stamps), max(stamps)] if stamps else [None, None]
    # nonce completeness per (hash, client seed): interior gaps
    by_pair = collections.defaultdict(list)
    for b in bets:
        if b["server_seed_hash"] and b["nonce"] is not None:
            by_pair[(b["server_seed_hash"], b["client_seed"])].append(b["nonce"])
    gaps = 0
    dup_nonces = 0
    for nonces in by_pair.values():
        s = sorted(set(nonces))
        dup_nonces += len(nonces) - len(s)
        if s:
            gaps += (s[-1] - s[0] + 1) - len(s)
    dq["nonce_interior_gaps"] = gaps
    dq["nonce_duplicates"] = dup_nonces
    return dq


def load_revealed_seeds(path):
    """Revealed-seeds JSON: {serverSeedHash: serverSeed, ...}."""
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        raise ValueError("revealed-seeds file must be a JSON object "
                         "mapping serverSeedHash -> serverSeed")
    return {str(k): str(v) for k, v in data.items()}


def load_transactions(paths):
    """Optional transaction CSVs (deposits/redemptions/bonuses).

    The site exports vary; this summarizes generically: row counts and
    numeric-column sums grouped by any of type/status/currency columns
    present. No interpretation is imposed.
    """
    out = []
    for path in paths or []:
        with open(path, newline="", encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        cols = list(rows[0].keys()) if rows else []
        entry = {"path": path, "sha256": file_sha256(path),
                 "rows": len(rows), "columns": cols, "sums": {}}
        group_cols = [c for c in ("type", "status", "currency", "kind")
                      if c in cols]
        numeric = []
        for c in cols:
            vals = []
            ok = True
            for r in rows:
                v = (r.get(c) or "").strip()
                if not v:
                    continue
                try:
                    vals.append(float(v.replace(",", "")))
                except ValueError:
                    ok = False
                    break
            if ok and vals:
                numeric.append(c)
                entry["sums"][c] = round(sum(vals), 2)
        if group_cols and numeric:
            import collections
            grouped = collections.defaultdict(lambda: collections.Counter())
            counts = collections.Counter()
            for r in rows:
                key = "|".join((r.get(c) or "") for c in group_cols)
                counts[key] += 1
                for c in numeric:
                    v = (r.get(c) or "").strip()
                    if v:
                        grouped[key][c] += float(v.replace(",", ""))
            entry["grouped_by"] = group_cols
            entry["groups"] = {
                k: {"rows": counts[k],
                    "sums": {c: round(grouped[k][c], 2) for c in numeric}}
                for k in sorted(grouped)
            }
        out.append(entry)
    return out
