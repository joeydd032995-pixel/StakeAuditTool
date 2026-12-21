"""Privacy-preserving aggregate payload for the public pool.

Only a deliberately allow-listed aggregate payload is built. Raw archives,
paths and account identifiers are never included. Publishing itself happens
in the web app through the /api/publish function (Turnstile + rate limits).
"""
from __future__ import annotations

from datetime import datetime, timezone


def aggregate_payload(report: dict) -> dict:
    """Build a strict, non-identifying allow-list from report.json."""
    totals = report.get("totals") or {}
    sc = totals.get("sc") or {}
    gc = totals.get("gc") or {}
    strat = report.get("stratified_null") or {}
    whole = strat.get("whole") or {}
    lt100 = whole.get("lt100") or {}
    gated = (strat.get("whole_gated") or {}).get("lt100") or {}
    ingest = report.get("ingest") or {}
    keys = report.get("archive_keys") or {}
    catalog = report.get("catalog_tests") or {}

    def number(value):
        return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None

    def status(value):
        return value if value in ("ok", "skipped", "aborted") else "not_available"

    # No input file names/hashes, dates, seed values, seed prefixes, or
    # per-game/per-seed rows are included. Values are aggregate metrics only.
    return {
        "schema_version": 1,
        "pipeline_version": str((report.get("metadata") or {}).get("pipeline_version", "unknown"))[:32],
        "published_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "records_kept": number(ingest.get("records_kept")),
        "records_dropped": number(ingest.get("records_dropped")),
        "sc_bets": number(sc.get("bets")),
        "sc_wager": number(sc.get("wager")),
        "sc_payout": number(sc.get("payout")),
        "sc_rtp_pct": number(sc.get("rtp_pct")),
        "sc_net": number(sc.get("net")),
        "gc_bets": number(gc.get("bets")),
        "seed_groups": number(strat.get("groups")),
        "below_100_observed": number(lt100.get("observed")),
        "below_100_null_mean": number(lt100.get("null_mean")),
        "below_100_null_sd": number(lt100.get("null_sd")),
        "below_100_z": number(lt100.get("z")),
        "below_100_reps_ge_observed": number(lt100.get("reps_ge_observed")),
        "gated_groups": number(strat.get("gated_groups")),
        "gated_below_100_observed": number(gated.get("observed")),
        "gated_below_100_z": number(gated.get("z")),
        "catalog_t31_missing_nonces": number((catalog.get("T31_nonce_completeness") or {}).get("interior_missing_nonces")),
        "archive_fingerprint": keys.get("archive_fingerprint"),
        "account_key": keys.get("account_key"),
        "minhash": keys.get("minhash"),
        "catalog_t32_exact_pairing": (catalog.get("T32_seed_pairing") or {}).get("exact_1_to_1")
            if isinstance((catalog.get("T32_seed_pairing") or {}).get("exact_1_to_1"), bool) else None,
    }
