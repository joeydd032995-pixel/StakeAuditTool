"""Privacy-preserving publication of aggregate audit metrics to Supabase.

Only a deliberately allow-listed aggregate payload is transmitted. Raw
archives, revealed seeds, transactions, hashes, paths, and account identifiers
are never sent by this module.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from datetime import datetime, timezone


class PublishError(RuntimeError):
    pass


def _request(url: str, method: str, headers: dict, body=None):
    data = None if body is None else json.dumps(body, separators=(",", ":")).encode()
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            raw = response.read()
            return json.loads(raw) if raw else None
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:1000]
        raise PublishError(f"Supabase request failed ({exc.code}): {detail}") from exc
    except urllib.error.URLError as exc:
        raise PublishError(f"Could not reach Supabase: {exc.reason}") from exc


def anonymous_login(project_url: str, anon_key: str) -> str:
    """Create an anonymous Supabase Auth session; return its access token."""
    result = _request(
        project_url.rstrip("/") + "/auth/v1/signup",
        "POST",
        {"apikey": anon_key, "Content-Type": "application/json"},
        {"data": {}},
    )
    token = (result or {}).get("access_token")
    if not token:
        raise PublishError(
            "Anonymous sign-in did not return an access token. "
            "Enable Anonymous Sign-Ins in Supabase Auth settings."
        )
    return token


def aggregate_payload(report: dict) -> dict:
    """Build a strict, non-identifying allow-list from report.json."""
    totals = report.get("totals") or {}
    sc = totals.get("sc") or {}
    gc = totals.get("gc") or {}
    strat = report.get("stratified_null") or {}
    whole = strat.get("whole") or {}
    lt100 = whole.get("lt100") or {}
    gated = (strat.get("whole_gated") or {}).get("lt100") or {}
    verification = report.get("verification") or {}
    ver_sc = verification.get("sc") or {}
    fresh = report.get("fresh_seed") or {}
    fresh_primary = fresh.get("primary_recorded_blackjack") or {}
    fresh_lt100 = fresh_primary.get("lt100") or {}
    ingest = report.get("ingest") or {}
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
        "verification_status": status(verification.get("status")),
        "verified_sc_bets": number(ver_sc.get("bets_verified")),
        "verification_mismatches": number(verification.get("mismatches_total")),
        "fresh_status": status(fresh.get("status")),
        "fresh_below_100_observed": number(fresh_lt100.get("observed")),
        "fresh_below_100_z": number(fresh_lt100.get("z")),
        "catalog_t31_missing_nonces": number((catalog.get("T31_nonce_completeness") or {}).get("interior_missing_nonces")),
        "catalog_t32_exact_pairing": (catalog.get("T32_seed_pairing") or {}).get("exact_1_to_1")
            if isinstance((catalog.get("T32_seed_pairing") or {}).get("exact_1_to_1"), bool) else None,
        "catalog_t34_status": status((catalog.get("T34_seed_uniformity") or {}).get("status")),
    }


def publish_report(report_path: str, project_url=None, anon_key=None) -> dict:
    project_url = project_url or os.getenv("SUPABASE_URL")
    anon_key = anon_key or os.getenv("SUPABASE_ANON_KEY")
    if not project_url or not anon_key:
        raise PublishError("Set SUPABASE_URL and SUPABASE_ANON_KEY before using --publish.")
    with open(report_path, encoding="utf-8") as fh:
        report = json.load(fh)
    payload = aggregate_payload(report)
    token = anonymous_login(project_url, anon_key)
    result = _request(
        project_url.rstrip("/") + "/rest/v1/public_audit_metrics",
        "POST",
        {
            "apikey": anon_key,
            "Authorization": "Bearer " + token,
            "Content-Type": "application/json",
            "Prefer": "return=representation",
        },
        payload,
    )
    return {"published": True, "row": result[0] if isinstance(result, list) and result else None,
            "uploaded_fields": len(payload), "privacy": "aggregate allow-list only"}
